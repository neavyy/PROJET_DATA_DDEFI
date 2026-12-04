"""
Construit une base SQLite des events Polymarket (et de leurs markets) via la Gamma REST API.

- Source      : https://gamma-api.polymarket.com/events/keyset (pagination par curseur, 100 events/page)
- Période     : events dont startDate >= --since (par défaut 2024-01-01)
- Exclusions  : marchés crypto récurrents courts "Up or Down" (tags 15M et 5M par défaut),
                filtrés côté serveur via exclude_tag_id
- Reprise     : le curseur est sauvegardé après chaque page ; relancer le script reprend où il s'était arrêté.
                --reset repart de zéro.

Usage :
    python build_db.py                  # collecte complète (ou reprise)
    python build_db.py --reset          # repart de zéro
    python build_db.py --max-pages 5    # test rapide
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

import requests

BASE_URL = "https://gamma-api.polymarket.com"
DATA_DIR = Path(__file__).resolve().parent / "data"
DB_PATH = DATA_DIR / "polymarket.db"

# Tags des marchés récurrents ultra-courts à exclure (slug -> résolu en id au lancement).
DEFAULT_EXCLUDED_TAGS = ["15M", "5M"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id              TEXT PRIMARY KEY,
    slug            TEXT,
    ticker          TEXT,
    title           TEXT,
    description     TEXT,
    category        TEXT,
    series_slug     TEXT,
    tags            TEXT,      -- slugs séparés par '|'
    start_date      TEXT,
    end_date        TEXT,
    creation_date   TEXT,
    closed_time     TEXT,
    active          INTEGER,
    closed          INTEGER,
    archived        INTEGER,
    restricted      INTEGER,
    neg_risk        INTEGER,
    volume          REAL,
    liquidity       REAL,
    open_interest   REAL,
    comment_count   INTEGER,
    n_markets       INTEGER,
    resolution_source TEXT,
    created_at      TEXT,
    updated_at      TEXT
);

CREATE TABLE IF NOT EXISTS markets (
    id              TEXT PRIMARY KEY,
    event_id        TEXT REFERENCES events(id),
    slug            TEXT,
    question        TEXT,
    group_item_title TEXT,
    condition_id    TEXT,
    question_id     TEXT,
    outcomes        TEXT,      -- JSON, ex. ["Yes","No"]
    outcome_prices  TEXT,      -- JSON, prix finaux / courants
    clob_token_ids  TEXT,      -- JSON
    winning_outcome TEXT,      -- déduit des outcome_prices si le marché est clos
    start_date      TEXT,
    end_date        TEXT,
    closed_time     TEXT,
    active          INTEGER,
    closed          INTEGER,
    archived        INTEGER,
    volume          REAL,
    volume_clob     REAL,
    liquidity       REAL,
    last_trade_price REAL,
    best_bid        REAL,
    best_ask        REAL,
    spread          REAL,
    neg_risk        INTEGER,
    fee             TEXT,
    uma_resolution_status TEXT,
    resolved_by     TEXT,
    created_at      TEXT,
    updated_at      TEXT
);

CREATE TABLE IF NOT EXISTS event_tags (
    event_id  TEXT,
    tag_id    TEXT,
    tag_slug  TEXT,
    tag_label TEXT,
    PRIMARY KEY (event_id, tag_id)
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE INDEX IF NOT EXISTS idx_markets_event ON markets(event_id);
CREATE INDEX IF NOT EXISTS idx_events_start ON events(start_date);
CREATE INDEX IF NOT EXISTS idx_tags_slug ON event_tags(tag_slug);
"""


# --------------------------------------------------------------------------- HTTP

def make_session() -> requests.Session:
    s = requests.Session()
    # gzip obligatoire côté Gamma pour les grosses pages ; requests l'envoie déjà, on le force.
    s.headers.update({"Accept-Encoding": "gzip", "User-Agent": "polymarket-dataviz-script"})
    return s


def get_json(session: requests.Session, path: str, params=None, max_retries: int = 8):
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
            r.raise_for_status()
        except (requests.ConnectionError, requests.Timeout) as e:
            print(f"  Erreur réseau ({e.__class__.__name__}), nouvel essai dans {delay:.0f}s")
            time.sleep(delay)
            delay = min(delay * 2, 120)
    raise RuntimeError(f"Échec après {max_retries} essais : {path} {params}")


def resolve_tag_ids(session, slugs: list[str]) -> list[int]:
    ids = []
    for slug in slugs:
        tag = get_json(session, f"/tags/slug/{slug}")
        ids.append(int(tag["id"]))
        print(f"Tag exclu : {slug} (id {tag['id']})")
    return ids


# --------------------------------------------------------------------------- Parsing

def b(v):
    return None if v is None else int(bool(v))


def f(v):
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def winning_outcome(m: dict):
    if not m.get("closed"):
        return None
    try:
        outcomes = json.loads(m.get("outcomes") or "[]")
        prices = [float(p) for p in json.loads(m.get("outcomePrices") or "[]")]
    except (ValueError, TypeError):
        return None
    if outcomes and len(outcomes) == len(prices) and max(prices) >= 0.99:
        return outcomes[prices.index(max(prices))]
    return None


