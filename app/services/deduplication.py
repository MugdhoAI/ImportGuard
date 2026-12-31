"""Deterministic duplicate detection and resolution."""

from collections import defaultdict

from app.models.schemas import DeduplicationRule


def find_duplicate_groups(
    records: list[dict[str, str]],
    key_fields: list[str],
) -> list[list[int]]:
    """Return groups of duplicate record indices in input order."""
    groups: dict[tuple[str, ...], list[int]] = defaultdict(list)

    for index, record in enumerate(records):
        key = tuple(record[field] for field in key_fields)
        groups[key].append(index)

    return [
        indices
        for indices in groups.values()
        if len(indices) > 1
    ]


def duplicate_rejections(
    groups: list[list[int]],
    rule: DeduplicationRule,
    *,
    approved: bool = False,
) -> set[int]:
    """Return indices to reject only after explicit approval."""
    if not approved:
        return set()

    rejected: set[int] = set()

    for group in groups:
        if rule.strategy == "keep-first":
            rejected.update(group[1:])
        elif rule.strategy == "keep-last":
            rejected.update(group[:-1])
        elif rule.strategy == "reject-all":
            rejected.update(group)

    return rejected
