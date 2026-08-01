from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from dotenv import load_dotenv

from workout_data_sync.csv_utils import (
    load_macrofactor_export,
    parse_float,
    parse_int,
)
from workout_data_sync.exercise_maps import load_exercise_map
from workout_data_sync.hevy_matching import closest_hevy_titles
from workout_data_sync.web_settings import DEFAULT_HEVY_BASE_URL

logger = logging.getLogger(__name__)


class WorkoutImportError(RuntimeError):
    def __init__(self, message: str, created: int) -> None:
        super().__init__(message)
        self.created = created


SET_TYPE_MAP = {
    "Warm-Up Set": "warmup",
    "Failure Set": "failure",
    "Mini-set": "dropset",
    "Myo Set": "normal",
    "Standard Set": "normal",
}

# Valid Hevy RPE values
_VALID_RPE = (6.0, 7.0, 7.5, 8.0, 8.5, 9.0, 9.5, 10.0)

LBS_TO_KG = 0.45359237
METERS_PER_KILOMETER = 1000.0


@dataclass(frozen=True)
class ImportOptions:
    default_start_time: str
    is_private: bool
    convert_rir_to_rpe: bool
    weight_unit: str  # "kg" or "lbs"


def _snap_rpe(value: float) -> float:
    return min(_VALID_RPE, key=lambda v: abs(v - value))


def _validate_start_time(value: str) -> None:
    try:
        datetime.strptime(value, "%H:%M:%S")
    except ValueError as exc:
        raise ValueError(f"Invalid --default-start-time '{value}'. Expected HH:MM:SS.") from exc


def _set_type_to_hevy(set_type: str) -> str:
    return SET_TYPE_MAP.get(set_type.strip(), "normal")


def _workout_start(date_str: str, base_time: str, workout_idx: int) -> datetime:
    naive = datetime.strptime(f"{date_str} {base_time}", "%Y-%m-%d %H:%M:%S")
    return naive.replace(tzinfo=UTC) + timedelta(seconds=workout_idx)


