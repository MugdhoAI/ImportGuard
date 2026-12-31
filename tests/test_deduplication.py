"""Regression tests for duplicate detection and reviewer approval."""

import pytest
from pydantic import ValidationError

from app.models.schemas import DeduplicationRule
from app.services.deduplication import (
    duplicate_rejections,
    find_duplicate_groups,
)


@pytest.fixture
def records():
    return [
        {"email": "a@example.com", "name": "Alice"},
        {"email": "b@example.com", "name": "Bob"},
        {"email": "a@example.com", "name": "Alice"},
        {"email": "a@example.com", "name": "Alex"},
        {"email": "c@example.com", "name": "Charlie"},
    ]


def test_single_key(records):
    assert find_duplicate_groups(records, ["email"]) == [[0, 2, 3]]


def test_composite_key(records):
    assert find_duplicate_groups(
        records, ["email", "name"]
    ) == [[0, 2]]


def test_no_duplicates(records):
    assert find_duplicate_groups(records, ["name", "email"]) == [[0, 2]]
    assert find_duplicate_groups(records[:2], ["email"]) == []


def test_empty_records():
    assert find_duplicate_groups([], ["email"]) == []


def test_multiple_groups():
    records = [
        {"id": "a"},
        {"id": "b"},
        {"id": "a"},
        {"id": "b"},
    ]
    assert find_duplicate_groups(records, ["id"]) == [[0, 2], [1, 3]]


def test_blank_keys():
    records = [{"email": ""}, {"email": ""}]
    assert find_duplicate_groups(records, ["email"]) == [[0, 1]]


def test_exact_matching():
    records = [{"name": "Alice"}, {"name": "alice"}]
    assert find_duplicate_groups(records, ["name"]) == []


@pytest.mark.parametrize(
    ("strategy", "expected"),
    [
        ("keep-first", {2, 3}),
        ("keep-last", {0, 2}),
        ("reject-all", {0, 2, 3}),
    ],
)
def test_approved_strategies(strategy, expected):
    rule = DeduplicationRule(
        key_fields=["email"],
        strategy=strategy,
    )
    assert duplicate_rejections(
        [[0, 2, 3]], rule, approved=True
    ) == expected


@pytest.mark.parametrize(
    "strategy",
    ["keep-first", "keep-last", "reject-all"],
)
def test_no_rejection_without_approval(strategy):
    rule = DeduplicationRule(
        key_fields=["email"],
        strategy=strategy,
    )
    assert duplicate_rejections([[0, 2, 3]], rule) == set()


@pytest.mark.parametrize(
    "key_fields",
    [[], [""], [" "], ["email", "email"]],
)
def test_invalid_key_fields(key_fields):
    with pytest.raises(ValidationError):
        DeduplicationRule(
            key_fields=key_fields,
            strategy="keep-first",
        )


def test_invalid_strategy():
    with pytest.raises(ValidationError):
        DeduplicationRule(
            key_fields=["email"],
            strategy="delete-random",
        )


@pytest.fixture
def csv_pipeline():
    from app.models.schemas import MappingEntry, TargetField
    from app.services.csv_service import parse_csv

    parsed = parse_csv(
        b"email,name\n"
        b"a@example.com,Alice\n"
        b"b@example.com,Bob\n"
        b"a@example.com,Alex\n"
    )
    schema = [
        TargetField(name="email"),
        TargetField(name="name"),
    ]
    mappings = [
        MappingEntry(source_column="email", target_field="email"),
        MappingEntry(source_column="name", target_field="name"),
    ]
    return parsed, schema, mappings


