"""NeuroVault Pro — application entry point."""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from neurovault import paths  # noqa: E402


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="neurovault", description="NeuroVault Pro")
    parser.add_argument("--debug", action="store_true", help="enable verbose logging")
    parser.add_argument(
        "--data-dir",
        metavar="PATH",
        help="store the database and settings in PATH instead of the default",
    )
    parser.add_argument(
        "--reset-settings",
        action="store_true",
        help="delete settings.json, then exit",
    )
    return parser.parse_args(argv)


def _setup_logging(debug: bool) -> None:
    paths.ensure_dirs()
    handlers: list[logging.Handler] = [
        logging.handlers.RotatingFileHandler(
            paths.log_dir() / "neurovault.log",
            maxBytes=2_000_000,
            backupCount=2,
            encoding="utf-8",
        ),
    ]
    if sys.stdout is not None:  # a windowed .exe has no console
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.DEBUG if debug else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )


def run() -> int:
    args = _parse_args()
    if args.data_dir:
        os.environ["NEUROVAULT_DATA_DIR"] = str(Path(args.data_dir).expanduser())

    _setup_logging(args.debug)
    logger = logging.getLogger("neurovault")

    if args.reset_settings:
        target = paths.settings_path()
        if target.exists():
            target.unlink()
            print(f"Removed {target}")
        else:
            print(f"No settings file at {target}")
        return 0

    import customtkinter as ctk  # noqa: F401 — fail fast if the GUI stack is missing

    from neurovault.db import DbManager
    from neurovault.settings import SettingsManager
    from neurovault.ui.app import NeuroVaultApp
    from neurovault.worker import AiWorker

    logger.info("Data directory: %s", paths.data_dir())

    settings_mgr = SettingsManager(paths.settings_path())
    db = DbManager(paths.db_path())
    db.init_schema()

    worker = AiWorker(settings_mgr)
    worker.start()

    app = NeuroVaultApp(db=db, worker=worker, settings_mgr=settings_mgr)
    try:
        app.mainloop()
    finally:
        worker.stop()
        logger.info("Closed.")
    return 0


def main() -> int:
    try:
        return run()
    except Exception:  # noqa: BLE001 — last-resort crash dialog
        logging.getLogger("neurovault").exception("Fatal error")
        try:
            from tkinter import messagebox

            messagebox.showerror(
                "NeuroVault Pro",
                "NeuroVault hit a fatal error. See the log in:\n\n"
                f"{paths.log_dir() / 'neurovault.log'}",
            )
        except Exception:  # noqa: BLE001
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
