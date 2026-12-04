# Base de données Polymarket (Gamma API)

Collecte tous les **events** Polymarket (et leurs **markets**) dont la date de début est postérieure au 1er janvier 2024,
via l'endpoint `GET https://gamma-api.polymarket.com/events/keyset`.

## Marchés exclus

Les marchés crypto récurrents courts de type « Up or Down » / « Above » sont exclus de la base finale :

| Tag Polymarket | Durée | Où est-il exclu ? |
|---|---|---|
| `5M`  | 5 minutes  | à la collecte (`build_db.py`, filtre serveur `exclude_tag_id`) |
| `15M` | 15 minutes | à la collecte (`build_db.py`, filtre serveur `exclude_tag_id`) |
| `1H`  | 1 heure    | à l'export (`export_csv.py`, via la table `event_tags`) |
| `4H`  | 4 heures   | à l'export (`export_csv.py`, via la table `event_tags`) |

Les 5M/15M représentent la grande majorité des events récents : les exclure dès la collecte divise fortement
le temps de run. Les 1H/4H restent dans `polymarket.db` (on peut les étudier à part) mais sont retirés des CSV.
Pour tout garder dans les CSV : `python export_csv.py --exclude-tags` (liste vide).

## Temps de run

Environ **1 heure** pour une collecte complète de janvier 2024 à décembre 2026 (~5 200 pages de 100 events,
0,4 s par page au début, ~1 s pour les pages récentes qui contiennent plus de 1 000 markets).
Résultat au 2 décembre 2026 : base SQLite de **5,3 Go**, 516 098 events et 5 297 787 markets
(dont 84 231 events / 260 446 markets tagués `1H`, retirés à l'export).
Les CSV pèsent ~8,7 Go au total (`markets_with_events.csv` ≈ 4,5 Go).

**Accès depuis la France** : Polymarket est bloqué par les fournisseurs d'accès (blocage DNS ANJ).
Il faut un VPN vers un autre pays pour lancer `build_db.py`.

Le script peut être interrompu (Ctrl+C) à tout moment : relancé, il reprend au dernier curseur.
Ne pas lire la base (export, notebook) pendant la collecte : SQLite verrouille le fichier en écriture.

## Utilisation

```bash
pip install -r requirements.txt
python build_db.py        # collecte -> data/polymarket.db (reprend automatiquement si interrompu)
python export_csv.py      # export -> data/csv/*.csv
```

Options utiles :
- `python build_db.py --reset` : repart de zéro
- `python build_db.py --exclude-tags 15M 5M 1H 4H` : exclut aussi les 1H/4H dès la collecte (run plus court)
- `python build_db.py --since 2025-01-01` : autre date de départ
- `python export_csv.py --no-description` : CSV plus légers, sans les textes de règles

## Tables

| Table        | Contenu |
|--------------|---------|
| `events`     | un event (question « parapluie », ex. *Élection présidentielle US 2024*), tags concaténés, volume, dates |
| `markets`    | les marchés binaires d'un event (`event_id`), issues, prix, `winning_outcome` déduit si clos |
| `event_tags` | liaison event ↔ tag (pour filtrer par catégorie : `politics`, `sports`, `crypto`…) |
| `meta`       | curseur de pagination pour la reprise |

`markets_with_events.csv` = markets joints aux infos principales de leur event, la table la plus pratique pour l'analyse.

Charger dans le notebook :

```python
import pandas as pd, sqlite3
conn = sqlite3.connect("polymarket_db/data/polymarket.db")
markets = pd.read_sql("SELECT * FROM markets", conn)
```
