"""PRD endpoint tests: versioned creation, latest/specific fetch,
template-mode StreakU numbers (no keys in the test env)."""
import uuid

STREAKU_IDEA = ("StreakU, a habit tracker that keeps daily streaks alive "
                "with friends and gentle reminders")


def _make_project(client):
    r = client.post("/api/projects", json={"idea": STREAKU_IDEA})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_prd_versioned_creation_streaku(client):
    project_id = _make_project(client)

    r1 = client.post(f"/api/projects/{project_id}/prd")
    assert r1.status_code == 201, r1.text
    v1 = r1.json()
    assert v1["project_id"] == project_id
    assert v1["version"] == 1
    assert v1["status"] == "draft"
    assert v1["generated_by"] == "template"
    assert v1["model"] == "template"
    assert v1["feature_count"] == 5
    assert v1["story_count"] == 2
    assert v1["product_name"]

    r2 = client.post(f"/api/projects/{project_id}/prd")
    assert r2.status_code == 201, r2.text
    assert r2.json()["version"] == 2
    assert r2.json()["prd_id"] != v1["prd_id"]


def test_prd_get_latest_and_specific_version(client):
    project_id = _make_project(client)
    client.post(f"/api/projects/{project_id}/prd")
    client.post(f"/api/projects/{project_id}/prd")

    latest = client.get(f"/api/projects/{project_id}/prd")
    assert latest.status_code == 200
    assert latest.json()["version"] == 2
    assert latest.json()["content"]["product_name"]
    assert len(latest.json()["content"]["features"]) == 5

    v1 = client.get(f"/api/projects/{project_id}/prd/1")
    assert v1.status_code == 200
    assert v1.json()["version"] == 1

    missing = client.get(f"/api/projects/{project_id}/prd/99")
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"


def test_prd_missing_project_404(client):
    r = client.post(f"/api/projects/{uuid.uuid4()}/prd")
    assert r.status_code == 404
    assert r.json()["code"] == "NOT_FOUND"


def test_prd_no_prd_yet_404(client):
    project_id = _make_project(client)
    r = client.get(f"/api/projects/{project_id}/prd")
    assert r.status_code == 404


def test_health_reports_db_and_template_model(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert body["model"] == "template"
    assert body["generated_by"] == "template"
