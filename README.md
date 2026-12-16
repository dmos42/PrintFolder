# PrintFolder

Programme en ligne de commande (Python 3, aucune dépendance) qui affiche les
fichiers d'un dossier sous forme d'arborescence interactive, permet de cocher
ceux à imprimer, puis les envoie à l'imprimante physique.

## Fonctionnalités

- Arborescence du dossier avec cases à cocher (`[ ]` / `[x]`)
- Cocher un dossier = sélectionner tous ses fichiers
- Recherche par mot-clé, tri par nom / taille / date
- Prévisualisation (nombre de fichiers et taille totale) avant impression
- Impression individuelle par fichier avec récapitulatif (succès / échecs)
- Portable : Windows (`os.startfile`), macOS (`lpr`), Linux (`lp`)

## Utilisation

```bash
python3 print_selector.py
```

Puis saisir le chemin du dossier racine. Commandes disponibles :
`numéro` = cocher/décocher, `a` = tout sélectionner, `n` = tout désélectionner,
`r` = recherche, `t` = tri, `v` = valider et imprimer, `q` = quitter.

## Exemple

Voir `examples/demo_docs/` (dossier de démonstration) et
`examples/demo_session.txt` (session type).

## AppImage

Une AppImage Linux est disponible dans les [releases](../../releases).
