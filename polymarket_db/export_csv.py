"""
Exporte la base SQLite (data/polymarket.db) en CSV dans data/csv/,
sans les events tagués 5M, 15M, 1H et 4H (marchés crypto récurrents courts) :

- events.csv               : un event par ligne
- markets.csv              : un market par ligne (event_id = clé vers events)
- event_tags.csv           : table de liaison event <-> tag
- markets_with_events.csv  : markets joints aux infos principales de leur event (pratique pour l'analyse)

Usage :
    python export_csv.py
    python export_csv.py --no-description   # retire les longues descriptions (fichiers plus légers)
"""

import argparse
import sqlite3
import sys
from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).resolve().parent / "data"
DB_PATH = DATA_DIR / "polymarket.db"
CSV_DIR = DATA_DIR / "csv"

# Marchés récurrents courts exclus de l'export (15M/5M sont déjà exclus à la collecte,
# 1H/4H sont filtrés ici à partir de la table event_tags).
DEFAULT_EXCLUDED_TAGS = ["5M", "15M", "1H", "4H"]

JOIN_QUERY = """
SELECT m.*,
       e.slug        AS event_slug,
       e.title       AS event_title,
       e.series_slug AS event_series_slug,
       e.tags        AS event_tags,
       e.start_date  AS event_start_date,
       e.end_date    AS event_end_date,
       e.volume      AS event_volume,
       e.n_markets   AS event_n_markets
FROM kept_markets m
JOIN kept_events e ON e.id = m.event_id
"""


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-description", action="store_true", help="exclut les colonnes description")
    ap.add_argument("--exclude-tags", nargs="*", default=DEFAULT_EXCLUDED_TAGS,
                    help="slugs de tags dont les events sont exclus (défaut : 5M 15M 1H 4H ; vide = tout garder)")
    args = ap.parse_args()

    if not DB_PATH.exists():
        raise SystemExit(f"Base introuvable : {DB_PATH}. Lance d'abord build_db.py")
    CSV_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=120)

    # Vues temporaires : events (et leurs markets/tags) sans les tags exclus.
    tags = args.exclude_tags or []
    placeholders = ",".join("?" * len(tags)) or "NULL"
    excluded_ids = f"SELECT event_id FROM event_tags WHERE tag_slug IN ({placeholders})"
    conn.execute(f"CREATE TEMP TABLE excluded AS {excluded_ids}", tags)
    conn.execute("CREATE INDEX temp.idx_excl ON excluded(event_id)")
    conn.executescript("""
        CREATE TEMP VIEW kept_events  AS SELECT * FROM events     WHERE id       NOT IN (SELECT event_id FROM excluded);
        CREATE TEMP VIEW kept_markets AS SELECT * FROM markets    WHERE event_id NOT IN (SELECT event_id FROM excluded);
        CREATE TEMP VIEW kept_tags    AS SELECT * FROM event_tags WHERE event_id NOT IN (SELECT event_id FROM excluded);
    """)
    print(f"Tags exclus : {', '.join(tags) or 'aucun'}")

    exports = {
        "events": "SELECT * FROM kept_events",
        "markets": "SELECT * FROM kept_markets",
        "event_tags": "SELECT * FROM kept_tags",
        "markets_with_events": JOIN_QUERY,
    }
    for name, query in exports.items():
        out = CSV_DIR / f"{name}.csv"
        n = 0
        # Écriture par blocs de 100k lignes pour limiter la mémoire (plusieurs millions de markets).
        # utf-8-sig : accents et emojis lisibles directement dans Excel
        with open(out, "w", encoding="utf-8-sig", newline="") as fh:
            for i, df in enumerate(pd.read_sql_query(query, conn, chunksize=100_000)):
                if args.no_description:
                    df = df.drop(columns=[c for c in df.columns if c == "description"])
                df.to_csv(fh, index=False, header=(i == 0))
                n += len(df)
        print(f"{out.name:28s} {n:9d} lignes")

    conn.close()
    print(f"\nCSV écrits dans {CSV_DIR}")


if __name__ == "__main__":
    main()
