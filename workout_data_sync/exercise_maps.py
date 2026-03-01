from __future__ import annotations

import csv
from pathlib import Path


def load_exercise_map(path: Path) -> dict[str, str]:
    if not path.exists():
        raise ValueError(f"Exercise map file not found: {path}")

    with path.open("r", encoding="utf-8-sig", newline="") as src:
        rows = list(csv.reader(src))

    if not rows:
        return {}

    start_idx = 0
    header = [cell.strip().lower() for cell in rows[0]]
    if len(header) >= 2 and header[0] == "source_exercise" and header[1] == "target_exercise":
        start_idx = 1

    mapping: dict[str, str] = {}
    for row in rows[start_idx:]:
        if len(row) < 2:
            continue
        source = row[0].strip()
        target = row[1].strip()
        if source and target:
            mapping[source] = target
    return mapping


def load_hevy_exercise_titles(path: Path) -> set[str]:
    if not path.exists():
        raise ValueError(f"Hevy export file not found: {path}")

    with path.open("r", encoding="utf-8-sig", newline="") as src:
        reader = csv.DictReader(src)
        if "exercise_title" not in (reader.fieldnames or []):
            raise ValueError("Hevy export is missing required column: exercise_title")
        return {
            str(row.get("exercise_title", "")).strip()
            for row in reader
            if row.get("exercise_title")
        }
