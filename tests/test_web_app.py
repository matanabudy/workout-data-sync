import time
from io import BytesIO
from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import Request, UploadFile

from workout_data_sync import web_app
from workout_data_sync.mf_to_hevy_api import ImportOptions, WorkoutImportError
from workout_data_sync.web_routes import (
    ImportRequestForm,
    apply_post,
    import_post,
    index_error_redirect,
    parse_uploaded_rows,
    preview_page,
)
from workout_data_sync.web_settings import MAX_UPLOAD_BYTES
from workout_data_sync.web_state import SessionData, SessionStore


def _state_with_missing_titles() -> SessionData:
    return SessionData(
        rows=[
            {
                "Date": "2026-01-01",
                "Workout Duration": "1800",
                "Workout": "Leg Day",
                "Exercise": "Unknown Exercise",
                "Set Type": "Standard Set",
                "Weight (kg)": "100",
                "Reps": "5",
                "RIR": "2",
                "Duration": "",
            }
        ],
        options=ImportOptions(
            default_start_time="12:00:00",
            is_private=False,
            convert_rir_to_rpe=False,
            weight_unit="kg",
        ),
        exercise_map={},
        template_ids={"Squat": "T_SQUAT"},
        payloads=[],
        api_key="mock",
        base_url="https://api.hevyapp.com",
        missing_titles=["Unknown Exercise"],
        resolve_candidates={"Unknown Exercise": ["Squat"]},
    )


class _FakeRequest:
    def __init__(self, session_id: str, form_data: dict[str, str]) -> None:
        self.cookies = {"session_id": session_id}
        self._form_data = form_data
        self.url = SimpleNamespace(path="/resolve")

    async def form(self) -> dict[str, str]:
        return self._form_data


class _ImportRequest:
    headers: dict[str, str] = {}
    client = None
    url = SimpleNamespace(scheme="https")


@pytest.mark.anyio
async def test_resolve_post_updates_session_state_and_redirects():
    session_id = "session-1"
    state = _state_with_missing_titles()
    web_app._import_state.clear()
    web_app._import_state[session_id] = state

    response = await web_app.resolve_post(
        cast(Request, _FakeRequest(session_id, {"res_0": "Squat"}))
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/preview"
    assert web_app._import_state[session_id].resolution_map == {"Unknown Exercise": "Squat"}
    exercise = web_app._import_state[session_id].payloads[0]["workout"]["exercises"][0]
    assert exercise["exercise_template_id"] == "T_SQUAT"
    assert web_app._import_state[session_id].missing_titles == []


def test_parse_uploaded_rows_detects_imperial_header():
    rows, weight_unit = parse_uploaded_rows(
        b"Date,Workout,Exercise,Weight (lb)\n2026-07-20,Push,Squat,225\n"
    )

    assert weight_unit == "lbs"
    assert rows[0]["Weight (kg)"] == "225"


def test_invalid_csv_redirect_includes_safe_detail():
    response = index_error_redirect(
        "invalid_csv",
        "Input CSV is missing required columns: Exercise",
    )

    assert response.status_code == 303
    assert response.headers["location"] == (
        "/?error=invalid_csv&detail=Input+CSV+is+missing+required+columns%3A+Exercise"
    )


@pytest.mark.anyio
async def test_missing_session_redirects_with_explanation():
    web_app._import_state.clear()

    response = await web_app.resolve_get(cast(Request, _FakeRequest("missing-session", {})))

    assert response.status_code == 303
    assert response.headers["location"] == "/?error=session_expired"


@pytest.mark.anyio
async def test_import_reports_missing_columns_without_calling_hevy(caplog):
    web_app._import_state.clear()
    upload = UploadFile(
        file=BytesIO(b"Date,Workout\n2026-07-20,Push\n"),
        filename="workouts.csv",
    )
    form = ImportRequestForm(upload, "fake-key", "followers", "false", "kg")

    response = await import_post(cast(Request, _ImportRequest()), form)

    assert response.status_code == 303
    assert response.headers["location"].endswith(
        "detail=Input+CSV+is+missing+required+columns%3A+Exercise"
    )
    assert "CSV upload rejected: Input CSV is missing required columns: Exercise" in caplog.text


@pytest.mark.anyio
async def test_import_reports_deployment_safe_upload_limit():
    web_app._import_state.clear()
    upload = UploadFile(
        file=BytesIO(b"x" * (MAX_UPLOAD_BYTES + 1)),
        filename="workouts.csv",
    )
    form = ImportRequestForm(upload, "fake-key", "followers", "false", "kg")

    response = await import_post(cast(Request, _ImportRequest()), form)

    assert response.status_code == 303
    assert response.headers["location"] == "/?error=upload_too_large"


@pytest.mark.anyio
async def test_index_renders_session_expired_message():
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "query_string": b"error=session_expired",
            "headers": [],
        }
    )

    response = await web_app.index(request)

    assert b"Your import session expired" in response.body


