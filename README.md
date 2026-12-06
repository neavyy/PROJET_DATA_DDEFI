# PROJET_DATA_DDEFI · Insiders sur Polymarket

Projet de data science (Centrale Méditerranée, DDEFI) : **détecter les paris d'insiders sur Polymarket
et décider s'il faut les copier**.
Simulation sur historique uniquement, aucun ordre réel.

Le détail (décision, cible `informed`, métrique, garde-fous, plan) est dans
[`docs/cahier-des-charges.md`](docs/cahier-des-charges.md).

## Contenu du repo

| Chemin | Rôle |
|---|---|
| `docs/cahier-des-charges.md` | cadrage du projet |
| `polymarket_db/build_db.py` | collecte des events et markets (Gamma API) → `data/polymarket.db` |
| `polymarket_db/export_csv.py` | export de `polymarket.db` en CSV |
| `polymarket_db/fetch_trades.py` | collecte des transactions d'une sélection de marchés résolus (Data API v2) → `data/trades.db` |
| `polymarket_db/README.md` | documentation détaillée des scripts et des tables |
| `analyse.ipynb` | notebook d'analyse (vide pour l'instant) |

## Les données ne sont pas dans le repo

Les bases font plusieurs Go (`polymarket.db` ≈ 5,3 Go, CSV ≈ 8,7 Go) : le dossier `polymarket_db/data/`
est exclu par le `.gitignore`. Pour les avoir, soit on se les échange directement (Drive, WeTransfer…),
soit on relance les scripts. Un VPN est nécessaire depuis la France (blocage DNS de l'ANJ).

## Démarrage

```bash
cd polymarket_db
pip install -r requirements.txt
python build_db.py            # ~1 h : events et markets depuis 2024
python export_csv.py          # CSV des markets
python fetch_trades.py        # trades de 2 000 marchés résolus (tester d'abord avec --max-markets 20)
python fetch_trades.py --export
```

## Avancement

- [x] Base des events / markets depuis janvier 2024
- [x] Script de collecte des trades par marché
- [ ] Collecte des trades lancée
- [ ] Historique des portefeuilles (âge du compte)
- [ ] Baseline naïve, régression logistique, gradient boosting, validation temporelle

## Équipe

Mathieu Jacquet, Yolan Peron, Priscille Koehl.