def test_pipeline_preview_preserves_rows(csv_pipeline):
    from app.services.csv_service import process_csv

    rule = DeduplicationRule(
        key_fields=["email"],
        strategy="keep-first",
    )

    result, report = process_csv(
        *csv_pipeline,
        deduplication=rule,
    )

    assert report["accepted_rows"] == 3
    assert report["rejected_rows"] == 0
    assert result["duplicate_groups"] == [
        {
            "key": {"email": "a@example.com"},
            "source_row_numbers": [2, 4],
            "differing_fields": ["name"],
            "rows": [
                {
                    "source_row_number": 2,
                    "values": {
                        "email": "a@example.com",
                        "name": "Alice",
                    },
                },
                {
                    "source_row_number": 4,
                    "values": {
                        "email": "a@example.com",
                        "name": "Alex",
                    },
                },
            ],
        }
    ]


@pytest.mark.parametrize(
    ("strategy", "names", "rejected_rows"),
    [
        ("keep-first", ["Alice", "Bob"], ["4"]),
        ("keep-last", ["Bob", "Alex"], ["2"]),
        ("reject-all", ["Bob"], ["2", "4"]),
    ],
)
def test_pipeline_approved_strategies(
    csv_pipeline, strategy, names, rejected_rows
):
    from app.services.csv_service import process_csv

    rule = DeduplicationRule(
        key_fields=["email"],
        strategy=strategy,
    )

    result, report = process_csv(
        *csv_pipeline,
        deduplication=rule,
        deduplication_approved=True,
    )

    assert [row["name"] for row in result["accepted"]] == names
    assert [
        row["_source_row_number"]
        for row in result["rejected"]
    ] == rejected_rows

    assert report["input_rows"] == (
        report["accepted_rows"] + report["rejected_rows"]
    )
    assert result["recipe"]["deduplication"] == rule.model_dump()


def test_pipeline_unknown_key(csv_pipeline):
    from app.services.csv_service import CSVError, process_csv

    rule = DeduplicationRule(
        key_fields=["unknown"],
        strategy="keep-first",
    )

    with pytest.raises(CSVError, match="unknown target field"):
        process_csv(*csv_pipeline, deduplication=rule)


def test_recipe_round_trip(csv_pipeline):
    import json

    from app.services.csv_service import load_recipe, process_csv

    rule = DeduplicationRule(
        key_fields=["email"],
        strategy="keep-last",
    )

    result, _ = process_csv(
        *csv_pipeline,
        deduplication=rule,
        deduplication_approved=True,
    )

    recipe = load_recipe(json.dumps(result["recipe"]).encode())

    assert recipe.deduplication == rule
    assert "approved" not in recipe.deduplication.model_dump()


@pytest.mark.parametrize(
    ("strategy", "rejected_count", "reason"),
    [
        ("keep-first", 1, "kept source row 2"),
        ("keep-last", 1, "kept source row 4"),
        ("reject-all", 2, "no row was kept"),
    ],
)
def test_duplicate_reporting(
    csv_pipeline, strategy, rejected_count, reason
):
    import json

    from app.services.csv_service import process_csv

    rule = DeduplicationRule(
        key_fields=["email"],
        strategy=strategy,
    )

    result, report = process_csv(
        *csv_pipeline,
        deduplication=rule,
        deduplication_approved=True,
    )

    assert report["duplicate_groups"] == 1
    assert report["duplicate_rows_detected"] == 2
    assert report["duplicate_rows_rejected"] == rejected_count

    for row in result["rejected"]:
        assert json.loads(row["_errors"]) == [
            f"Duplicate record: {strategy}; {reason}"
        ]


def test_duplicate_report_without_approval(csv_pipeline):
    from app.services.csv_service import process_csv

    rule = DeduplicationRule(
        key_fields=["email"],
        strategy="keep-first",
    )

    _, report = process_csv(
        *csv_pipeline,
        deduplication=rule,
    )

    assert report["duplicate_groups"] == 1
    assert report["duplicate_rows_detected"] == 2
    assert report["duplicate_rows_rejected"] == 0


def test_duplicate_report_without_rule(csv_pipeline):
    from app.services.csv_service import process_csv

    _, report = process_csv(*csv_pipeline)

    assert report["duplicate_groups"] == 0
    assert report["duplicate_rows_detected"] == 0
    assert report["duplicate_rows_rejected"] == 0
