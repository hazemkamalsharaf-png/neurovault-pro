"""Geometry audit: find clipped labels and widgets outside their parent."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEMO = ROOT / "screenshots" / ".audit"
DEMO.mkdir(parents=True, exist_ok=True)
os.environ["NEUROVAULT_DATA_DIR"] = str(DEMO)

from neurovault.db import DbManager  # noqa: E402
from neurovault.settings import SettingsManager  # noqa: E402
from neurovault.ui.app import NeuroVaultApp  # noqa: E402
from neurovault.worker import AiWorker  # noqa: E402

PAGE_NAMES = {
    0: "dashboard",
    1: "vault",
    2: "clips",
    3: "chat",
    4: "settings",
}


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


def audit(app, size: str) -> list[str]:
    problems: list[str] = []

    for index, name in PAGE_NAMES.items():
        app.show_page(index)
        for _ in range(3):
            app.update_idletasks()
            app.update()
        time.sleep(0.25)
        app.update()

        for widget in walk(app):
            try:
                if not widget.winfo_ismapped():
                    continue
                width = widget.winfo_width()
                height = widget.winfo_height()
            except Exception:
                continue

            parent = widget.master
            if parent is None:
                continue
            p_width = parent.winfo_width()
            p_height = parent.winfo_height()
            widget_class = widget.__class__.__name__
            if width < 2 or height < 2 or p_width < 2:
                continue

            x = widget.winfo_x()
            y = widget.winfo_y()
            if x + width > p_width + 2:
                problems.append(
                    f"[{size}/{name}] {widget_class} overflows horizontally: "
                    f"x={x} w={width} parent_w={p_width}"
                )
            scrolls = parent.winfo_class() == "Canvas"  # taller content is the point
            if y + height > p_height + 2 and not scrolls:
                problems.append(
                    f"[{size}/{name}] {widget_class} overflows vertically: "
                    f"y={y} h={height} parent_h={p_height}"
                )

            text = ""
            try:
                text = str(widget.cget("text"))
            except Exception:
                pass
            if text and len(text) > 3:
                req = widget.winfo_reqwidth()
                if width + 2 < req and widget_class in ("CTkLabel", "CTkButton"):
                    problems.append(
                        f"[{size}/{name}] {widget_class} clipped text "
                        f"{text[:40]!r}: width={width} needs={req}"
                    )
    return problems


def main() -> int:
    db = DbManager(DEMO / "audit.db")
    db.init_schema()
    if db.count_snippets() == 0:
        snippet_id = db.save_snippet(
            "A very long snippet title that should be truncated elegantly in the vault list",
            "python",
            "print('hello')\n" * 3,
            "Demo summary for the geometry audit.",
        )
        db.set_tags_for_snippet(snippet_id, ["demo", "audit"])
        db.add_clip("A clipboard entry long enough to be truncated on narrow windows " * 2)

    settings = SettingsManager(DEMO / "settings.json")
    settings.set_clipboard_enabled(False)  # no real clipboard access during audits
    worker = AiWorker(settings)
    app = NeuroVaultApp(db=db, worker=worker, settings_mgr=settings)

    all_problems: list[str] = []
    for size, geometry in (("default", "1320x820"), ("minimum", "1024x680")):
        app.geometry(geometry)
        app.update()
        all_problems.extend(audit(app, size))

    app.dispatcher.close()
    app.destroy()

    if all_problems:
        print("\n".join(all_problems))
    else:
        print("No geometry problems found.")
    return 1 if all_problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
