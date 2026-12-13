# Schéma de la base `polymarket.db`

Base SQLite (`polymarket_db/data/polymarket.db`) construite par `polymarket_db/build_db.py` à partir de l'API Gamma de Polymarket (`/events/keyset`).
État constaté le 13/12/2026 (collecte terminée le 02/12/2026, `meta.done = 1`).

| Table | Lignes | Rôle |
|---|---:|---|
| `events` | 516 098 | une question « parapluie » (ex. *Nevada Senate Election Winner*) |
| `markets` | 5 297 787 | un marché binaire Oui/Non rattaché à un event |
| `event_tags` | 2 537 465 | liaison event ↔ tag (7 048 tags distincts) |
| `meta` | 3 | état de la collecte (curseur de reprise) |

Période couverte : `events.start_date` du 2024-01-02 au 2026-12-02.

---

## 1. Diagramme entité-relation

```mermaid
erDiagram
    events ||--|{ markets    : "events.id = markets.event_id (1 → n)"
    events ||--o{ event_tags : "events.id = event_tags.event_id (1 → n)"

    events {
        TEXT    id PK
        TEXT    slug
        TEXT    ticker
        TEXT    title
        TEXT    description
        TEXT    category "toujours NULL"
        TEXT    series_slug
        TEXT    tags "slugs séparés par |"
        TEXT    start_date "ISO 8601"
        TEXT    end_date
        TEXT    creation_date
        TEXT    closed_time
        INTEGER active "0/1"
        INTEGER closed "0/1"
        INTEGER archived "0/1"
        INTEGER restricted "0/1"
        INTEGER neg_risk "0/1"
        REAL    volume "USDC"
        REAL    liquidity
        REAL    open_interest
        INTEGER comment_count
        INTEGER n_markets
        TEXT    resolution_source
        TEXT    created_at
        TEXT    updated_at
    }

    markets {
        TEXT    id PK
        TEXT    event_id FK
        TEXT    slug
        TEXT    question
        TEXT    group_item_title
        TEXT    condition_id "id on-chain"
        TEXT    question_id
        TEXT    outcomes "JSON"
        TEXT    outcome_prices "JSON"
        TEXT    clob_token_ids "JSON"
        TEXT    winning_outcome "calculé"
        TEXT    start_date
        TEXT    end_date
        TEXT    closed_time
        INTEGER active
        INTEGER closed
        INTEGER archived
        REAL    volume
        REAL    volume_clob
        REAL    liquidity
        REAL    last_trade_price
        REAL    best_bid
        REAL    best_ask
        REAL    spread
        INTEGER neg_risk
        TEXT    fee
        TEXT    uma_resolution_status
        TEXT    resolved_by
        TEXT    created_at
        TEXT    updated_at
    }

    event_tags {
        TEXT event_id PK,FK
        TEXT tag_id PK
        TEXT tag_slug
        TEXT tag_label
    }

    meta {
        TEXT key PK
        TEXT value
    }
```

