"""
Collecte les transactions (trades) d'une sélection de marchés Polymarket résolus,
via la Data API v2 : GET https://data-api.polymarket.com/v2/trades

Prérequis : data/polymarket.db construite par build_db.py (sert à choisir les marchés).
Les trades sont écrits dans une base séparée, data/trades.db, pour ne jamais toucher
à polymarket.db (5 Go) ni la verrouiller.

Sélection des marchés (modifiable par options) :
  - marchés clos avec une issue gagnante connue (winning_outcome non nul) ;
  - hors events tagués 5M / 15M / 1H / 4H (crypto récurrents courts) ;
  - volume >= --min-volume ;
  - date de fin entre --since et --until ;
  - éventuellement limités à certains tags (--tags politics sports ...) ;
  - tirage aléatoire reproductible de --max-markets marchés (--seed).

Garde-fous (cahier des charges) : seules les adresses pseudonymes (proxy_wallet) sont
gardées ; les champs de profil renvoyés par l'API (nom, pseudo, bio, photo) ne sont
pas enregistrés.

Reprise : chaque marché a un statut (pending / done / error) dans la table queue.
Relancer le script reprend les marchés non terminés ; un marché interrompu en cours
de route est recollecté depuis le début (les doublons sont ignorés).

Usage :
    python fetch_trades.py                         # 2 000 marchés, volume >= 10 000 $, trades >= 100 $
    python fetch_trades.py --max-markets 20        # test rapide
    python fetch_trades.py --tags politics --min-volume 100000
    python fetch_trades.py --retry-errors          # relance les marchés en erreur
    python fetch_trades.py --export                # écrit data/csv/trades_enriched.csv
"""

from __future__ import annotations

import argparse
import random
import sqlite3
import sys
import time
from pathlib import Path

import requests

BASE_URL = "https://data-api.polymarket.com"
DATA_DIR = Path(__file__).resolve().parent / "data"
MARKETS_DB = DATA_DIR / "polymarket.db"
TRADES_DB = DATA_DIR / "trades.db"
CSV_DIR = DATA_DIR / "csv"

EXCLUDED_TAGS = ["5M", "15M", "1H", "4H"]
PAGE_SIZE = 1000  # maximum autorisé par /v2/trades

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    transaction_hash TEXT,
    condition_id     TEXT,
    market_id        TEXT,      -- id Gamma du market (clé vers polymarket.db/markets)
    token_id         TEXT,      -- id CLOB du token de l'issue échangée
    proxy_wallet     TEXT,      -- adresse pseudonyme du portefeuille
    side             TEXT,      -- BUY / SELL, du point de vue du portefeuille
    outcome          TEXT,      -- issue échangée, ex. "Yes"
    outcome_index    INTEGER,   -- 999 = issue non identifiée par l'API
    size             REAL,      -- nombre de parts
    price            REAL,      -- prix par part en USDC (= probabilité implicite)
    usdc             REAL,      -- montant = size * price
    timestamp        INTEGER,   -- epoch secondes (bloc)
    UNIQUE (transaction_hash, token_id, proxy_wallet, side, size, price)
);

