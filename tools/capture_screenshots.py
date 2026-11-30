"""Render every page to screenshots/ using a throwaway demo database."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEMO_DIR = ROOT / "screenshots" / ".demo"
DEMO_DIR.mkdir(parents=True, exist_ok=True)
os.environ["NEUROVAULT_DATA_DIR"] = str(DEMO_DIR)

from PIL import ImageGrab  # noqa: E402

from neurovault.db import DbManager  # noqa: E402
from neurovault.settings import SettingsManager  # noqa: E402
from neurovault.ui.app import NeuroVaultApp  # noqa: E402
from neurovault.worker import AiWorker  # noqa: E402

DEMO_DB = DEMO_DIR / "neurovault.db"
if DEMO_DB.exists():
    DEMO_DB.unlink()
for suffix in ("-wal", "-shm"):
    leftover = Path(str(DEMO_DB) + suffix)
    if leftover.exists():
        leftover.unlink()

db = DbManager(DEMO_DB)
db.init_schema()

SEED = [
    (
        "SQLite WAL mode setup",
        "python",
        "conn = sqlite3.connect('app.db')\n"
        "conn.execute('PRAGMA journal_mode=WAL')\n"
        "conn.execute('PRAGMA synchronous=NORMAL')",
        "Enables write-ahead logging so readers never block the writer.",
        ["sqlite", "concurrency"],
    ),
    (
        "CustomTkinter thread-safe updates",
        "python",
        "def post(self, fn, *args):\n"
        "    self._queue.put((fn, args))\n\n"
        "def _drain(self):\n"
        "    while not self._queue.empty():\n"
        "        fn, args = self._queue.get_nowait()\n"
        "        fn(*args)",
        "Marshals worker-thread callbacks onto the Tk main loop with a queue.",
        ["tkinter", "threading"],
    ),
    (
        "NinjaTrader ATM template notes",
        "markdown",
        "# ATM strategy\n- 2 contracts, 10 tick stop\n- scale out at 20 ticks\n"
        "- move to breakeven after TP1",
        "Personal trading checklist for the London session.",
        ["trading", "ict"],
    ),
]

for title, language, content, summary, tags in SEED:
    snippet_id = db.save_snippet(title, language, content, summary)
    db.set_tags_for_snippet(snippet_id, tags)

db.append_chat_message("user", "What do I use for concurrency in SQLite?")
db.append_chat_message(
    "assistant",
    "Your SQLite WAL mode setup enables write-ahead logging, so readers never "
    "block the writer. Keep synchronous=NORMAL for a good speed/durability "
    "trade-off.",
)

CLIPS = [
    "SELECT username, created_at FROM users ORDER BY created_at DESC LIMIT 20;",
    "pip install --upgrade customtkinter pyinstaller",
    "NQ: wait for the 09:30 sweep of Asia low, then displacement back into the FVG.",
    "https://github.com/hazemkamalsharaf-png/neurovault-pro",
    "TODO: trim the RAG context to five snippets before sending.",
]
for text in CLIPS:
    db.add_clip(text)
db.toggle_clip_pin(1)

settings = SettingsManager(DEMO_DIR / "settings.json")
settings.set_clipboard_enabled(False)  # never read the real clipboard while capturing
worker = AiWorker(settings)
app = NeuroVaultApp(db=db, worker=worker, settings_mgr=settings)
app.geometry("1320x820+80+60")
app.update_idletasks()
app.deiconify()
app.lift()
app.attributes("-topmost", True)  # ImageGrab reads the screen, so stay on top
app.update()
time.sleep(0.4)

PAGES = {
    "01-dashboard": 0,
    "02-vault": 1,
    "03-clips": 2,
    "04-chat": 3,
    "05-settings": 4,
}
OUT = ROOT / "screenshots"
OUT.mkdir(exist_ok=True)

for name, index in PAGES.items():
    app.show_page(index)
    app.lift()
    app.update()
    time.sleep(0.6)
    app.update()
    x, y = app.winfo_rootx(), app.winfo_rooty()
    width, height = app.winfo_width(), app.winfo_height()
    image = ImageGrab.grab(bbox=(x, y, x + width, y + height))
    image.save(OUT / f"{name}.png")
    print(f"saved {OUT / f'{name}.png'} ({width}x{height})")

app.attributes("-topmost", False)
app.dispatcher.close()
app.destroy()