Vue simplifiée (si Mermaid n'est pas rendu) :

```
                    ┌──────────────────────┐
                    │        events        │
                    │──────────────────────│
                    │ id  (PK)             │
                    │ title, description   │
                    │ tags  "a|b|c"  ◄─────┼── copie dénormalisée de event_tags
                    │ dates, volume, ...   │
                    └──────────┬───────────┘
                     1         │          1
          ┌────────────────────┴───────────────────┐
          │ n                                       │ n
┌─────────▼────────────┐               ┌────────────▼─────────┐
│       markets        │               │      event_tags      │
│──────────────────────│               │──────────────────────│
│ id  (PK)             │               │ event_id (PK, FK)    │
│ event_id (FK)        │               │ tag_id   (PK)        │
│ question             │               │ tag_slug, tag_label  │
│ outcomes / prices    │               └──────────────────────┘
│ winning_outcome      │
│ volume, bid/ask ...  │               ┌──────────────────────┐
└──────────────────────┘               │  meta (indépendante) │
                                       │ key (PK) │ value      │
                                       └──────────────────────┘
```

---

## 2. Relations

| Relation | Cardinalité | Jointure | Remarques |
|---|---|---|---|
| `events` → `markets` | 1 → n (n ≥ 1) | `markets.event_id = events.id` | Aucun market orphelin, aucun event sans market. `events.n_markets` = nombre de markets de l'event. Index `idx_markets_event`. |
| `events` → `event_tags` | 1 → n (n ≥ 0) | `event_tags.event_id = events.id` | Un event porte en moyenne ~5 tags. Index `idx_tags_slug` pour filtrer par catégorie. |
| `event_tags` ↔ `events.tags` | redondance | — | `events.tags` est la même liste de slugs concaténée par `|`. Pour filtrer, préférer `event_tags`. |
| `meta` | aucune | — | Table technique, n'est liée à rien. |

> Il n'y a **pas de table `tags`** séparée : les infos d'un tag (`tag_slug`, `tag_label`) sont répétées dans chaque ligne de `event_tags`.
> Les clés étrangères sont déclarées (`REFERENCES events(id)`) mais SQLite ne les applique pas par défaut ; l'intégrité a été vérifiée à la main (0 orphelin).

---

## 3. Détail des tables

### `events` — 516 098 lignes

| Colonne | Type | Description |
|---|---|---|
| `id` | TEXT PK | identifiant Gamma de l'event |
| `slug`, `ticker` | TEXT | identifiants lisibles (URL `polymarket.com/event/<slug>`) |
| `title` | TEXT | intitulé de l'event |
| `description` | TEXT | règles de résolution (texte long) |
| `category` | TEXT | **toujours NULL** dans l'API actuelle → utiliser les tags |
| `series_slug` | TEXT | série récurrente éventuelle (ex. marchés quotidiens) |
| `tags` | TEXT | slugs des tags concaténés par `|` |
| `start_date`, `end_date`, `creation_date`, `closed_time`, `created_at`, `updated_at` | TEXT | dates ISO 8601 (UTC) |
| `active`, `closed`, `archived`, `restricted`, `neg_risk` | INTEGER | booléens 0/1 (`neg_risk` = event multi-issues mutuellement exclusives) |
| `volume`, `liquidity`, `open_interest` | REAL | montants en USDC |
| `comment_count` | INTEGER | nombre de commentaires |
| `n_markets` | INTEGER | nombre de markets de l'event |
| `resolution_source` | TEXT | source officielle de résolution (souvent vide) |

### `markets` — 5 297 787 lignes (5 128 612 clos, 169 175 ouverts)

| Colonne | Type | Description |
|---|---|---|
| `id` | TEXT PK | identifiant Gamma du market |
| `event_id` | TEXT FK | → `events.id` |
| `slug`, `question` | TEXT | question binaire posée |
| `group_item_title` | TEXT | libellé court dans l'event (ex. le nom du candidat) |
| `condition_id`, `question_id` | TEXT | identifiants on-chain (Polygon / UMA) |
| `outcomes` | TEXT (JSON) | ex. `["Yes", "No"]` |
| `outcome_prices` | TEXT (JSON) | prix final ou courant de chaque issue, ex. `["1", "0"]` |
| `clob_token_ids` | TEXT (JSON) | ids des tokens de chaque issue → clé pour l'historique de prix (API CLOB `prices-history`) |
| `winning_outcome` | TEXT | **calculé par `build_db.py`** : issue dont le prix ≥ 0,99 si le market est clos, sinon NULL (75 156 markets clos restent NULL : annulés, 50/50…) |
| `start_date`, `end_date`, `closed_time`, `created_at`, `updated_at` | TEXT | dates (attention : `closed_time` au format `2024-11-09 09:45:36+00`, différent des autres) |
| `active`, `closed`, `archived`, `neg_risk` | INTEGER | booléens 0/1 |
| `volume`, `volume_clob`, `liquidity` | REAL | USDC |
| `last_trade_price`, `best_bid`, `best_ask`, `spread` | REAL | carnet d'ordres au moment de la collecte (photo, pas un historique) |
| `fee` | TEXT | frais (souvent NULL) |
| `uma_resolution_status` | TEXT | ex. `resolved` |
| `resolved_by` | TEXT | adresse de l'oracle qui a résolu |

### `event_tags` — 2 537 465 lignes

| Colonne | Type | Description |
|---|---|---|
| `event_id` | TEXT PK, FK | → `events.id` |
| `tag_id` | TEXT PK | identifiant du tag |
| `tag_slug` | TEXT | ex. `politics`, `sports`, `crypto`, `1H` |
| `tag_label` | TEXT | libellé affiché (ex. `Politics`) |

Tags les plus fréquents : `sports` (344 k), `games` (340 k), `hide-from-new` (147 k), `recurring` (133 k),
`soccer` (127 k), `crypto` (111 k), `crypto-prices` (109 k), `up-or-down` (100 k), `1H` (84 k), `tennis` (61 k).

### `meta` — 3 lignes

| key | value actuelle | Rôle |
|---|---|---|
| `params` | `{"exclude_tag_id": [102467, 102892], "limit": 100, "start_date_min": "2024-01-01T00:00:00Z"}` | paramètres de la collecte (ids des tags `15M` / `5M` exclus) |
| `next_cursor` | NULL | curseur de reprise (NULL = fin atteinte) |
| `done` | `1` | collecte terminée |

---

## 4. Exemple concret (event `10018`)

```
events      id=10018  title="Nevada Senate Election Winner"  n_markets=3  volume=2 891 920  closed=1
  │
  ├─ markets  id=500105  group_item_title="Jacky Rosen"  outcome_prices=["1","0"]  winning_outcome="Yes"
  ├─ markets  id=500106  group_item_title="Sam Brown"    outcome_prices=["0","1"]  winning_outcome="No"
  ├─ markets  ... (1 autre)
  │
  └─ event_tags  politics | elections-2024 | senate-elections | us-presidential-election | rosen | brown | senate-1 | all
```

---

## 5. Requêtes types

```sql
-- Markets d'une catégorie avec leur event
SELECT m.*, e.title AS event_title
FROM markets m
JOIN events e      ON e.id = m.event_id
JOIN event_tags t  ON t.event_id = e.id
WHERE t.tag_slug = 'politics';

-- Exclure les marchés récurrents courts (comme export_csv.py)
SELECT * FROM events
WHERE id NOT IN (SELECT event_id FROM event_tags WHERE tag_slug IN ('5M','15M','1H','4H'));
```

## 6. Fichiers dérivés (`polymarket_db/data/csv/`, via `polymarket_db/export_csv.py`)

Sans les events tagués `5M`, `15M`, `1H`, `4H` :

| Fichier | Source | Lignes |
|---|---|---:|
| `events.csv` | `events` | 431 867 |
| `markets.csv` | `markets` | 5 037 341 |
| `event_tags.csv` | `event_tags` | 1 937 281 |
| `markets_with_events.csv` | `markets` + `event_slug`, `event_title`, `event_series_slug`, `event_tags`, `event_start_date`, `event_end_date`, `event_volume`, `event_n_markets` | 5 037 341 |

---

## 7. Base annexe `trades.db` (via `polymarket_db/fetch_trades.py`)

Base **séparée** (`polymarket_db/data/trades.db`) contenant les transactions d'un échantillon de marchés résolus,
collectées sur la Data API (`GET https://data-api.polymarket.com/v2/trades`). Elle ne modifie jamais `polymarket.db`.
Schéma tiré du script ; la base n'est pas encore construite sur toutes les machines.

Sélection par défaut : 2 000 marchés tirés au hasard (`--seed 42`) parmi les marchés clos avec `winning_outcome` connu,
hors tags `5M`/`15M`/`1H`/`4H`, volume ≥ 10 000 $ ; seuls les trades ≥ 100 $ sont gardés.

```mermaid
erDiagram
    markets ||--o{ trades : "markets.id = trades.market_id"
    markets ||--o| queue  : "markets.id = queue.market_id"

    markets {
        TEXT id PK "dans polymarket.db"
        TEXT condition_id
        TEXT clob_token_ids "JSON"
    }

    trades {
        TEXT    transaction_hash
        TEXT    condition_id
        TEXT    market_id FK
        TEXT    token_id "un des clob_token_ids"
        TEXT    proxy_wallet "adresse pseudonyme"
        TEXT    side "BUY / SELL"
        TEXT    outcome "ex. Yes"
        INTEGER outcome_index "999 = inconnu"
        REAL    size "nombre de parts"
        REAL    price "probabilité implicite"
        REAL    usdc "size x price"
        INTEGER timestamp "epoch secondes"
    }

    queue {
        TEXT    market_id PK
        TEXT    condition_id
        TEXT    status "pending / done / error"
        INTEGER n_trades
        TEXT    error
        TEXT    fetched_at
    }
```

| Table | Rôle |
|---|---|
| `trades` | une transaction par ligne ; unicité sur (`transaction_hash`, `token_id`, `proxy_wallet`, `side`, `size`, `price`) ; index sur `market_id`, `proxy_wallet`, `timestamp` |
| `queue` | file des marchés à collecter et leur statut (permet la reprise) |
| `meta` | paramètres de la collecte |

Liens avec `polymarket.db` (deux fichiers distincts → jointure via `ATTACH DATABASE`) :

- `trades.market_id` → `markets.id`
- `trades.condition_id` → `markets.condition_id`
- `trades.token_id` → un élément du JSON `markets.clob_token_ids`

```sql
ATTACH DATABASE 'polymarket_db/data/polymarket.db' AS pm;
SELECT t.*, m.question, m.winning_outcome
FROM trades t JOIN pm.markets m ON m.id = t.market_id;
```

Export : `python fetch_trades.py --export` → `polymarket_db/data/csv/trades_enriched.csv`.