def _to_iso_z(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _build_set_payload(row: dict[str, str], options: ImportOptions) -> dict[str, Any]:
    weight_kg = parse_float(row.get("Weight (kg)", ""), default=0.0)
    if options.weight_unit == "lbs":
        weight_kg = weight_kg * LBS_TO_KG

    duration_seconds = parse_int(row.get("Duration", ""), default=0)
    distance_short = parse_float(row.get("Distance short (m)", ""), default=0.0)
    distance_long = parse_float(row.get("Distance long (km)", ""), default=0.0)
    distance_meters = int(
        round(distance_short if distance_short > 0 else distance_long * METERS_PER_KILOMETER)
    )

    payload: dict[str, Any] = {
        "type": _set_type_to_hevy(row.get("Set Type", "")),
        "weight_kg": weight_kg,
        "reps": parse_int(row.get("Reps", ""), default=0),
        "duration_seconds": duration_seconds if duration_seconds else None,
        "distance_meters": distance_meters if distance_meters else None,
    }

    if options.convert_rir_to_rpe:
        rir_str = (row.get("RIR") or "").strip()
        if rir_str:
            rir = parse_float(rir_str, default=-1.0)
            if rir >= 0:
                payload["rpe"] = _snap_rpe(10.0 - rir)

    return payload


def fetch_hevy_exercise_templates(api_key: str, base_url: str) -> dict[str, str]:
    page = 1
    page_count = 1
    by_title: dict[str, str] = {}

    while page <= page_count:
        qs = urlencode({"page": page, "pageSize": 100})
        req = Request(
            f"{base_url.rstrip('/')}/v1/exercise_templates?{qs}",
            headers={"api-key": api_key},
        )
        try:
            with urlopen(req, timeout=30) as res:
                payload = json.loads(res.read().decode("utf-8"))
        except URLError as exc:
            raise RuntimeError(f"Failed to fetch exercise templates: {exc}") from exc

        page_count = int(payload.get("page_count", 1) or 1)
        for item in payload.get("exercise_templates", []):
            title = str(item.get("title", "")).strip()
            template_id = str(item.get("id", "")).strip()
            if title and template_id and title not in by_title:
                by_title[title] = template_id
        page += 1

    return by_title


def interactive_resolve_missing(
    missing_titles: set[str],
    template_ids_by_title: dict[str, str],
) -> dict[str, str]:
    """Prompt for missing titles and return chosen Hevy titles for each one."""
    template_titles = list(template_ids_by_title.keys())
    resolution: dict[str, str] = {}
    for title in sorted(missing_titles):
        candidates = closest_hevy_titles(title, template_titles, n=4)
        if not candidates:
            print(f"\nNo similar Hevy exercise for: {title}")
            print("  (skipped)")
            continue
        print(f"\nNo mapping for: {title}")
        print("Closest Hevy exercises:")
        for i, hevy_title in enumerate(candidates, 1):
            print(f"  {i}. {hevy_title}")
        print("  s. Skip")
        while True:
            choice = input("Choice [1-4 or s]: ").strip().lower()
            if choice == "s":
                break
            if choice in ("1", "2", "3", "4"):
                idx = int(choice)
                if 1 <= idx <= len(candidates):
                    resolution[title] = candidates[idx - 1]
                    break
            print("Enter 1, 2, 3, 4, or s.")
    return resolution


def build_workout_payloads(
    rows: list[dict[str, str]],
    options: ImportOptions,
    exercise_map: dict[str, str],
    template_ids_by_title: dict[str, str],
    resolution_map: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], set[str]]:
    _validate_start_time(options.default_start_time)
    grouped_rows: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    workout_key_order: list[tuple[str, str]] = []

    for row in rows:
        date = (row.get("Date") or "").strip()
        workout = (row.get("Workout") or "").strip()
        exercise = (row.get("Exercise") or "").strip()
        if not date or not workout or not exercise:
            continue
        key = (date, workout)
        if key not in grouped_rows:
            workout_key_order.append(key)
        grouped_rows[key].append(row)

    missing_titles: set[str] = set()
    payloads: list[dict[str, Any]] = []
    date_workout_counter: dict[str, int] = defaultdict(int)

    for date, workout_name in workout_key_order:
        workout_rows = grouped_rows[(date, workout_name)]
        workout_idx = date_workout_counter[date]
        date_workout_counter[date] += 1

        start_dt = _workout_start(date, options.default_start_time, workout_idx)
        duration_seconds = parse_int(workout_rows[0].get("Workout Duration", ""), default=0)
        end_dt = start_dt + timedelta(seconds=max(duration_seconds, 0))

        exercise_groups: dict[str, list[dict[str, str]]] = defaultdict(list)
        exercise_order: list[str] = []
        for row in workout_rows:
            source_exercise = (row.get("Exercise") or "").strip()
            target_title = exercise_map.get(source_exercise, source_exercise)
            if target_title not in exercise_groups:
                exercise_order.append(target_title)
            exercise_groups[target_title].append(row)

        resolution = resolution_map or {}
        exercises_payload: list[dict[str, Any]] = []
        for target_title in exercise_order:
            effective_title = resolution.get(target_title, target_title)
            template_id = template_ids_by_title.get(effective_title, "")
            if not template_id:
                missing_titles.add(target_title)
                continue

            exercise_rows = exercise_groups[target_title]
            sets = [_build_set_payload(row, options) for row in exercise_rows]
            exercises_payload.append(
                {
                    "exercise_template_id": template_id,
                    "sets": sets,
                }
            )

        payloads.append(
            {
                "workout": {
                    "title": workout_name,
                    "start_time": _to_iso_z(start_dt),
                    "end_time": _to_iso_z(end_dt),
                    "is_private": options.is_private,
                    "exercises": exercises_payload,
                }
            }
        )

    return payloads, missing_titles


