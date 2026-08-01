from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Annotated, Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from jinja2 import Environment, FileSystemLoader, select_autoescape

from workout_data_sync.csv_utils import parse_macrofactor_text
from workout_data_sync.exercise_maps import load_exercise_map
from workout_data_sync.hevy_matching import closest_hevy_titles
from workout_data_sync.mf_to_hevy_api import (
    ImportOptions,
    WorkoutImportError,
    build_workout_payloads,
    fetch_hevy_exercise_templates,
    post_workouts,
)
from workout_data_sync.web_preview import PreviewSummary, build_preview_summaries
from workout_data_sync.web_settings import (
    DEFAULT_EXERCISE_MAP_PATH,
    DEFAULT_PAGE_SIZE,
    DEFAULT_START_TIME,
    MAX_UPLOAD_BYTES,
    TEMPLATES_DIR,
    hevy_base_url,
)
from workout_data_sync.web_state import SessionData, SessionStore

logger = logging.getLogger(__name__)

templates = Environment(
    loader=FileSystemLoader(TEMPLATES_DIR),
    autoescape=select_autoescape(["html", "xml"]),
)
store = SessionStore()
router = APIRouter()

_exercise_map_cache: dict[str, str] | None = None


@dataclass(frozen=True)
class ImportRequestForm:
    csv_file: UploadFile | None
    api_key: str
    visibility: str
    convert_rir_to_rpe: str
    weight_unit: str

    @classmethod
    def from_form(
        cls,
        csv_file: Annotated[UploadFile | None, File()] = None,
        api_key: Annotated[str, Form()] = "",
        visibility: Annotated[str, Form()] = "followers",
        convert_rir_to_rpe: Annotated[str, Form()] = "false",
        weight_unit: Annotated[str, Form()] = "kg",
    ) -> ImportRequestForm:
        return cls(
            csv_file=csv_file,
            api_key=api_key,
            visibility=visibility,
            convert_rir_to_rpe=convert_rir_to_rpe,
            weight_unit=weight_unit,
        )


def options_from_form(
    is_private: str = "false",
    convert_rir_to_rpe: str = "false",
    weight_unit: str = "kg",
) -> ImportOptions:
    return ImportOptions(
        default_start_time=DEFAULT_START_TIME,
        is_private=is_private.lower() in ("true", "1", "yes"),
        convert_rir_to_rpe=convert_rir_to_rpe.lower() in ("true", "1", "yes"),
        weight_unit=weight_unit if weight_unit in ("kg", "lbs") else "kg",
    )


def load_default_exercise_map() -> dict[str, str]:
    global _exercise_map_cache
    if _exercise_map_cache is None:
        try:
            _exercise_map_cache = load_exercise_map(DEFAULT_EXERCISE_MAP_PATH)
        except (OSError, ValueError):
            _exercise_map_cache = {}
    return _exercise_map_cache


