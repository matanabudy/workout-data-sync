"""Tests for _preview_summaries in web_app.py.

Verifies that the grouping-by-exercise-set logic works correctly,
including exposing known bugs.
"""

from typing import Any

from workout_data_sync.web_app import _preview_summaries


def _make_payload(
    title: str,
    start_time: str,
    exercise_ids: list[tuple[str, int]],  # (template_id, num_sets)
) -> dict[str, Any]:
    """Build a minimal workout payload."""
    exercises = [
        {
            "exercise_template_id": tid,
            "sets": [{"type": "normal", "weight_kg": 100.0, "reps": 5}] * n_sets,
        }
        for tid, n_sets in exercise_ids
    ]
    return {
        "workout": {
            "title": title,
            "start_time": start_time,
            "end_time": start_time,
            "is_private": False,
            "exercises": exercises,
        }
    }


TEMPLATE_IDS = {
    "Squat": "T_SQUAT",
    "Bench Press": "T_BENCH",
    "Deadlift": "T_DEAD",
    "Overhead Press": "T_OHP",
}


# ---------------------------------------------------------------------------
# Baseline – must-pass cases
# ---------------------------------------------------------------------------


def test_identical_workouts_are_grouped():
    """Two workouts with exactly the same exercises on different days → 1 summary."""
    payloads = [
        _make_payload("Push A", "2026-01-01T12:00:00Z", [("T_BENCH", 3), ("T_OHP", 3)]),
        _make_payload("Push A", "2026-01-08T12:00:00Z", [("T_BENCH", 3), ("T_OHP", 3)]),
    ]
    summaries = _preview_summaries(payloads, TEMPLATE_IDS)
    assert len(summaries) == 1, "Identical workouts should collapse into one summary"
    assert "2026-01-01" in summaries[0]["dates"]
    assert "2026-01-08" in summaries[0]["dates"]
    assert summaries[0]["sets"] == 12  # 6 sets × 2 workouts


def test_different_exercises_not_grouped():
    """Workouts with different exercises → 2 separate summaries."""
    payloads = [
        _make_payload("Push A", "2026-01-01T12:00:00Z", [("T_BENCH", 3)]),
        _make_payload("Pull A", "2026-01-02T12:00:00Z", [("T_DEAD", 3)]),
    ]
    summaries = _preview_summaries(payloads, TEMPLATE_IDS)
    assert len(summaries) == 2


def test_single_workout_produces_one_summary():
    payloads = [_make_payload("Leg Day", "2026-01-05T12:00:00Z", [("T_SQUAT", 4)])]
    summaries = _preview_summaries(payloads, TEMPLATE_IDS)
    assert len(summaries) == 1
    assert summaries[0]["dates"] == ["2026-01-05"]
    assert summaries[0]["sets"] == 4


def test_empty_payloads_returns_empty():
    assert _preview_summaries([], TEMPLATE_IDS) == []


def test_sets_accumulate_correctly_across_grouped_workouts():
    payloads = [
        _make_payload("Back Day", "2026-01-01T12:00:00Z", [("T_DEAD", 5), ("T_BENCH", 2)]),
        _make_payload("Back Day", "2026-01-07T12:00:00Z", [("T_DEAD", 5), ("T_BENCH", 2)]),
        _make_payload("Back Day", "2026-01-14T12:00:00Z", [("T_DEAD", 5), ("T_BENCH", 2)]),
    ]
    summaries = _preview_summaries(payloads, TEMPLATE_IDS)
    assert len(summaries) == 1
    assert summaries[0]["sets"] == 21  # 7 per workout × 3
    assert len(summaries[0]["dates"]) == 3


def test_workout_title_preserved_in_summary():
    payloads = [_make_payload("Leg Day Alpha", "2026-01-01T12:00:00Z", [("T_SQUAT", 3)])]
    summaries = _preview_summaries(payloads, TEMPLATE_IDS)
    assert summaries[0]["title"] == "Leg Day Alpha"


