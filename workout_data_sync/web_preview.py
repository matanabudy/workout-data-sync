from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class PreviewSummary:
    dates: list[str]
    title: str
    exercise_names: list[str]
    sets: int


def build_preview_summaries(
    payloads: list[dict[str, Any]],
    template_ids: dict[str, str],
) -> list[PreviewSummary]:
    """Build workout summaries for preview. CSV exports do not include workout times."""
    id_to_title = {v: k for k, v in template_ids.items()}
    summaries: dict[tuple[str, tuple[str, ...]], PreviewSummary] = {}

    for payload in payloads:
        workout = payload.get("workout") or {}
        exercises = workout.get("exercises") or []
        set_count = sum(len(exercise.get("sets") or []) for exercise in exercises)
        names = [
            id_to_title.get(exercise.get("exercise_template_id") or "", "—")
            for exercise in exercises
        ]
        title = workout.get("title") or ""
        summary_key = (title, tuple(sorted(names)))
        date = (workout.get("start_time") or "")[:10]

        if summary_key not in summaries:
            summaries[summary_key] = PreviewSummary(
                dates=[date],
                title=title,
                exercise_names=names,
                sets=set_count,
            )
            continue

        summary = summaries[summary_key]
        if date not in summary.dates:
            summary.dates.append(date)
        summary.sets += set_count

    for summary in summaries.values():
        summary.dates.sort()

    return list(summaries.values())
