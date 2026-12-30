"""Deterministic header matching and confidence scoring."""

import re
from difflib import SequenceMatcher

SYNONYM_GROUPS = (
    ("student_id", "reg_no", "registration_number", "roll_no", "student_number"),
    ("email", "email_address", "e-mail", "mail_id"),
    ("full_name", "student_name", "name"),
    ("phone", "phone_number", "mobile", "mobile_number"),
    ("payment_status", "paid", "is_paid"),
    ("payment_date", "date_paid"),
    ("date_of_birth", "dob", "birth_date"),
    ("postal_code", "zip_code", "postcode"),
)


def normalize_header(value: str) -> str:
    """Remove formatting differences from a column name."""
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def header_score(source: str, target: str) -> tuple[float, str]:
    """Return a deterministic score and matching reason."""
    left = normalize_header(source)
    right = normalize_header(target)

    if not left or not right:
        return 0.0, "no_match"

    if left == right:
        return 0.95, "exact"

    for group in SYNONYM_GROUPS:
        normalized = {normalize_header(item) for item in group}
        if left in normalized and right in normalized:
            return 0.90, "synonym"

    similarity = SequenceMatcher(
        None, left, right, autojunk=False
    ).ratio()

    if similarity >= 0.70:
        return round(similarity * 0.80, 3), "fuzzy"

    return 0.0, "no_match"


def confidence_level(score: float) -> str:
    """Convert a numeric score into a review-friendly label."""
    if score >= 0.85:
        return "high"
    if score >= 0.65:
        return "medium"
    return "low"


def type_adjustment(
    samples: list[str],
    validator,
) -> tuple[float, str]:
    """Adjust confidence using non-empty sampled values."""
    values = [value for value in samples if value.strip()]

    if not values:
        return 0.0, "no_samples"

    valid = sum(validator(value) is None for value in values)
    ratio = valid / len(values)

    if ratio == 1.0:
        return 0.05, "type_match"

    return round(-0.25 * (1 - ratio), 3), "type_mismatch"


def resolve_conflicts(
    candidates: list[tuple[float, str, str]],
) -> dict[str, str]:
    """Assign each source and target at most once."""
    assigned: dict[str, str] = {}
    used_sources: set[str] = set()

    ranked = sorted(
        candidates,
        key=lambda item: (-item[0], item[1], item[2]),
    )

    for score, target, source in ranked:
        if score <= 0:
            continue

        if target in assigned or source in used_sources:
            continue

        assigned[target] = source
        used_sources.add(source)

    return assigned