def event_row(e: dict) -> tuple:
    tags = e.get("tags") or []
    return (
        str(e["id"]), e.get("slug"), e.get("ticker"), e.get("title"), e.get("description"),
        e.get("category"), e.get("seriesSlug"),
        "|".join(t.get("slug", "") for t in tags),
        e.get("startDate"), e.get("endDate"), e.get("creationDate"), e.get("closedTime"),
        b(e.get("active")), b(e.get("closed")), b(e.get("archived")), b(e.get("restricted")),
        b(e.get("negRisk")),
        f(e.get("volume")), f(e.get("liquidity")), f(e.get("openInterest")),
        e.get("commentCount"), len(e.get("markets") or []),
        e.get("resolutionSource"), e.get("createdAt"), e.get("updatedAt"),
    )


def market_row(m: dict, event_id: str) -> tuple:
    return (
        str(m["id"]), event_id, m.get("slug"), m.get("question"), m.get("groupItemTitle"),
        m.get("conditionId"), m.get("questionID"),
        m.get("outcomes"), m.get("outcomePrices"), m.get("clobTokenIds"), winning_outcome(m),
        m.get("startDate"), m.get("endDate"), m.get("closedTime"),
        b(m.get("active")), b(m.get("closed")), b(m.get("archived")),
        f(m.get("volumeNum", m.get("volume"))), f(m.get("volumeClob")),
        f(m.get("liquidityNum", m.get("liquidity"))),
        f(m.get("lastTradePrice")), f(m.get("bestBid")), f(m.get("bestAsk")), f(m.get("spread")),
        b(m.get("negRisk")), m.get("fee"), m.get("umaResolutionStatus"), m.get("resolvedBy"),
        m.get("createdAt"), m.get("updatedAt"),
    )


def save_page(conn: sqlite3.Connection, events: list[dict]):
    ev_rows, mk_rows, tag_rows = [], [], []
    for e in events:
        eid = str(e["id"])
        ev_rows.append(event_row(e))
        for m in e.get("markets") or []:
            mk_rows.append(market_row(m, eid))
        for t in e.get("tags") or []:
            tag_rows.append((eid, str(t.get("id")), t.get("slug"), t.get("label")))
    conn.executemany(f"INSERT OR REPLACE INTO events VALUES ({','.join('?' * 25)})", ev_rows)
    conn.executemany(f"INSERT OR REPLACE INTO markets VALUES ({','.join('?' * 30)})", mk_rows)
    conn.executemany("INSERT OR REPLACE INTO event_tags VALUES (?,?,?,?)", tag_rows)
    return len(ev_rows), len(mk_rows)


# --------------------------------------------------------------------------- Main

def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--since", default="2024-01-01", help="date de début minimale des events (YYYY-MM-DD)")
    ap.add_argument("--exclude-tags", nargs="*", default=DEFAULT_EXCLUDED_TAGS,
                    help="slugs de tags à exclure (défaut : 15M 5M)")
    ap.add_argument("--reset", action="store_true", help="supprime la base et repart de zéro")
    ap.add_argument("--max-pages", type=int, default=None, help="limite de pages (tests)")
    ap.add_argument("--sleep", type=float, default=0.15, help="pause entre requêtes (s)")
    args = ap.parse_args()

    DATA_DIR.mkdir(exist_ok=True)
    if args.reset and DB_PATH.exists():
        DB_PATH.unlink()

    conn = sqlite3.connect(DB_PATH, timeout=120)
    conn.executescript(SCHEMA)
    session = make_session()

    params = {
        "limit": 100,
        "start_date_min": f"{args.since}T00:00:00Z",
    }
    excluded = resolve_tag_ids(session, args.exclude_tags) if args.exclude_tags else []
    if excluded:
        params["exclude_tag_id"] = excluded

    # Reprise : on ne réutilise le curseur que si les paramètres sont identiques.
    params_key = json.dumps(params, sort_keys=True)
    meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
    cursor = meta.get("next_cursor") if meta.get("params") == params_key else None
    if meta.get("done") == "1" and meta.get("params") == params_key:
        print("Collecte déjà terminée pour ces paramètres. Utilise --reset pour tout reprendre.")
        return
    if cursor:
        print("Reprise de la collecte au dernier curseur sauvegardé.")
    conn.execute("INSERT OR REPLACE INTO meta VALUES ('params', ?)", (params_key,))
    conn.execute("INSERT OR REPLACE INTO meta VALUES ('done', '0')")
    conn.commit()

    page, tot_e, tot_m, t0 = 0, 0, 0, time.time()
    while True:
        q = dict(params)
        if cursor:
            q["after_cursor"] = cursor
        data = get_json(session, "/events/keyset", q)
        events = data.get("events") or []
        n_e, n_m = save_page(conn, events)
        cursor = data.get("next_cursor")
        conn.execute("INSERT OR REPLACE INTO meta VALUES ('next_cursor', ?)", (cursor,))
        conn.commit()

        page += 1
        tot_e += n_e
        tot_m += n_m
        if page % 20 == 0 or not cursor:
            last = events[-1].get("startDate", "?")[:10] if events else "?"
            print(f"page {page:5d} | {tot_e:7d} events | {tot_m:8d} markets | "
                  f"dernier startDate {last} | {time.time() - t0:5.0f}s")

        if not cursor or not events:
            conn.execute("INSERT OR REPLACE INTO meta VALUES ('done', '1')")
            conn.commit()
            break
        if args.max_pages and page >= args.max_pages:
            print(f"Arrêt après {page} pages (--max-pages). Relance pour continuer.")
            break
        time.sleep(args.sleep)

    n_ev = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    n_mk = conn.execute("SELECT COUNT(*) FROM markets").fetchone()[0]
    print(f"\nBase : {DB_PATH}\n  {n_ev} events, {n_mk} markets")
    conn.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrompu : relance le script pour reprendre.")
        sys.exit(1)
