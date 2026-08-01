from __future__ import annotations

import csv
from collections.abc import Sequence
from io import StringIO
from pathlib import Path

REQUIRED_MACROFACTOR_COLUMNS = (
    "Date",
    "Workout",
    "Exercise",
)

MACROFACTOR_COLUMNS = (
    *REQUIRED_MACROFACTOR_COLUMNS,
    "Workout Duration",
    "Set Type",
    "Reps",
    "RIR",
    "Duration",
    "Distance short (m)",
    "Distance long (km)",
)

WEIGHT_COLUMNS = {
    "weight (kg)": "kg",
    "weight (kgs)": "kg",
    "weight (lb)": "lbs",
    "weight (lbs)": "lbs",
}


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


def normalize_header(value: str) -> str:
    return " ".join(value.strip().split()).casefold()


def column_lookup(fieldnames: Sequence[str] | None) -> dict[str, str]:
    return {normalize_header(field): field for field in fieldnames or [] if field}


def validate_required_columns(fieldnames: Sequence[str] | None) -> None:
    actual = column_lookup(fieldnames)
    missing = [
        column for column in REQUIRED_MACROFACTOR_COLUMNS if normalize_header(column) not in actual
    ]
    if missing:
        missing_str = ", ".join(missing)
        raise ValueError(f"Input CSV is missing required columns: {missing_str}")


def parse_macrofactor_reader(
    reader: csv.DictReader[str],
    default_weight_unit: str = "kg",
) -> tuple[list[dict[str, str]], str]:
    validate_required_columns(reader.fieldnames)
    lookup = column_lookup(reader.fieldnames)
    canonical_columns = {
        canonical: lookup[normalize_header(canonical)]
        for canonical in MACROFACTOR_COLUMNS
        if normalize_header(canonical) in lookup
    }

    weight_column = ""
    weight_unit = default_weight_unit if default_weight_unit in ("kg", "lbs") else "kg"
    for normalized, unit in WEIGHT_COLUMNS.items():
        if normalized in lookup:
            weight_column = lookup[normalized]
            weight_unit = unit
            break
    if not weight_column and "weight" in lookup:
        weight_column = lookup["weight"]

    rows: list[dict[str, str]] = []
    for source_row in reader:
        row = dict(source_row)
        for canonical, source in canonical_columns.items():
            row[canonical] = source_row.get(source, "")
        if weight_column:
            row["Weight (kg)"] = source_row.get(weight_column, "")
        rows.append(row)

    if not rows:
        raise ValueError("Input CSV does not contain any workout rows")
    if not any(
        (row.get("Date") or "").strip()
        and (row.get("Workout") or "").strip()
        and (row.get("Exercise") or "").strip()
        for row in rows
    ):
        raise ValueError("Input CSV does not contain any complete workout rows")
    return rows, weight_unit


def parse_macrofactor_text(
    content: str,
    default_weight_unit: str = "kg",
) -> tuple[list[dict[str, str]], str]:
    reader = csv.DictReader(StringIO(content, newline=""))
    return parse_macrofactor_reader(reader, default_weight_unit)


def load_macrofactor_export(
    path: Path,
    default_weight_unit: str = "kg",
) -> tuple[list[dict[str, str]], str]:
    with path.open("r", encoding="utf-8-sig", newline="") as src:
        reader = csv.DictReader(src)
        return parse_macrofactor_reader(reader, default_weight_unit)


def load_macrofactor_rows(path: Path) -> list[dict[str, str]]:
    rows, _ = load_macrofactor_export(path)
    return rows
