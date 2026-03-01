from __future__ import annotations

import difflib
import re
from collections.abc import Collection


def _normalize_for_match(value: str) -> str:
    value = (value or "").lower().strip()
    value = re.sub(r"\s+", " ", value)
    return re.sub(r"\s*\([^)]*\)\s*$", "", value).strip()


_EXERCISE_SYNONYM_EXTRA_WORDS: dict[str, set[str]] = {
    "sit up": {"crunch"},
    "sit-up": {"crunch"},
    "crunch": {"sit", "up"},
    "weighted sit up": {"crunch"},
    "weighted sit-up": {"crunch"},
    "leg raise": {"hanging", "lying", "ab"},
    "hanging leg raise": {"leg", "raise"},
    "lying leg raise": {"leg", "raise"},
    "ab wheel": {"rollout", "roll"},
    "rollout": {"ab", "wheel"},
    "russian twist": {"seated", "twist"},
    "plank": {"front"},
    "front plank": {"plank"},
    "back extension": {"hyperextension"},
    "hyperextension": {"back", "extension"},
    "butterfly": {"pec", "deck", "fly"},
    "pec deck fly": {"butterfly"},
    "pec deck": {"butterfly", "fly"},
    "chest fly": {"pec", "flye"},
    "cable fly": {"crossover"},
    "cable crossover": {"fly"},
    "chest press": {"bench", "machine"},
    "push up": {"press"},
    "push-up": {"press"},
    "press up": {"push"},
    "dip": {"dips", "chest", "tricep"},
    "dips": {"dip"},
    "overhead press": {"shoulder", "military", "ohp"},
    "military press": {"overhead", "shoulder"},
    "shoulder press": {"overhead", "military"},
    "ohp": {"overhead", "press", "shoulder"},
    "lateral raise": {"side"},
    "side raise": {"lateral"},
    "front raise": {"delt", "front"},
    "rear delt fly": {"reverse", "back"},
    "reverse fly": {"rear", "delt"},
    "face pull": {"pull"},
    "lat pulldown": {"pulldown", "lat"},
    "pulldown": {"lat"},
    "bent over row": {"bor", "bent", "over"},
    "bent-over row": {"bor", "bent", "over"},
    "bor": {"bent", "over", "row"},
    "inverted row": {"bodyweight", "horizontal"},
    "pullover": {"lat", "chest"},
    "good morning": {"good", "morning"},
    "bicep curl": {"biceps"},
    "biceps curl": {"bicep"},
    "preacher curl": {"scott"},
    "scott curl": {"preacher"},
    "hammer curl": {"neutral", "grip"},
    "concentration curl": {"concentration"},
    "tricep extension": {"triceps"},
    "triceps extension": {"tricep"},
    "skull crusher": {"lying", "tricep", "extension", "french", "press"},
    "lying tricep extension": {"skull", "crusher", "french", "press"},
    "french press": {"skull", "crusher", "lying", "tricep", "extension"},
    "tricep pushdown": {"push", "down", "cable"},
    "close grip bench": {"close", "grip", "narrow"},
    "close grip press": {"close", "grip", "narrow"},
    "narrow grip bench": {"close", "grip"},
    "leg curl": {"hamstring"},
    "hamstring curl": {"leg"},
    "romanian deadlift": {"rdl", "romanian"},
    "rdl": {"romanian", "deadlift"},
    "stiff leg deadlift": {"stiff", "leg"},
    "glute bridge": {"hip", "thrust"},
    "hip thrust": {"glute", "bridge"},
    "calf raise": {"calf", "press"},
    "lunge": {"lunges"},
    "lunges": {"lunge"},
    "step up": {"step", "up"},
    "pull up": {"pullup"},
    "pull-up": {"pullup"},
    "chin up": {"chinup"},
    "chin-up": {"chinup"},
}

_MIN_MATCH_SCORE = 0.20


def _word_set(value: str) -> set[str]:
    normalized = _normalize_for_match(value)
    return set(re.findall(r"[a-z0-9]+", normalized)) - {"and", "with"}


def _word_set_for_unknown(value: str) -> set[str]:
    words = _word_set(value)
    extra = _EXERCISE_SYNONYM_EXTRA_WORDS.get(_normalize_for_match(value))
    if extra:
        words |= extra
    return words


def _match_score(
    normalized_unknown: str,
    unknown_words: set[str],
    candidate: str,
) -> float:
    normalized_candidate = _normalize_for_match(candidate)
    candidate_words = _word_set(candidate)
    if not unknown_words:
        return difflib.SequenceMatcher(None, normalized_unknown, normalized_candidate).ratio()
    overlap = unknown_words & candidate_words
    word_score = (len(overlap) / len(unknown_words) + len(overlap) / len(candidate_words)) / 2.0
    seq_score = difflib.SequenceMatcher(None, normalized_unknown, normalized_candidate).ratio()
    return 0.6 * word_score + 0.4 * seq_score


def closest_hevy_titles(
    unknown_title: str,
    template_titles: Collection[str],
    n: int = 4,
) -> list[str]:
    if not template_titles:
        return []
    normalized_unknown = _normalize_for_match(unknown_title)
    unknown_words = _word_set_for_unknown(unknown_title)
    scored = [
        (title, _match_score(normalized_unknown, unknown_words, title))
        for title in template_titles
    ]
    scored.sort(key=lambda item: -item[1])
    return [title for title, score in scored if score >= _MIN_MATCH_SCORE][:n]
