import tempfile
from contextlib import nullcontext
from pathlib import Path
from urllib.error import URLError

import pytest

from workout_data_sync.csv_utils import load_macrofactor_export, load_macrofactor_rows
from workout_data_sync.mf_to_hevy_api import (
    ImportOptions,
    WorkoutImportError,
    build_workout_payloads,
    closest_hevy_titles,
    post_workouts,
)

ROOT = Path(__file__).resolve().parent.parent
MACRO_SAMPLE = ROOT / "examples" / "macrofactor_export.csv"


def _minimal_row(
    date: str = "2026-01-01",
    workout: str = "W1",
    exercise: str = "Squat",
    set_type: str = "Standard Set",
    weight: str = "100",
    reps: str = "5",
    rir: str = "2",
    duration: str = "",
    workout_duration: str = "1800",
) -> dict[str, str]:
    return {
        "Date": date,
        "Workout Duration": workout_duration,
        "Workout": workout,
        "Exercise": exercise,
        "Set Type": set_type,
        "Weight (kg)": weight,
        "Reps": reps,
        "RIR": rir,
        "Duration": duration,
    }


@pytest.fixture
def default_options() -> ImportOptions:
    return ImportOptions(
        default_start_time="12:00:00",
        is_private=False,
        convert_rir_to_rpe=False,
        weight_unit="kg",
    )


# ---------------------------------------------------------------------------
# load_macrofactor_rows
# ---------------------------------------------------------------------------


def test_load_sample_returns_rows():
    rows = load_macrofactor_rows(MACRO_SAMPLE)
    assert len(rows) > 0
    assert "Date" in rows[0]
    assert "Exercise" in rows[0]
    assert rows[0]["Date"] == "2024-01-15"


def test_load_missing_required_columns_raises():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "bad.csv"
        path.write_text("Date,Workout\n2026-01-01,W1\n", encoding="utf-8")
        with pytest.raises(ValueError, match="missing required columns"):
            load_macrofactor_rows(path)


def test_load_imperial_export_detects_unit_and_normalizes_weight_column(tmp_path):
    path = tmp_path / "imperial.csv"
    path.write_text(
        "Date,Workout,Exercise,Set Type,Weight (lbs),Reps\n"
        "2026-07-20,Push,Squat,Standard Set,225,5\n",
        encoding="utf-8",
    )

    rows, weight_unit = load_macrofactor_export(path)

    assert weight_unit == "lbs"
    assert rows[0]["Weight (kg)"] == "225"

    options = ImportOptions(
        default_start_time="12:00:00",
        is_private=False,
        convert_rir_to_rpe=False,
        weight_unit=weight_unit,
    )
    payloads, _ = build_workout_payloads(rows, options, {}, {"Squat": "T1"})
    weight_kg = payloads[0]["workout"]["exercises"][0]["sets"][0]["weight_kg"]
    assert weight_kg == pytest.approx(102.05828325)


def test_load_export_accepts_missing_optional_columns(tmp_path):
    path = tmp_path / "minimal.csv"
    path.write_text(
        "Date,Workout,Exercise\n2026-07-20,Conditioning,Plank\n",
        encoding="utf-8",
    )

    rows, weight_unit = load_macrofactor_export(path)

    assert weight_unit == "kg"
    assert rows == [{"Date": "2026-07-20", "Workout": "Conditioning", "Exercise": "Plank"}]


def test_load_export_normalizes_header_case_and_whitespace(tmp_path):
    path = tmp_path / "headers.csv"
    path.write_text(
        " date , WORKOUT , exercise , weight (LB) \n2026-07-20,Push,Squat,225\n",
        encoding="utf-8",
    )

    rows, weight_unit = load_macrofactor_export(path)

    assert weight_unit == "lbs"
    assert rows[0]["Date"] == "2026-07-20"
    assert rows[0]["Workout"] == "Push"
    assert rows[0]["Exercise"] == "Squat"


