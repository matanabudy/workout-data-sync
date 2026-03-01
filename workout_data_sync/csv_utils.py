from __future__ import annotations

import csv
from collections.abc import Sequence
from pathlib import Path

REQUIRED_MACROFACTOR_COLUMNS = (
    "Date",
    "Workout Duration",
    "Workout",
    "Exercise",
    "Set Type",
    "Weight (kg)",
    "Reps",
    "RIR",
    "Duration",
)


def parse_float(value: str, default: float = 0.0) -> float:
    value = (value or "").strip()
    if not value:
        return default
    try:
        return float(value)
    except ValueError:
        return default


def parse_int(value: str, default: int = 0) -> int:
    return int(round(parse_float(value, default=float(default))))


def validate_required_columns(fieldnames: Sequence[str] | None) -> None:
    actual = set(fieldnames or [])
    missing = [column for column in REQUIRED_MACROFACTOR_COLUMNS if column not in actual]
    if missing:
        missing_str = ", ".join(missing)
        raise ValueError(f"Input CSV is missing required columns: {missing_str}")


def load_macrofactor_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as src:
        reader = csv.DictReader(src)
        validate_required_columns(reader.fieldnames)
        return list(reader)
