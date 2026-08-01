"""FastAPI app assembly for the Workout Data Sync web UI."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from workout_data_sync.web_preview import build_preview_summaries
from workout_data_sync.web_routes import (
    apply_post,
    import_post,
    index,
    preview_get,
    resolve_get,
    resolve_post,
    result_get,
    router,
    store,
)

app = FastAPI(title="Workout Data Sync")
app.include_router(router)

_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
if _STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

_import_state = store.sessions


def _preview_summaries(payloads, template_ids):
    return [summary.__dict__.copy() for summary in build_preview_summaries(payloads, template_ids)]


__all__ = [
    "_import_state",
    "_preview_summaries",
    "app",
    "apply_post",
    "import_post",
    "index",
    "preview_get",
    "resolve_get",
    "resolve_post",
    "result_get",
]
