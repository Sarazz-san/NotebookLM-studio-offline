# NotebookLM Studio Offline

Studio Offline copie les artefacts NotebookLM dans une bibliothèque locale, puis les lit sans dépendre de l’écran Google.

## Prérequis

- Python 3.11 ou plus
- Node.js 22 ou plus
- Un navigateur Chrome, Chromium ou Edge pour la connexion

## Installation

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e "./sync[dev,server,browser]"
cd app && npm ci && npm run build && cd ..
```

Sous Windows, activez l’environnement avec `.venv\Scripts\Activate.ps1`, puis lancez `.\start.ps1`.

## Lancement

```bash
./start.sh
```

Le serveur écoute uniquement sur `http://127.0.0.1:8765`. Relancer `./start.sh` ou `.\start.ps1` arrête l’ancien serveur Studio Offline et reconstruit l’interface si les sources ont changé.

1. Connectez le compte NotebookLM. Une fenêtre Chrome, Chromium ou Edge s’ouvre pour la connexion Google.
2. Le catalogue reprend les notebooks renvoyés par NotebookLM, y compris ceux qui n’ont encore aucun fichier local.
3. Ouvrez un notebook et téléchargez les artefacts terminés : audio, vidéo, slides, infographie, rapport, quiz, flashcards, tableau, mind map, et tout autre type pour lequel NotebookLM fournit un fichier.
4. Les fichiers restent lisibles ensuite, même si la session a expiré. Chaque type a un lecteur hors ligne. Sur grand écran, le lecteur s’ouvre dans la page, à gauche de la liste.

Les détails d’installation Python, de session et de commandes sont dans [sync/README.md](sync/README.md). Les formats lus par l’interface sont dans [app/docs/formats.md](app/docs/formats.md).

## Tests

```bash
cd sync && python -m pytest
cd app && npm test && npm run build
```
