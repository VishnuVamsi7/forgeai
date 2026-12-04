"""Project endpoint tests: create, fetch, 404, input validation."""
import uuid


def test_create_and_get_project(client):
    r = client.post("/api/projects", json={"idea": "StreakU, a habit tracker"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["name"] == "Streaku, A"  # first two words, capitalised
    assert body["idea"] == "StreakU, a habit tracker"
    assert body["share_key"]
    uuid.UUID(body["id"])  # id is a valid UUID string

    r2 = client.get(f"/api/projects/{body['id']}")
    assert r2.status_code == 200
    assert r2.json()["id"] == body["id"]


def test_get_missing_project_404_uniform_shape(client):
    r = client.get(f"/api/projects/{uuid.uuid4()}")
    assert r.status_code == 404
    body = r.json()
    assert set(body) == {"error", "code", "detail"}
    assert body["code"] == "NOT_FOUND"


def test_blank_idea_rejected(client):
    r = client.post("/api/projects", json={"idea": "   "})
    assert r.status_code == 422
    assert r.json()["code"] == "VALIDATION_ERROR"


def test_oversized_idea_rejected(client):
    r = client.post("/api/projects", json={"idea": "x" * 2001})
    assert r.status_code == 422


def test_short_idea_rejected(client):
    r = client.post("/api/projects", json={"idea": "ab"})
    assert r.status_code == 422
