"""API regression tests for reviewer-approved deduplication."""

import csv
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.main import app

CSV_DATA = (
    b"email,name\n"
    b"a@example.test,Alice\n"
    b"b@example.test,Bob\n"
    b"a@example.test,Alex\n"
)

SCHEMA = [
    {"name": "email", "type": "string", "required": True},
    {"name": "name", "type": "string", "required": True},
]

MAPPINGS = [
    {
        "source_column": field,
        "target_field": field,
        "operation": "identity",
    }
    for field in ("email", "name")
]


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def process(
    client,
    *,
    strategy="keep-first",
    keys=None,
    preview=False,
    token=None,
    content=CSV_DATA,
    mappings=None,
):
    rule = {
        "key_fields": ["email"] if keys is None else keys,
        "strategy": strategy,
    }
    form = {
        "schema_data": json.dumps(SCHEMA),
        "mappings_json": json.dumps(
            MAPPINGS if mappings is None else mappings
        ),
        "deduplication_json": json.dumps(rule),
        "preview_only": str(preview).lower(),
    }

    if token is not None:
        form["approval_token"] = token

    return client.post(
        "/api/process",
        files={"file": ("input.csv", content)},
        data=form,
    )


def approval_token(client, **kwargs):
    response = process(client, preview=True, **kwargs)
    assert response.status_code == 200, response.text
    return response.json()["approval_token"]


def test_preview_returns_groups_without_export(client):
    response = process(client, preview=True)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "X-Export-Id" not in response.headers
    assert response.json()["duplicate_groups"] == [
        {
            "key": {"email": "a@example.test"},
            "source_row_numbers": [2, 4],
            "differing_fields": ["name"],
            "rows": [
                {
                    "source_row_number": 2,
                    "values": {
                        "email": "a@example.test",
                        "name": "Alice",
                    },
                },
                {
                    "source_row_number": 4,
                    "values": {
                        "email": "a@example.test",
                        "name": "Alex",
                    },
                },
            ],
        }
    ]
    assert response.json()["approval_token"]


def test_export_requires_approval(client):
    response = process(client)

    assert response.status_code == 422
    assert "approve" in response.json()["detail"].lower()
    assert "X-Export-Id" not in response.headers


def test_invalid_approval_token(client):
    assert process(client, token="invalid").status_code == 422


@pytest.mark.parametrize(
    ("strategy", "accepted_names", "rejected_count"),
    [
        ("keep-first", ["Alice", "Bob"], 1),
        ("keep-last", ["Bob", "Alex"], 1),
        ("reject-all", ["Bob"], 2),
    ],
)
def test_approved_export(
    client, strategy, accepted_names, rejected_count
):
    token = approval_token(client, strategy=strategy)
    response = process(client, strategy=strategy, token=token)

    assert response.status_code == 200
    assert response.headers["x-accepted-rows"] == str(
        len(accepted_names)
    )
    assert response.headers["x-rejected-rows"] == str(
        rejected_count
    )

    with zipfile.ZipFile(io.BytesIO(response.content)) as package:
        accepted = list(csv.DictReader(
            io.StringIO(package.read("accepted.csv").decode())
        ))
        rejected = list(csv.DictReader(
            io.StringIO(package.read("rejected.csv").decode())
        ))
        recipe = json.loads(package.read("recipe.json"))
        report = json.loads(package.read("report.json"))

    assert [row["name"] for row in accepted] == accepted_names
    assert len(rejected) == rejected_count
    assert recipe["deduplication"] == {
        "key_fields": ["email"],
        "strategy": strategy,
    }
    assert report["input_rows"] == (
        report["accepted_rows"] + report["rejected_rows"]
    )


def test_changed_strategy_requires_new_approval(client):
    token = approval_token(client)

    response = process(
        client, strategy="keep-last", token=token
    )
    assert response.status_code == 422


def test_changed_file_requires_new_approval(client):
    token = approval_token(client)

    response = process(
        client,
        token=token,
        content=CSV_DATA + b"c@example.test,Charlie\n",
    )
    assert response.status_code == 422


def test_changed_keys_require_new_approval(client):
    token = approval_token(client)

    response = process(client, token=token, keys=["name"])
    assert response.status_code == 422


def test_changed_mapping_requires_new_approval(client):
    token = approval_token(client)
    changed = [
        {**mapping, "operation": "uppercase"}
        for mapping in MAPPINGS
    ]

    response = process(client, token=token, mappings=changed)
    assert response.status_code == 422


@pytest.mark.parametrize(
    "keys",
    [[], ["unknown"], ["email", "email"]],
)
def test_invalid_key_configuration(client, keys):
    assert process(
        client, keys=keys, preview=True
    ).status_code == 422


def test_invalid_strategy(client):
    assert process(
        client, strategy="delete-random", preview=True
    ).status_code == 422


def test_recipe_replay_requires_fresh_approval(client):
    token = approval_token(client)
    response = process(client, token=token)
    assert response.status_code == 200

    with zipfile.ZipFile(io.BytesIO(response.content)) as package:
        recipe = package.read("recipe.json")

    files = {
        "file": (
            "second.csv",
            b"email,name\nx@example.test,X\nx@example.test,Y\n",
        ),
        "recipe_file": ("recipe.json", recipe, "application/json"),
    }

    assert client.post(
        "/api/replay", files=files
    ).status_code == 422

    assert client.post(
        "/api/replay",
        files=files,
        data={"approval_token": token},
    ).status_code == 422

    preview = client.post(
        "/api/replay",
        files=files,
        data={"preview_only": "true"},
    )
    assert preview.status_code == 200
    assert "X-Export-Id" not in preview.headers

    replay = client.post(
        "/api/replay",
        files=files,
        data={
            "approval_token": preview.json()["approval_token"],
        },
    )

    assert replay.status_code == 200
    assert replay.headers["x-accepted-rows"] == "1"
    assert replay.headers["x-rejected-rows"] == "1"