def test_post_workouts_reports_confirmed_progress(monkeypatch):
    calls = 0

    def fake_urlopen(_request, timeout):
        nonlocal calls
        assert timeout == 30
        calls += 1
        if calls == 2:
            raise URLError("connection lost")
        return nullcontext()

    monkeypatch.setattr("workout_data_sync.mf_to_hevy_api.urlopen", fake_urlopen)

    with pytest.raises(WorkoutImportError, match="connection lost") as error:
        post_workouts("key", "https://api.hevyapp.com", [{}, {}, {}])

    assert error.value.created == 1
    assert calls == 2


# ---------------------------------------------------------------------------
# build_workout_payloads
# ---------------------------------------------------------------------------


def test_one_workout_one_exercise():
    rows = [
        _minimal_row(date="2026-01-01", workout="W1", exercise="Squat"),
        _minimal_row(date="2026-01-01", workout="W1", exercise="Squat", reps="6"),
    ]
    options = ImportOptions(
        default_start_time="09:00:00",
        is_private=True,
        convert_rir_to_rpe=False,
        weight_unit="kg",
    )
    template_ids = {"Squat": "TEMPLATE_SQUAT"}
    payloads, missing = build_workout_payloads(rows, options, {}, template_ids)

    assert missing == set()
    assert len(payloads) == 1
    w = payloads[0]["workout"]
    assert w["title"] == "W1"
    assert w["is_private"] is True
    assert w["start_time"] == "2026-01-01T09:00:00Z"
    assert w["end_time"] == "2026-01-01T09:30:00Z"  # 1800 s
    assert len(w["exercises"]) == 1
    ex = w["exercises"][0]
    assert ex["exercise_template_id"] == "TEMPLATE_SQUAT"
    assert len(ex["sets"]) == 2
    assert ex["sets"][0]["reps"] == 5
    assert ex["sets"][0]["weight_kg"] == 100.0
    assert ex["sets"][1]["reps"] == 6
    assert ex["sets"][0]["type"] == "normal"


@pytest.mark.parametrize(
    "set_type,expected",
    [
        ("Warm-Up Set", "warmup"),
        ("Failure Set", "failure"),
        ("Mini-set", "dropset"),
        ("Standard Set", "normal"),
    ],
)
def test_set_type_mapping(set_type, expected, default_options):
    rows = [_minimal_row(set_type=set_type)]
    template_ids = {"Squat": "T1"}
    payloads, _ = build_workout_payloads(rows, default_options, {}, template_ids)
    assert payloads[0]["workout"]["exercises"][0]["sets"][0]["type"] == expected


def test_convert_rir_to_rpe():
    rows = [_minimal_row(rir="2"), _minimal_row(rir="0")]
    options = ImportOptions(
        default_start_time="12:00:00",
        is_private=False,
        convert_rir_to_rpe=True,
        weight_unit="kg",
    )
    template_ids = {"Squat": "T1"}
    payloads, _ = build_workout_payloads(rows, options, {}, template_ids)
    sets = payloads[0]["workout"]["exercises"][0]["sets"]
    assert sets[0]["rpe"] == 8.0
    assert sets[1]["rpe"] == 10.0


def test_exercise_map_applied(default_options):
    rows = [_minimal_row(exercise="Weighted Sit-Up")]
    exercise_map = {"Weighted Sit-Up": "Crunch (Weighted)"}
    template_ids = {"Crunch (Weighted)": "T1"}
    payloads, missing = build_workout_payloads(rows, default_options, exercise_map, template_ids)
    assert missing == set()
    assert payloads[0]["workout"]["exercises"][0]["exercise_template_id"] == "T1"


def test_missing_template_reported(default_options):
    rows = [_minimal_row(exercise="Unknown Exercise")]
    template_ids = {"Squat": "T1"}
    payloads, missing = build_workout_payloads(rows, default_options, {}, template_ids)
    assert "Unknown Exercise" in missing
    assert len(payloads) == 1
    assert len(payloads[0]["workout"]["exercises"]) == 0


