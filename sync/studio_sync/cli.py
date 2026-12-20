from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path

from .adapter.notebooklm_py import NotebookLMPyAdapter
from .sync_engine import SyncEngine


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="studio-sync")
    parser.add_argument("--library", type=Path, default=None)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("login")
    sub.add_parser("list")
    sync = sub.add_parser("sync")
    sync.add_argument("--library", dest="library_sync", type=Path)
    sync.add_argument("--notebook")
    sync.add_argument("--type")
    sync.add_argument("--dry-run", action="store_true")
    sync.add_argument("--force", action="store_true")
    sync.add_argument("--verbose", action="store_true")
    sync.add_argument("--delay", type=float, default=1.0, help="délai entre les retries (secondes)")
    sync.add_argument("--retries", type=int, default=3, help="nombre de retries par artefact")
    serve = sub.add_parser("serve", help="serveur local pour l'interface")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--delay", type=float, default=1.0)
    serve.add_argument("--retries", type=int, default=3)
    return parser


def _configure_logging(verbose: bool) -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    app_logger = logging.getLogger("studio_sync")
    app_logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    # notebooklm-py/httpx can emit request headers at DEBUG; keep provider logs quiet.
    for name in ("notebooklm", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    _configure_logging(getattr(args, "verbose", False))
    default_library = Path(__file__).resolve().parents[2] / "library"
    library = (getattr(args, "library_sync", None) or args.library
               or Path(os.environ.get("STUDIO_SYNC_LIBRARY", str(default_library))))
    project_root = Path(__file__).resolve().parents[2]
    session_value = os.environ.get("STUDIO_SYNC_SESSION")
    session = None
    if session_value:
        session_path = Path(session_value)
        session = session_path if session_path.is_absolute() else project_root / session_path
    source = NotebookLMPyAdapter(session)
    if args.command == "login":
        try:
            source.login()
        except RuntimeError as exc:
            print(f"Erreur : {exc}")
            return 1
        return 0
    if args.command == "list":
        try:
            for notebook in source.list_notebooks():
                print(f"{notebook.id}\t{notebook.title}")
        except RuntimeError as exc:
            if str(exc) == "SESSION_EXPIRED":
                print("Session expirée : lancez `studio-sync login`, puis cliquez sur Actualiser.")
                return 1
            raise
        return 0
    if args.command == "serve":
        try:
            import uvicorn
            from .server import create_app
        except ImportError as exc:
            print("Erreur : installez le serveur avec `python -m pip install -e \".\\sync[server]\"`.")
            return 1
        app_dist = project_root / "app" / "dist"
        app = create_app(source, library, delay=args.delay, retries=args.retries, app_dist=app_dist,
                         app_origin=os.environ.get("STUDIO_SYNC_APP_ORIGIN"))
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
        return 0
    if args.dry_run:
        engine = SyncEngine(source, library, dry_run=True, force=args.force,
                            delay=args.delay, retries=args.retries)
        try:
            failures = engine.sync(args.notebook, args.type)
        except RuntimeError as exc:
            if str(exc) == "SESSION_EXPIRED":
                print("Session expirée : lancez `studio-sync login`, puis cliquez sur Actualiser.")
                return 1
            raise
        stats = engine.stats
        if stats.discovered == 0:
            if args.type and args.notebook:
                print(f"0 artefact de type {args.type} dans ce notebook.")
            elif args.type:
                print(f"0 artefact de type {args.type}.")
            elif args.notebook:
                print("0 artefact dans ce notebook.")
            else:
                print("0 artefact.")
        else:
            print("Dry-run : " + ", ".join(f"{key}={value}" for key, value in sorted(stats.by_type.items())))
            print("Notebooks : " + ", ".join(f"{key}={value}" for key, value in sorted(stats.by_notebook.items())))
        print(f"Résumé : téléchargés={stats.downloaded}, ignorés={stats.skipped}, échecs={len(stats.failures)}")
        return 1 if failures else 0
    print("Le téléchargement en ligne de commande est désactivé : utilisez `studio-sync serve` et l'interface.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
