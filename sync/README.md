# NotebookLM Studio Offline â€” synchronisation

## Installation Windows depuis zÃ©ro

Installez Python 3.11, puis ouvrez PowerShell dans la racine du projet.
Installez ensuite `uv` (la commande officielle fonctionne sans privilÃ¨ges
administrateur) :

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Fermez et rouvrez PowerShell pour recharger le `PATH`, puis :

```powershell
cd sync
uv sync --extra dev
uv sync --extra browser
uv run playwright install chromium
uv run studio-sync --help
```

### Installation avec pip

Depuis la racine du projet, crÃ©ez un environnement virtuel propre puis
installez le package en mode editable :

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .\sync
python -m pip install -e ".\sync[browser]"
playwright install chromium
studio-sync --help
```

Lâ€™environnement doit utiliser Python 3.11, conformÃ©ment Ã  la contrainte du
projet (`>=3.11`).

## Authentification

La connexion se lance directement depuis le bouton « Se connecter à NotebookLM »
de l'interface. L'application ouvre le navigateur système installé (Edge sous
Windows, Chrome ailleurs) et ne télécharge pas Chromium bundled. Installez
l'extra navigateur avec `python -m pip install -e ".\sync[browser]"`.
Le navigateur peut être choisi avec `STUDIO_SYNC_LOGIN_BROWSER` (`msedge`,
`chrome`, `firefox` ou `brave`).
Le bouton « Se déconnecter » supprime ensuite la session locale persistée.

Sans configuration, `notebooklm-py` utilise le profil natif
`~/.notebooklm/profiles/default/storage_state.json`. Pour utiliser un fichier
personnalisÃ©, dÃ©finissez `STUDIO_SYNC_SESSION` ; un chemin relatif est rÃ©solu
depuis la racine du projet et est transmis Ã  `login` et au client.

Le profil utilisé est explicitement default afin que login, le serveur et les téléchargements lisent tous la même session. Il peut être remplacé avec STUDIO_SYNC_PROFILE. Le client garde la session active avec le keepalive natif de 
otebooklm-py (600 secondes) et persiste les cookies renouvelés dans le profil.

## Utilisation

```powershell
uv run studio-sync list
uv run studio-sync sync
uv run studio-sync sync --notebook NOTEBOOK_ID --type report
uv run studio-sync sync --dry-run --verbose
uv run studio-sync sync --force
uv run studio-sync serve --port 8765
```

## Serveur local pour l'interface

Le serveur utilise FastAPI et Uvicorn. Il Ã©coute exclusivement sur
`127.0.0.1`; le proxy Vite de l'application appelle donc le serveur sans
CORS ouvert. Installez les dÃ©pendances avec `uv sync --extra server` ou
`python -m pip install -e ".\\sync[server]"`, puis lancez :

```powershell
studio-sync serve
```

Les listes sont mises en cache cinq minutes. Les tÃ©lÃ©chargements sont
dÃ©clenchÃ©s uniquement par `POST /api/artifacts/download`; audio et vidÃ©o
exigent `confirm_heavy=true`. Les fichiers sont servis en lecture seule sous
`/library/`, avec protection contre la traversÃ©e de chemin.

`--dry-run` parcourt les notebooks et artefacts sans Ã©crire de fichier.
AprÃ¨s une premiÃ¨re synchronisation, un artefact dont `source_updated_at` est
absent reste rÃ©utilisÃ© si tous ses fichiers du manifeste existent et ont le
bon SHA-256. `--force` ignore cette optimisation et retÃ©lÃ©charge tout.

La bibliothÃ¨que est `../library` quand la commande est lancÃ©e depuis `sync`
et peut Ãªtre remplacÃ©e avec `--library` ou `STUDIO_SYNC_LIBRARY`.