CREATE TABLE IF NOT EXISTS queue (
    market_id    TEXT PRIMARY KEY,
    condition_id TEXT,
    status       TEXT,          -- pending / done / error
    n_trades     INTEGER,
    error        TEXT,
    fetched_at   TEXT
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE INDEX IF NOT EXISTS idx_trades_market ON trades(market_id);
CREATE INDEX IF NOT EXISTS idx_trades_wallet ON trades(proxy_wallet);
CREATE INDEX IF NOT EXISTS idx_trades_time   ON trades(timestamp);
"""


# --------------------------------------------------------------------------- HTTP

class ApiError(Exception):
    pass


def make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"Accept-Encoding": "gzip", "User-Agent": "polymarket-dataviz-script"})
    return s


def get_json(session: requests.Session, path: str, params: dict, max_retries: int = 8) -> dict:
    delay = 2.0
    for attempt in range(1, max_retries + 1):
        try:
            r = session.get(BASE_URL + path, params=params, timeout=60)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (429, 500, 502, 503, 504):
                wait = float(r.headers.get("Retry-After", delay))
                print(f"  HTTP {r.status_code}, nouvel essai dans {wait:.0f}s ({attempt}/{max_retries})")
                time.sleep(wait)
                delay = min(delay * 2, 120)
                continue
            # 400 et autres : erreur non récupérable pour ce marché
            raise ApiError(f"HTTP {r.status_code} : {r.text[:300]}")
        except (requests.ConnectionError, requests.Timeout) as e:
            print(f"  Erreur réseau ({e.__class__.__name__}), nouvel essai dans {delay:.0f}s")
            time.sleep(delay)
            delay = min(delay * 2, 120)
    raise ApiError(f"Échec après {max_retries} essais : {path} {params}")


# --------------------------------------------------------------------------- Sélection

def select_markets(args) -> list[tuple[str, str]]:
    """Renvoie [(market_id, condition_id), ...] selon les filtres."""
    if not MARKETS_DB.exists():
        raise SystemExit(f"Base introuvable : {MARKETS_DB}. Lance d'abord build_db.py")
    conn = sqlite3.connect(f"file:{MARKETS_DB}?mode=ro", uri=True, timeout=120)

    where = [
        "m.closed = 1",
        "m.winning_outcome IS NOT NULL",
        "m.condition_id IS NOT NULL AND m.condition_id <> ''",
        "m.volume >= ?",
        "substr(m.end_date, 1, 10) >= ?",
        "substr(m.end_date, 1, 10) <= ?",
        f"m.event_id NOT IN (SELECT event_id FROM event_tags WHERE tag_slug IN ({','.join('?' * len(EXCLUDED_TAGS))}))",
    ]
    params: list = [args.min_volume, args.since, args.until, *EXCLUDED_TAGS]
    if args.tags:
        where.append(f"m.event_id IN (SELECT event_id FROM event_tags WHERE tag_slug IN ({','.join('?' * len(args.tags))}))")
        params += args.tags

    query = f"SELECT m.id, m.condition_id FROM markets m WHERE {' AND '.join(where)} ORDER BY m.id"
    rows = conn.execute(query, params).fetchall()
    conn.close()

    print(f"{len(rows)} marchés correspondent aux filtres.")
    if args.max_markets and len(rows) > args.max_markets:
        rows = random.Random(args.seed).sample(rows, args.max_markets)
        print(f"Tirage aléatoire de {args.max_markets} marchés (seed {args.seed}).")
    return rows


# --------------------------------------------------------------------------- Collecte

def trade_row(t: dict, market_id: str) -> tuple:
    size = float(t.get("size") or 0)
    price = float(t.get("price") or 0)
    return (
        t.get("transaction_hash"), t.get("condition_id"), market_id, t.get("token_id"),
        t.get("proxy_wallet"), t.get("side"), t.get("outcome"), t.get("outcome_index"),
        size, price, size * price, t.get("timestamp"),
    )


def fetch_market(session, conn, market_id: str, condition_id: str, args) -> int:
    params = {"condition": condition_id, "limit": PAGE_SIZE, "taker_only": str(not args.include_makers).lower()}
    if args.min_usd > 0:
        params.update({"filter_type": "CASH", "filter_amount": args.min_usd})

    n, cursor = 0, None
    while True:
        q = dict(params)  # l'API demande de renvoyer les mêmes filtres à chaque page
        if cursor:
            q["cursor"] = cursor
        data = get_json(session, "/v2/trades", q)
        rows = [trade_row(t, market_id) for t in data.get("data") or []]
        conn.executemany(f"INSERT OR IGNORE INTO trades VALUES ({','.join('?' * 12)})", rows)
        n += len(rows)
        cursor = (data.get("pagination") or {}).get("next_cursor")
        if not cursor or not rows:
            return n
        time.sleep(args.sleep)


def collect(args):
    DATA_DIR.mkdir(exist_ok=True)
    if args.reset and TRADES_DB.exists():
        TRADES_DB.unlink()
    conn = sqlite3.connect(TRADES_DB, timeout=120)
    conn.executescript(SCHEMA)

    # La file d'attente s'enrichit à chaque lancement ; les marchés déjà traités ne sont pas refaits.
    selected = select_markets(args)
    conn.executemany(
        "INSERT OR IGNORE INTO queue (market_id, condition_id, status) VALUES (?, ?, 'pending')", selected)
    if args.retry_errors:
        conn.execute("UPDATE queue SET status = 'pending', error = NULL WHERE status = 'error'")
    conn.execute("INSERT OR REPLACE INTO meta VALUES ('taker_only', ?)", (str(not args.include_makers),))
    conn.execute("INSERT OR REPLACE INTO meta VALUES ('min_usd', ?)", (str(args.min_usd),))
    conn.commit()

    todo = conn.execute("SELECT market_id, condition_id FROM queue WHERE status = 'pending' ORDER BY market_id").fetchall()
    print(f"{len(todo)} marchés à collecter.\n")

    session = make_session()
    t0, tot = time.time(), 0
    for i, (market_id, condition_id) in enumerate(todo, 1):
        try:
            n = fetch_market(session, conn, market_id, condition_id, args)
            conn.execute("UPDATE queue SET status='done', n_trades=?, error=NULL, fetched_at=datetime('now') "
                         "WHERE market_id=?", (n, market_id))
            tot += n
        except ApiError as e:
            conn.execute("UPDATE queue SET status='error', error=?, fetched_at=datetime('now') WHERE market_id=?",
                         (str(e)[:500], market_id))
            print(f"  market {market_id} en erreur : {e}")
        conn.commit()
        if i % 25 == 0 or i == len(todo):
            print(f"{i:5d}/{len(todo)} marchés | {tot:9d} trades | {time.time() - t0:6.0f}s")
        time.sleep(args.sleep)

    stats = dict(conn.execute("SELECT status, COUNT(*) FROM queue GROUP BY status").fetchall())
    n_tr = conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
    print(f"\nBase : {TRADES_DB}\n  {n_tr} trades | marchés : {stats}")
    conn.close()


# --------------------------------------------------------------------------- Export

EXPORT_QUERY = """
SELECT t.*,
       m.question,
       m.event_id,
       m.end_date,
       m.closed_time,
       m.winning_outcome,
       m.volume AS market_volume,
       CASE WHEN t.outcome = m.winning_outcome THEN 1 ELSE 0 END AS is_winning_outcome,
       -- dates Gamma en UTC, formats variables : on garde "YYYY-MM-DD HH:MM:SS"
       (COALESCE(julianday(substr(m.closed_time, 1, 19)), julianday(substr(m.end_date, 1, 19)))
        - julianday(t.timestamp, 'unixepoch')) * 24 AS hours_before_close
FROM trades t
JOIN mk.markets m ON m.id = t.market_id
"""


def export(args):
    import pandas as pd

    if not TRADES_DB.exists():
        raise SystemExit(f"Base introuvable : {TRADES_DB}. Lance d'abord la collecte.")
    CSV_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(TRADES_DB, timeout=120)
    conn.execute("ATTACH DATABASE ? AS mk", (str(MARKETS_DB),))
    out = CSV_DIR / "trades_enriched.csv"
    n = 0
    with open(out, "w", encoding="utf-8-sig", newline="") as fh:
        for i, df in enumerate(pd.read_sql_query(EXPORT_QUERY, conn, chunksize=100_000)):
            df.to_csv(fh, index=False, header=(i == 0))
            n += len(df)
    conn.close()
    print(f"{out} : {n} lignes")


# --------------------------------------------------------------------------- Main

def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--max-markets", type=int, default=2000, help="nombre de marchés tirés (0 = tous)")
    ap.add_argument("--min-volume", type=float, default=10_000, help="volume minimal du marché en $")
    ap.add_argument("--min-usd", type=float, default=100, help="montant minimal d'un trade en $ (0 = tous)")
    ap.add_argument("--since", default="2024-01-01", help="date de fin minimale du marché (YYYY-MM-DD)")
    ap.add_argument("--until", default="2100-01-01", help="date de fin maximale du marché (YYYY-MM-DD)")
    ap.add_argument("--tags", nargs="*", default=None, help="ne garder que ces tags (ex. politics sports)")
    ap.add_argument("--seed", type=int, default=42, help="graine du tirage aléatoire")
    ap.add_argument("--include-makers", action="store_true",
                    help="garde aussi le côté maker de chaque échange (sinon une ligne par échange, côté taker)")
    ap.add_argument("--retry-errors", action="store_true", help="remet en file les marchés en erreur")
    ap.add_argument("--reset", action="store_true", help="supprime trades.db et repart de zéro")
    ap.add_argument("--sleep", type=float, default=0.2, help="pause entre requêtes (s)")
    ap.add_argument("--export", action="store_true", help="exporte data/csv/trades_enriched.csv et s'arrête")
    args = ap.parse_args()

    if args.export:
        export(args)
    else:
        collect(args)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrompu : relance le script pour reprendre.")
        sys.exit(1)
