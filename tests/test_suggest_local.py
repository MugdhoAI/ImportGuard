from app.models.schemas import TargetField
from app.services.csv_service import suggest_local


def test_suggest_local_matches_exact_headers():
    schema = [TargetField(name="student_id"), TargetField(name="name")]
    suggestions = suggest_local(["student_id", "name"], schema)
    assert [s["source_column"] for s in suggestions] == ["student_id", "name"]
    assert [s["confidence"] for s in suggestions] == ["high", "high"]


def test_suggest_local_matches_after_normalization():
    schema = [
        TargetField(name="student_id"),
        TargetField(name="full_name"),
        TargetField(name="payment_date"),
    ]
    suggestions = suggest_local(["Student ID", "Full-Name", "PAYMENT DATE"], schema)
    assert [s["source_column"] for s in suggestions] == [
        "Student ID",
        "Full-Name",
        "PAYMENT DATE",
    ]
    assert all(s["confidence"] == "high" for s in suggestions)


def test_suggest_local_unmatched_field_gets_no_source_and_low_confidence():
    schema = [TargetField(name="student_id"), TargetField(name="nickname")]
    suggestions = suggest_local(["Student ID", "Name"], schema)
    assert suggestions[0]["source_column"] == "Student ID"
    assert suggestions[1]["source_column"] is None
    assert suggestions[1]["confidence"] == "low"


def test_suggest_local_always_needs_review_and_uses_identity():
    schema = [TargetField(name="email"), TargetField(name="missing_field")]
    suggestions = suggest_local(["Email"], schema)
    assert [s["target_field"] for s in suggestions] == ["email", "missing_field"]
    assert all(s["needs_review"] is True for s in suggestions)
    assert all(s["operation"] == "identity" for s in suggestions)


def test_suggest_local_with_no_headers_returns_low_confidence_for_all():
    schema = [TargetField(name="email")]
    suggestions = suggest_local([], schema)
    assert suggestions[0]["source_column"] is None
    assert suggestions[0]["confidence"] == "low"


def test_synonym_suggestion():
    result = suggest_local(
        ["Reg No"], [TargetField(name="student_id")]
    )[0]

    assert result["source_column"] == "Reg No"
    assert result["confidence_score"] == 0.90
    assert result["reasons"] == ["synonym"]


def test_fuzzy_suggestion():
    result = suggest_local(
        ["emial"], [TargetField(name="email")]
    )[0]

    assert result["source_column"] == "emial"
    assert "fuzzy" in result["reasons"]


def test_compatible_samples_increase_confidence():
    result = suggest_local(
        ["age"],
        [TargetField(name="age", type="integer")],
        {"age": ["21", "25"]},
    )[0]

    assert result["confidence_score"] == 1.0
    assert "type_match" in result["reasons"]


def test_incompatible_samples_reduce_confidence():
    result = suggest_local(
        ["age"],
        [TargetField(name="age", type="integer")],
        {"age": ["invalid"]},
    )[0]

    assert result["confidence_score"] == 0.70
    assert "type_mismatch" in result["reasons"]


def test_conflicting_sources_are_assigned_only_once():
    results = suggest_local(
        ["Student Name", "Full Name"],
        [
            TargetField(name="student_name"),
            TargetField(name="full_name"),
        ],
    )

    sources = [result["source_column"] for result in results]

    assert len(sources) == len(set(sources))
    assert sources == ["Student Name", "Full Name"]
    assert results[0]["runner_up"]["source_column"] == "Full Name"


def test_conflict_without_available_alternative():
    results = suggest_local(
        ["Student Name"],
        [
            TargetField(name="student_name"),
            TargetField(name="full_name"),
        ],
    )

    assert results[0]["source_column"] == "Student Name"
    assert results[1]["source_column"] is None
    assert results[1]["confidence"] == "low"


def test_suggestions_are_deterministic():
    headers = ["Reg No", "Student ID", "Email"]
    schema = [
        TargetField(name="student_id"),
        TargetField(name="email"),
    ]

    assert suggest_local(headers, schema) == suggest_local(
        list(reversed(headers)), schema
    )


def test_low_confidence_fuzzy_candidate():
    result = suggest_local(
        ["emailxyz"], [TargetField(name="email")]
    )[0]

    assert result["source_column"] == "emailxyz"
    assert result["confidence"] == "low"
    assert result["needs_review"] is True