@pytest.mark.anyio
async def test_index_never_renders_server_api_key(monkeypatch):
    monkeypatch.setenv("HEVY_API_KEY", "server-secret")
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "query_string": b"",
            "headers": [],
        }
    )

    response = await web_app.index(request)

    assert b"server-secret" not in response.body
    assert b'name="api_key" value=' not in response.body


@pytest.mark.anyio
async def test_partial_import_retries_only_remaining_workouts(monkeypatch):
    session_id = "partial-import"
    session = _state_with_missing_titles()
    session.payloads = [{"workout": {"title": title}} for title in ("one", "two", "three")]
    web_app._import_state.clear()
    web_app._import_state[session_id] = session

    def fail_after_one(_api_key, _base_url, _payloads):
        raise WorkoutImportError("Hevy unavailable", created=1)

    monkeypatch.setattr("workout_data_sync.web_routes.post_workouts", fail_after_one)

    response = await apply_post(cast(Request, _FakeRequest(session_id, {})))

    assert response.status_code == 303
    assert response.headers["location"] == "/preview?error=apply&created=1&remaining=2"
    remaining = web_app._import_state[session_id]
    assert [payload["workout"]["title"] for payload in remaining.payloads] == ["two", "three"]
    assert remaining.created_count == 1
    assert remaining.applying is False


@pytest.mark.anyio
async def test_retry_reports_total_created_and_clears_session(monkeypatch):
    session_id = "retry-import"
    session = _state_with_missing_titles()
    session.payloads = [{"workout": {"title": "two"}}, {"workout": {"title": "three"}}]
    session.created_count = 1
    web_app._import_state.clear()
    web_app._import_state[session_id] = session
    monkeypatch.setattr("workout_data_sync.web_routes.post_workouts", lambda *_args: 2)

    response = await apply_post(cast(Request, _FakeRequest(session_id, {})))

    assert response.headers["location"] == "/result?created=3"
    assert session_id not in web_app._import_state


@pytest.mark.anyio
async def test_duplicate_apply_is_rejected_while_import_is_running():
    session_id = "active-import"
    session = _state_with_missing_titles()
    session.payloads = [{"workout": {"title": "one"}}]
    session.applying = True
    web_app._import_state.clear()
    web_app._import_state[session_id] = session

    response = await apply_post(cast(Request, _FakeRequest(session_id, {})))

    assert response.headers["location"] == "/preview?error=apply_in_progress"


def test_session_store_removes_expired_secrets():
    session = _state_with_missing_titles()
    session.timestamp = time.time() - 2
    session_store = SessionStore(session_ttl=1)
    session_store.sessions["expired"] = session

    assert session_store.get("expired") is None
    assert "expired" not in session_store.sessions


def test_preview_explains_safe_partial_retry():
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/preview",
            "query_string": b"error=apply&created=1&remaining=2",
            "headers": [],
        }
    )
    payload = {
        "workout": {
            "title": "Remaining",
            "start_time": "2026-01-01T12:00:00Z",
            "exercises": [],
        }
    }

    response = preview_page(request, [payload, payload], {}, [])

    assert b"1 workout imported before Hevy returned an error" in response.body
    assert b"Only the 2 remaining workouts will be retried" in response.body
