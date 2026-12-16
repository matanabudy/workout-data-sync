# workout-data-sync

| | |
|---|---|
| ![Upload](assets/1-upload.png) | ![Preview](assets/3-preview.png) |

Import your [MacroFactor](https://macrofactorapp.com) workout history into [Hevy](https://hevy.com).

**[Try it →](https://workoutdatasync.com)** — requires a [Hevy Pro](https://hevy.com/settings?developer) API key.

> Re-importing the same CSV creates duplicates. There's no dedup check — the app warns you before importing.

---

## Exporting from MacroFactor

Open the MacroFactor app, tap **More** in the bottom nav, then go to **Data Export → Granular Export**. Scroll down to **Workout Log**, choose your time span, and tap **Export Workout Log**.

## Getting your Hevy API key

Open the Hevy app, go to **Settings → Developer**, and tap **Generate an API key**. Note: this requires a Hevy Pro subscription.

---

## How it works

1. Export your workout history from MacroFactor (More → Data Export → Granular Export → Workout Log)
2. Upload the CSV and enter your Hevy API key
3. Map any exercises that don't have a direct Hevy equivalent
4. Preview and import — workouts appear in Hevy immediately

---

## Run locally

```bash
uv sync --dev
uv run uvicorn workout_data_sync.web_app:app --reload --port 8000
```

Open `http://localhost:8000` and enter the Hevy API key in the form. The web app deliberately ignores `HEVY_API_KEY`; that environment variable is supported only by the CLI.

The Vercel CLI is pinned as a project development dependency. Install it with
`npm ci`, then invoke it with `npm run vercel -- <command>`, for example
`npm run vercel -- dev`. A global Vercel installation is not required.

---

## Exercise mapping

MacroFactor and Hevy use different names for the same exercises. `config/exercise_map.csv` handles the common ones:

```csv
source_exercise,target_exercise
Dumbbell Bench Press,Bench Press (Dumbbell)
```

For anything not covered, the app surfaces the 4 closest Hevy equivalents and lets you pick. Choices apply to the current import only.

---

## CLI

<details>
<summary>Hevy API — direct import via CLI</summary>

```bash
export HEVY_API_KEY=your_key

# Dry run — writes payloads to JSON for inspection
uv run workout-data-sync-hevy --input your_export.csv

# Apply
uv run workout-data-sync-hevy --input your_export.csv --apply
```

| Flag | Default | Description |
|------|---------|-------------|
| `--input PATH` | required | MacroFactor CSV export |
| `--exercise-map PATH` | `config/exercise_map.csv` | Name rewrite map |
| `--apply` | dry-run | Post to Hevy API |
| `--visibility` | `followers` | `followers` or `private` |
| `--convert-rir-to-rpe` | off | Map RIR → RPE (`10 - rir`) |
| `--weight-unit` | `kg` | Fallback for a unitless weight column; `kg`/`lb` headers are detected automatically |
| `--default-start-time` | `12:00:00` | Fallback when no time in export |
| `--no-interactive` | off | Fail on unmapped exercises instead of prompting |

</details>

---

## Tests

```bash
uv run ruff format --check .
uv run ruff check .
uv run ty check
uv run pytest
```
