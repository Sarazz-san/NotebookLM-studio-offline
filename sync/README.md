# NotebookLM Studio Offline — synchronisation

## Installation

Python 3.11 ou plus est requis. Depuis la racine du projet :

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e "./sync[dev,server,browser]"
studio-sync --help
```

Sous Windows, les mêmes commandes passent par `py -3.11 -m venv .venv` et `.venv\Scripts\Activate.ps1`.

`uv` reste utilisable :

```bash
cd sync
uv sync --extra dev --extra server --extra browser
uv run studio-sync --help
```

## Authentification

La connexion se lance depuis le bouton « Se connecter à NotebookLM ». L’application ouvre Chrome, Chromium ou Edge, puis vérifie que la session permet de lire les notebooks. Sans `STUDIO_SYNC_LOGIN_BROWSER`, le premier navigateur installé parmi chrome, chromium et msedge est utilisé.

Sans configuration, `notebooklm-py` utilise `~/.notebooklm/profiles/default/storage_state.json`. `STUDIO_SYNC_SESSION` accepte un autre fichier ; un chemin relatif part de la racine du projet. `STUDIO_SYNC_PROFILE` remplace le profil `default`.

« Se déconnecter » supprime la session locale.

## Utilisation

```bash
studio-sync list
studio-sync sync --dry-run --verbose
studio-sync serve --port 8765
```

Le téléchargement se fait depuis l’interface. `studio-sync sync` sans `--dry-run` refuse d’écrire, pour laisser la sélection à l’écran.

Le serveur écoute uniquement sur `127.0.0.1`. Les listes distantes sont mises en cache cinq minutes. Si la session manque, `/api/notebooks` et la liste d’artefacts répondent depuis `library/manifest.json`.

Les téléchargements passent par `POST /api/artifacts/download`. L’audio et la vidéo exigent `confirm_heavy=true`. Les fichiers sont servis sous `/library/`, sans traversée de chemin.

La bibliothèque par défaut est `library/` à la racine. `--library` ou `STUDIO_SYNC_LIBRARY` la remplace.