def test_dates_are_sorted():
    payloads = [
        _make_payload("Push", "2026-01-15T12:00:00Z", [("T_BENCH", 3)]),
        _make_payload("Push", "2026-01-01T12:00:00Z", [("T_BENCH", 3)]),
        _make_payload("Push", "2026-01-08T12:00:00Z", [("T_BENCH", 3)]),
    ]
    summaries = _preview_summaries(payloads, TEMPLATE_IDS)
    assert len(summaries) == 1
    assert summaries[0]["dates"] == ["2026-01-01", "2026-01-08", "2026-01-15"]


def test_same_date_same_exercise_list_counted_once():
    """Two payloads for the same date should not duplicate that date in the list."""
    payloads = [
        _make_payload("Push", "2026-01-01T12:00:00Z", [("T_BENCH", 3)]),
        _make_payload("Push", "2026-01-01T12:00:01Z", [("T_BENCH", 3)]),  # same day
    ]
    summaries = _preview_summaries(payloads, TEMPLATE_IDS)
    assert len(summaries) == 1
    assert summaries[0]["dates"].count("2026-01-01") == 1


def test_unknown_template_id_uses_fallback():
    """Unknown template IDs fall back to '—' and still group correctly."""
    payloads = [
        _make_payload("Mystery Day", "2026-01-01T12:00:00Z", [("T_UNKNOWN", 3)]),
        _make_payload("Mystery Day", "2026-01-08T12:00:00Z", [("T_UNKNOWN", 3)]),
    ]
    summaries = _preview_summaries(payloads, TEMPLATE_IDS)
    assert len(summaries) == 1
    assert summaries[0]["exercise_names"] == ["—"]


# ---------------------------------------------------------------------------
# Bug-exposing tests
# ---------------------------------------------------------------------------


def test_same_exercises_different_order_are_grouped():
    """
    Fixed bug: same exercises in different order should still be grouped.
    [Bench, OHP] and [OHP, Bench] are the same workout type.
    """
    payloads = [
        _make_payload("Push", "2026-01-01T12:00:00Z", [("T_BENCH", 3), ("T_OHP", 3)]),
        _make_payload("Push", "2026-01-08T12:00:00Z", [("T_OHP", 3), ("T_BENCH", 3)]),
    ]
    summaries = _preview_summaries(payloads, TEMPLATE_IDS)
    assert len(summaries) == 1, "Same exercises in different order should be grouped"


def test_duplicate_exercise_in_same_workout_not_confused_with_single():
    """
    BUG: frozenset collapses duplicate exercises.
    A workout with [Squat, Squat] (two squat blocks) and one with [Squat]
    produce the same frozenset key and are incorrectly grouped together.
    """
    payloads = [
        # Week 1: two squat blocks
        _make_payload("Leg Day", "2026-01-01T12:00:00Z", [("T_SQUAT", 3), ("T_SQUAT", 2)]),
        # Week 2: one squat block
        _make_payload("Leg Day", "2026-01-08T12:00:00Z", [("T_SQUAT", 3)]),
    ]
    summaries = _preview_summaries(payloads, TEMPLATE_IDS)
    assert len(summaries) == 2, (
        "Workouts with different exercise counts should NOT be grouped "
        "(BUG: frozenset collapses duplicates)"
    )


def test_different_titled_workouts_same_exercises_not_grouped():
    """
    BUG: 'Push A' and 'Push B' with identical exercise lists are merged
    because the grouping key ignores the workout title.
    """
    payloads = [
        _make_payload("Push A", "2026-01-01T12:00:00Z", [("T_BENCH", 3), ("T_OHP", 3)]),
        _make_payload("Push B", "2026-01-08T12:00:00Z", [("T_BENCH", 3), ("T_OHP", 3)]),
    ]
    summaries = _preview_summaries(payloads, TEMPLATE_IDS)
    assert len(summaries) == 2, (
        "Workouts with different titles should not be merged "
        "(BUG: title is ignored in the grouping key)"
    )
