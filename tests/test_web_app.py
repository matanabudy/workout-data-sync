from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import Request

from workout_data_sync import web_app
from workout_data_sync.mf_to_hevy_api import ImportOptions
from workout_data_sync.web_state import SessionData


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
