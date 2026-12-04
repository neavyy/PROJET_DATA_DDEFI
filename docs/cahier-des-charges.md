# Cahier des charges · équipe Insiders

## La question

Comment détecter les insiders et répliquer leurs achats ?

## 1. La décision

Le trader du hedge fund, à chaque nouveau pari remonté par l'API : copier le pari tout de suite, ou ne rien faire.
Copier un pari non informé : mise perdue la plupart du temps ; rater un pari informé : gain manqué, car le prix monte dès que l'information devient publique.

## 2. La cible

informed = 1 si le pari est un gros pari, placé à bas prix (issue jugée improbable) sur l'issue qui finit gagnante, peu avant la résolution ; prédit à l'instant du pari, connu à la résolution du marché.
Le score d'un portefeuille agrège ensuite les prédictions sur ses paris.

## 3. La métrique

Précision des alertes (part des paris signalés réellement informés), pour un nombre d'alertes par jour fixé ; utile si elle dépasse le prix moyen payé, seuil de rentabilité pour le trader.
Suivi : log-loss sur le jeu de validation.

## 4. Les garde-fous

Aucun ordre réel passé, simulation sur historique uniquement ; aucune recherche de l'identité derrière
un portefeuille, adresses pseudonymes seulement ; aucune donnée postérieure à l'instant du pari.
Projet de recherche, pas un conseil d'investissement : Polymarket est interdit en France. Validé par : le risk manager.

## 5. Les données

Gamma API (collectée : 431 867 events intégrant 5 037 341 markets depuis janvier 2024) ;
transactions par portefeuille via la Data API de Polymarket, sur une sélection de marchés résolus ; 
plan B : transactions on-chain sur Polygon. Manque : l'heure où l'information devient publique, approchée par la date de clôture du marché.

## 6. Le plan

Naïf : alerter sur tout pari supérieur à un montant donné à un prix inférieur à 0,2 ; régression logistique ;
gradient boosting ; validation temporelle (entraînement sur les marchés les plus anciens).
Jalons : 16 déc., [à compléter], final. Rôles : Mathieu, researcher (données et modèle) ; Yolan, trader (décision et métrique) ; Priscille, risk manager (garde-fous et validation).

## Qui nous sommes

Persona : les researchers d'un hedge fund, au service du trader qui réalise l'arbitrage ; validé par : le risk manager.

- Mathieu Jacquet : Centrale Med, data guy ; researcher.
- Yolan Peron : Centrale Med, finance guy ; trader.
- Priscille Koehl : Centrale Med, [expérience à compléter] ; risk manager.