def post_workouts(api_key: str, base_url: str, payloads: list[dict[str, Any]]) -> int:
    created = 0
    for payload in payloads:
        body = json.dumps(payload).encode("utf-8")
        req = Request(
            f"{base_url.rstrip('/')}/v1/workouts",
            method="POST",
            headers={
                "api-key": api_key,
                "Content-Type": "application/json",
            },
            data=body,
        )
        try:
            with urlopen(req, timeout=30):
                created += 1
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise WorkoutImportError(
                f"Failed to create workout (HTTP {exc.code}): {detail}", created
            ) from exc
        except URLError as exc:
            raise WorkoutImportError(f"Failed to create workout: {exc}", created) from exc
    return created


def _write_json_atomic(path: Path, payloads: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=path.parent,
        delete=False,
    ) as tmp:
        tmp_path = Path(tmp.name)
        try:
            json.dump(payloads, tmp, indent=2)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
    tmp_path.replace(path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Import MacroFactor workouts directly into Hevy API using exercise template IDs."
        )
    )
    parser.add_argument("--input", type=Path, required=True, help="Path to MacroFactor export CSV.")
    parser.add_argument(
        "--exercise-map",
        type=Path,
        default=Path("config/exercise_map.csv"),
        help="CSV with source_exercise,target_exercise columns.",
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("HEVY_API_KEY", ""),
        help="Hevy API key. Defaults to HEVY_API_KEY env var.",
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("HEVY_BASE_URL", DEFAULT_HEVY_BASE_URL),
        help="Hevy API base URL.",
    )
    parser.add_argument(
        "--default-start-time",
        default="12:00:00",
        help="Time used for workout start timestamp (HH:MM:SS).",
    )
    parser.add_argument(
        "--dry-run-output",
        type=Path,
        default=Path("examples/hevy_workouts_payload_dry_run.json"),
        help="Where to write generated API payloads in dry-run mode.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually create workouts via API. Without this flag, the command is dry-run only.",
    )
    parser.add_argument(
        "--convert-rir-to-rpe",
        action="store_true",
        help="Map RIR to RPE using rpe = 10 - rir, snapped to valid Hevy values.",
    )
    parser.add_argument(
        "--weight-unit",
        choices=["kg", "lbs"],
        default="kg",
        help="Fallback unit when the MacroFactor Weight column has no unit (default: kg).",
    )
    parser.add_argument(
        "--visibility",
        choices=["followers", "private"],
        default="followers",
        help="Workout visibility (default: followers).",
    )
    parser.add_argument(
        "--no-interactive",
        action="store_true",
        help="Do not prompt to resolve unmapped exercises; fail immediately.",
    )
    return parser


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = build_parser()
    args = parser.parse_args()

    if not args.api_key:
        raise SystemExit("Error: Missing API key. Provide --api-key or set HEVY_API_KEY.")

    rows, weight_unit = load_macrofactor_export(args.input, args.weight_unit)
    options = ImportOptions(
        default_start_time=args.default_start_time,
        is_private=args.visibility == "private",
        convert_rir_to_rpe=args.convert_rir_to_rpe,
        weight_unit=weight_unit,
    )

    exercise_map = load_exercise_map(args.exercise_map) if args.exercise_map else {}
    template_ids = fetch_hevy_exercise_templates(args.api_key, args.base_url)

    payloads, missing_titles = build_workout_payloads(rows, options, exercise_map, template_ids)

    if missing_titles:
        if not args.no_interactive and sys.stdin.isatty():
            resolution_map = interactive_resolve_missing(missing_titles, template_ids)
            if resolution_map:
                payloads, missing_titles = build_workout_payloads(
                    rows,
                    options,
                    exercise_map,
                    template_ids,
                    resolution_map=resolution_map,
                )
        if missing_titles:
            missing_display = "\n".join(f"- {name}" for name in sorted(missing_titles))
            raise SystemExit(
                "Error: Some mapped exercise titles were not found in Hevy templates:\n"
                f"{missing_display}"
            )

    if not args.apply:
        _write_json_atomic(args.dry_run_output, payloads)
        logger.info(
            "Dry run only. Wrote %s workout payloads to %s",
            len(payloads),
            args.dry_run_output,
        )
        return

    created = post_workouts(args.api_key, args.base_url, payloads)
    logger.info("Created %s workouts in Hevy.", created)


if __name__ == "__main__":
    main()