def test_resolution_map_resolves_missing(default_options):
    rows = [_minimal_row(exercise="Unknown Exercise")]
    template_ids = {"Squat": "T1", "Bench Press": "T2"}
    resolution_map = {"Unknown Exercise": "Squat"}
    payloads, missing = build_workout_payloads(
        rows, default_options, {}, template_ids, resolution_map=resolution_map
    )
    assert missing == set()
    assert len(payloads[0]["workout"]["exercises"]) == 1
    assert payloads[0]["workout"]["exercises"][0]["exercise_template_id"] == "T1"


def test_invalid_default_start_time_raises():
    options = ImportOptions(
        default_start_time="25:00:00",
        is_private=False,
        convert_rir_to_rpe=False,
        weight_unit="kg",
    )
    with pytest.raises(ValueError, match="default-start-time"):
        build_workout_payloads([], options, {}, {})


def test_skips_rows_missing_date_workout_exercise(default_options):
    rows = [
        _minimal_row(date="", workout="W1", exercise="Squat"),
        _minimal_row(date="2026-01-01", workout="W1", exercise="Squat"),
    ]
    template_ids = {"Squat": "T1"}
    payloads, _ = build_workout_payloads(rows, default_options, {}, template_ids)
    assert len(payloads) == 1
    assert len(payloads[0]["workout"]["exercises"][0]["sets"]) == 1


def test_multiple_workouts_same_day_different_start_times():
    rows = [
        _minimal_row(date="2026-01-01", workout="A", exercise="Squat"),
        _minimal_row(date="2026-01-01", workout="B", exercise="Squat"),
    ]
    options = ImportOptions(
        default_start_time="10:00:00",
        is_private=False,
        convert_rir_to_rpe=False,
        weight_unit="kg",
    )
    template_ids = {"Squat": "T1"}
    payloads, _ = build_workout_payloads(rows, options, {}, template_ids)
    assert len(payloads) == 2
    assert payloads[0]["workout"]["start_time"] == "2026-01-01T10:00:00Z"
    assert payloads[1]["workout"]["start_time"] == "2026-01-01T10:00:01Z"


# ---------------------------------------------------------------------------
# closest_hevy_titles
# ---------------------------------------------------------------------------


def test_returns_top_n_by_similarity():
    templates = {"Squat": "T1", "Bench Press": "T2", "Deadlift": "T3", "Leg Press": "T4"}
    out = closest_hevy_titles("Bench Press", templates, n=2)
    assert len(out) == 2
    assert out[0] == "Bench Press"


def test_word_overlap_ranks_similar_high():
    templates = {
        "Incline Bench Press (Dumbbell)": "T1",
        "Bench Press (Barbell)": "T2",
        "Leg Extension (Machine)": "T3",
    }
    out = closest_hevy_titles("Incline Dumbbell Press", templates, n=3)
    assert "Incline Bench Press (Dumbbell)" in out
    assert out[0] == "Incline Bench Press (Dumbbell)"


def test_empty_templates_returns_empty():
    assert closest_hevy_titles("Squat", {}, n=4) == []


def test_exact_match_first():
    templates = {"Romanian Deadlift (Barbell)": "T1", "Deadlift": "T2"}
    out = closest_hevy_titles("Romanian Deadlift (Barbell)", templates, n=2)
    assert out[0] == "Romanian Deadlift (Barbell)"


def test_crunch_matches_sit_up():
    templates = {"Crunch (Weighted)": "T1", "Sit Up": "T2", "Leg Press": "T3"}
    out_crunch = closest_hevy_titles("Crunch", templates, n=3)
    out_situp = closest_hevy_titles("Sit Up", templates, n=3)
    assert "Crunch (Weighted)" in out_crunch
    assert "Sit Up" in out_crunch
    assert "Crunch (Weighted)" in out_situp
    assert "Sit Up" in out_situp
