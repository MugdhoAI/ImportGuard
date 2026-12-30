import json
from pathlib import Path

from app.models.schemas import TargetField
from app.services.csv_service import suggest_local


def test_mapping_evaluation():
    fixture = Path(__file__).parent / "fixtures" / "mapping_evaluation.json"
    cases = json.loads(fixture.read_text())

    tp = fp = fn = 0

    for case in cases:
        result = suggest_local(
            case["headers"],
            [TargetField(name=case["target"])],
        )[0]

        predicted = result["source_column"]
        expected = case["expected"]

        if predicted == expected and expected is not None:
            tp += 1
        else:
            if predicted is not None:
                fp += 1
            if expected is not None:
                fn += 1

    precision = tp / (tp + fp)
    recall = tp / (tp + fn)

    print(f"Precision: {precision:.2%}, Recall: {recall:.2%}")

    assert precision >= 0.90
    assert recall >= 0.90