def decode_upload(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("utf-8", errors="replace")


def parse_uploaded_rows(
    content: bytes,
    default_weight_unit: str = "kg",
) -> tuple[list[dict[str, str]], str]:
    return parse_macrofactor_text(decode_upload(content), default_weight_unit)


def index_error_redirect(error: str, detail: str = "") -> RedirectResponse:
    query = {"error": error}
    if detail:
        query["detail"] = detail
    return RedirectResponse(f"/?{urlencode(query)}", status_code=303)


def expired_session_redirect(route: str) -> RedirectResponse:
    logger.warning("Import session unavailable: route=%s", route)
    return index_error_redirect("session_expired")


def set_session_cookie(response: RedirectResponse, request: Request, session_id: str) -> None:
    response.set_cookie(
        "session_id",
        session_id,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )


def build_session(
    rows: list[dict[str, str]],
    options: ImportOptions,
    exercise_map: dict[str, str],
    template_ids: dict[str, str],
    api_key: str,
) -> SessionData:
    payloads, missing_titles = build_workout_payloads(rows, options, exercise_map, template_ids)
    session = SessionData(
        rows=rows,
        options=options,
        exercise_map=exercise_map,
        template_ids=template_ids,
        payloads=payloads,
        api_key=api_key,
        base_url=hevy_base_url(),
    )
    if missing_titles:
        session.missing_titles = sorted(missing_titles)
        session.resolve_candidates = {
            title: closest_hevy_titles(title, template_ids, n=4) for title in session.missing_titles
        }
    return session


def preview_page(
    request: Request,
    payloads: list[dict[str, Any]],
    template_ids: dict[str, str],
    skipped: list[dict[str, str]],
) -> HTMLResponse:
    summaries = build_preview_summaries(payloads, template_ids)
    per_page = DEFAULT_PAGE_SIZE
    page_param = request.query_params.get("page", "1")
    try:
        page = max(1, int(page_param))
    except ValueError:
        page = 1
    total_pages = max(1, (len(summaries) + per_page - 1) // per_page)
    page = min(page, total_pages)
    start = (page - 1) * per_page
    page_summaries: list[PreviewSummary] = summaries[start : start + per_page]

    start_index = (page - 1) * per_page + 1
    end_index = min(start_index + per_page - 1, len(summaries))
    page_range = ""
    if total_pages > 1 and start_index <= end_index:
        page_range = f"{start_index}–{end_index}"
    html = templates.get_template("preview.html").render(
        request=request,
        count=len(payloads),
        summaries=page_summaries,
        skipped=skipped,
        page=page,
        total_pages=total_pages,
        page_range=page_range,
    )
    return HTMLResponse(html)


@router.get("/", response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
    html = templates.get_template("index.html").render(request=request)
    return HTMLResponse(html)


@router.post("/import")
async def import_post(
    request: Request,
    form: Annotated[ImportRequestForm, Depends(ImportRequestForm.from_form)],
) -> RedirectResponse:
    if store.is_rate_limited(request):
        logger.warning("Import request rate limited")
        return index_error_redirect("rate_limited")

    resolved_api_key = form.api_key.strip()
    if not resolved_api_key:
        logger.warning("Import request missing Hevy API key")
        return index_error_redirect("missing_api_key")

    if not (form.csv_file and (form.csv_file.filename or "").strip()):
        logger.warning("Import request missing CSV upload")
        return index_error_redirect("invalid_csv", "Choose a MacroFactor workout export.")
    content = await form.csv_file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        logger.warning("CSV upload rejected: reason=too_large bytes_read=%d", len(content))
        return index_error_redirect("upload_too_large")

    try:
        rows, weight_unit = parse_uploaded_rows(content, form.weight_unit)
    except ValueError as exc:
        logger.warning("CSV upload rejected: %s", exc)
        return index_error_redirect("invalid_csv", str(exc))
    logger.info(
        "CSV upload parsed: rows=%d weight_unit=%s weight_column=%s",
        len(rows),
        weight_unit,
        "present" if "Weight (kg)" in rows[0] else "absent",
    )

    options = options_from_form(
        is_private="true" if form.visibility == "private" else "false",
        convert_rir_to_rpe=form.convert_rir_to_rpe,
        weight_unit=weight_unit,
    )

    try:
        template_ids = await asyncio.to_thread(
            fetch_hevy_exercise_templates,
            resolved_api_key,
            hevy_base_url(),
        )
    except RuntimeError:
        logger.warning("Hevy exercise template request failed")
        return index_error_redirect("hevy_api")

    try:
        session = build_session(
            rows,
            options,
            load_default_exercise_map(),
            template_ids,
            resolved_api_key,
        )
    except ValueError as exc:
        logger.warning("CSV workout conversion failed: %s", exc)
        return index_error_redirect("invalid_csv", str(exc))
    store.evict_stale()
    session_id = store.create_session_id()
    store.save(session_id, session)

    response = RedirectResponse(url="/resolve", status_code=303)
    set_session_cookie(response, request, session_id)
    return response


@router.get("/resolve", response_class=HTMLResponse)
async def resolve_get(request: Request) -> Response:
    session = store.get_for_request(request)
    if not session:
        return expired_session_redirect("resolve_get")
    html = templates.get_template("resolve.html").render(
        missing_titles=session.missing_titles,
        resolve_candidates=session.resolve_candidates,
        hevy_titles=sorted(session.template_ids.keys()),
        pre_mapped=session.pre_mapped,
    )
    return HTMLResponse(html)


@router.post("/resolve")
async def resolve_post(request: Request) -> RedirectResponse:
    session_id = request.cookies.get("session_id")
    session = store.get(session_id)
    if not session:
        return expired_session_redirect("resolve_post")

    form = await request.form()
    resolution_map = dict(session.resolution_map)
    for i, (_source, current_target) in enumerate(session.pre_mapped):
        override = str(form.get(f"pre_{i}", "")).strip()
        if override and override != current_target:
            resolution_map[current_target] = override
    for index, unmapped in enumerate(session.missing_titles):
        choice = form.get(f"res_{index}")
        if choice and choice != "__skip__":
            resolution_map[unmapped] = str(choice)

    payloads, missing_titles = build_workout_payloads(
        session.rows,
        session.options,
        session.exercise_map,
        session.template_ids,
        resolution_map=resolution_map,
    )
    session.payloads = payloads
    session.resolution_map = resolution_map
    session.missing_titles = []
    session.resolve_candidates = {}
    session.skipped_exercises = [{"name": title} for title in sorted(missing_titles)]
    if session_id:
        store.save(session_id, session)
    return RedirectResponse("/preview", status_code=303)


@router.get("/preview", response_class=HTMLResponse)
async def preview_get(request: Request) -> Response:
    session = store.get_for_request(request)
    if not session:
        return expired_session_redirect("preview_get")
    return preview_page(request, session.payloads, session.template_ids, session.skipped_exercises)


@router.post("/apply")
async def apply_post(request: Request) -> RedirectResponse:
    session_id = request.cookies.get("session_id")
    session = store.get(session_id)
    if not session:
        return expired_session_redirect("apply_post")
    if not session.payloads:
        return RedirectResponse("/preview?error=no_payloads", status_code=303)
    if session.applying:
        return RedirectResponse("/preview?error=apply_in_progress", status_code=303)
    session.applying = True
    if session_id:
        store.save(session_id, session)
    try:
        created = await asyncio.to_thread(
            post_workouts,
            session.api_key,
            session.base_url,
            session.payloads,
        )
    except WorkoutImportError as exc:
        session.created_count += exc.created
        session.payloads = session.payloads[exc.created :]
        session.applying = False
        if session_id:
            store.save(session_id, session)
        logger.warning(
            "Hevy workout import failed: created=%d remaining=%d",
            exc.created,
            len(session.payloads),
        )
        query = urlencode(
            {
                "error": "apply",
                "created": session.created_count,
                "remaining": len(session.payloads),
            }
        )
        return RedirectResponse(f"/preview?{query}", status_code=303)
    total_created = session.created_count + created
    store.pop(session_id)
    return RedirectResponse(f"/result?created={total_created}", status_code=303)


@router.get("/result", response_class=HTMLResponse)
async def result_get(request: Request) -> HTMLResponse:
    created = int(request.query_params.get("created", "0"))
    html = templates.get_template("result.html").render(created=created)
    return HTMLResponse(html)
