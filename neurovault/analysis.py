"""Summary and tags for a saved snippet, shared by every page that saves one."""

from __future__ import annotations

import json
import logging
from typing import Callable, Optional

logger = logging.getLogger(__name__)

OnDone = Callable[[Optional[str]], None]


def analyze_snippet(db, worker, dispatcher, snippet_id: int, content: str, on_done: OnDone) -> None:
    """Queue both AI jobs; ``on_done(error)`` runs on the UI thread at the end.

    ``error`` is ``None`` only when the summary *and* the tags were stored.
    """
    errors: list[str] = []
    pending = {"summary", "tags"}

    def finish(job: str, error: Optional[str]) -> None:
        if error:
            logger.warning("%s failed for snippet %s: %s", job, snippet_id, error)
            errors.append(error)
        pending.discard(job)
        if not pending:
            on_done(errors[0] if errors else None)

    def store_summary(result: str, error: Optional[str]) -> None:
        if not error:
            db.update_snippet_summary(snippet_id, result)
        finish("summary", error)

    def store_tags(result: str, error: Optional[str]) -> None:
        if not error:
            tags = json.loads(result)
            if tags:
                db.set_tags_for_snippet(snippet_id, tags)
            else:
                error = "The model suggested no usable tags."
        finish("tags", error)

    worker.summarize(content, lambda r, e: dispatcher.post(store_summary, r, e))
    worker.auto_tag(content, lambda r, e: dispatcher.post(store_tags, r, e))
