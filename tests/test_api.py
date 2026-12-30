import io
import json
import zipfile

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_pages_health_and_examples():
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/favicon.ico").status_code == 200
    landing = client.get("/")
    assert "predictable" in landing.text
    assert landing.headers["cache-control"] == "no-cache, max-age=0, must-revalidate"
    assert landing.headers["pragma"] == "no-cache"
    assert "Choose your source" in client.get("/app").text
    assert "Privacy" in client.get("/privacy").text
    assert client.get("/examples/registrations.csv").status_code == 200


def test_product_shell_pages_and_payment_boundary():
    for path, heading in (
        ("/home", "Good work starts with a clean import."),
        ("/dashboard", "Dashboard"),
        ("/app", "Choose your source"),
        ("/billing", "Billing"),
        ("/payments", "Payment options"),
        ("/workspace", "Choose your source"),
        ("/history", "Import history"),
        ("/exports", "Exports"),
        ("/help", "Help"),
    ):
        response = client.get(path)
        assert response.status_code == 200
        assert heading in response.text
        for destination in (
            "/home", "/dashboard", "/app", "/history", "/exports",
            "/billing", "/payments", "/teams", "/settings", "/help",
        ):
            assert f'href="{destination}"' in response.text
    payments = client.get("/payments").text
    assert "Checkout is not active" in payments
    assert "does not collect or store card details" in payments


def test_profile_rejects_bad_extension_and_reports_local_profile():
    assert client.post("/api/profile", files={"file": ("data.txt", b"id\n1\n")}).status_code == 400
    response = client.post("/api/profile", files={"file": ("data.csv", b"id,name\n001,Amina\n")})
    assert response.status_code == 200
    assert response.json()["row_count"] == 1


def test_process_export_and_recipe_replay():
    data = b"ID,Flag\n001,true\n002,maybe\n"
    schema = [
        {"name": "id", "type": "string", "required": True},
        {"name": "flag", "type": "boolean", "required": True},
    ]
    mappings = [
        {
            "source_column": "ID",
            "target_field": "id",
            "operation": "identity",
            "needs_review": True,
        },
        {
            "source_column": "Flag",
            "target_field": "flag",
            "operation": "identity",
            "needs_review": True,
        },
    ]
    response = client.post(
        "/api/process",
        files={"file": ("in.csv", data)},
        data={"schema_data": json.dumps(schema), "mappings_json": json.dumps(mappings)},
    )
    assert response.status_code == 200
    assert response.headers["x-accepted-rows"] == "1"
    package = zipfile.ZipFile(io.BytesIO(response.content))
    recipe = package.read("recipe.json")
    assert set(package.namelist()) == {"accepted.csv", "rejected.csv", "recipe.json", "report.json"}
    replay = client.post(
        "/api/replay",
        files={
            "file": ("second.csv", b"ID,Flag\n003,false\n"),
            "recipe_file": ("recipe.json", recipe, "application/json"),
        },
    )
    assert replay.status_code == 200
    assert replay.headers["x-accepted-rows"] == "1"
    assert b"003,false" in zipfile.ZipFile(io.BytesIO(replay.content)).read("accepted.csv")


def test_manual_suggestions_work_and_meta_path_stays_disabled():
    data = b"student id,name\n001,Amina\n"
    schema = [{"name": "studentid", "type": "string", "required": True}]
    local = client.post(
        "/api/suggest-mappings",
        files={"file": ("a.csv", data)},
        data={"schema_data": json.dumps(schema), "mode": "local"},
    )
    assert local.status_code == 200 and local.json()["source"] == "local"
    meta = client.post(
        "/api/suggest-mappings",
        files={"file": ("a.csv", data)},
        data={"schema_data": json.dumps(schema), "mode": "meta"},
    )
    assert meta.status_code == 503
    assert "disabled" in meta.json()["detail"]


def test_local_suggestion_metadata_and_offline_operation(monkeypatch):
    def unexpected_model_call(*args, **kwargs):
        raise AssertionError("Local suggestions must not call Meta")

    monkeypatch.setattr(
        "app.api.routes.suggest_mappings", unexpected_model_call
    )

    response = client.post(
        "/api/suggest-mappings",
        files={"file": ("data.csv", b"Reg No,Age\n001,21\n002,25\n")},
        data={
            "schema_data": json.dumps([
                {"name": "student_id", "type": "string"},
                {"name": "age", "type": "integer"},
            ]),
            "mode": "local",
            "include_samples": "false",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "local"

    student, age = body["mappings"]

    assert student["source_column"] == "Reg No"
    assert "synonym" in student["reasons"]
    assert student["needs_review"] is True

    assert age["confidence_score"] == 1.0
    assert age["confidence"] == "high"
    assert "type_match" in age["reasons"]


def test_local_suggestions_resolve_source_conflicts():
    response = client.post(
        "/api/suggest-mappings",
        files={"file": ("data.csv", b"Student Name\nAmina\n")},
        data={
            "schema_data": json.dumps([
                {"name": "student_name"},
                {"name": "full_name"},
            ]),
            "mode": "local",
        },
    )

    assert response.status_code == 200
    first, second = response.json()["mappings"]

    assert first["source_column"] == "Student Name"
    assert second["source_column"] is None
    assert second["confidence"] == "low"
    assert second["runner_up"]["source_column"] == "Student Name"
