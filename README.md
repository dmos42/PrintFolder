# PrintFolder

Programme (Python 3, aucune dépendance externe) qui affiche les fichiers d'un
dossier sous forme d'arborescence interactive, permet de cocher ceux à
imprimer, puis les envoie à l'imprimante physique.

Deux interfaces :
- **Graphique** (tkinter, inclus avec Python) : `python3 print_folder_gui.py`
- **Ligne de commande** : `python3 print_selector.py`

## Fonctionnalités

- Arborescence du dossier avec cases à cocher (`[ ]` / `[x]`)
- Cocher un dossier = sélectionner tous ses fichiers
- Recherche par mot-clé, tri par nom / taille / date
- Prévisualisation (nombre de fichiers et taille totale) avant impression
- Impression individuelle par fichier avec récapitulatif (succès / échecs)
- Portable : Windows (`os.startfile`), macOS (`lpr`), Linux (`lp`)

## Utilisation (graphique)

```bash
python3 print_folder_gui.py
```

Choisir le dossier racine, cocher les fichiers (clic sur la case ☐, ou barre
espace sur la sélection), puis « Imprimer la sélection ». Recherche, tri
(nom/taille/date), tout cocher/décocher et prévisualisation sont intégrés.

## Utilisation (ligne de commande)

```bash
python3 print_selector.py
```

Puis saisir le chemin du dossier racine. Commandes : `numéro` = cocher/décocher,
`a` = tout, `n` = rien, `r` = recherche, `t` = tri, `v` = valider, `q` = quitter.

## Exemple

Voir `examples/demo_docs/` (dossier de démonstration) et
`examples/demo_session.txt` (session type).

## AppImage

Une AppImage Linux est disponible dans les [releases](../../releases).
