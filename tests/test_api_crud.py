"""
Integration tests for API CRUD, Auth, Health, and Prometheus Metrics.
Part of Phase 2 (Continuous Integration & Testing) for ENSP461 Capstone.
"""

import sys
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent.parent))

from api import app
import db

client = TestClient(app)


def setup_module(module):
    """Ensure database is initialized before testing."""
    db.init_db()


def test_root_endpoint():
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "course" in data


def test_healthz_and_readyz():
    resp_health = client.get("/healthz")
    assert resp_health.status_code == 200
    assert resp_health.json()["status"] == "ok"

    resp_ready = client.get("/readyz")
    assert resp_ready.status_code == 200
    assert resp_ready.json()["status"] == "ready"


def test_prometheus_metrics():
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "text/plain" in response.headers["content-type"]
    content = response.text
    assert "http_requests_total" in content
    assert "tasks_total" in content
    assert "app_uptime_seconds" in content


def test_auth_login_success_and_failure():
    # Valid credentials (seeded default user)
    valid_payload = {"username": "arjun", "password": "password123"}
    resp = client.post("/api/auth/login", json=valid_payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    assert "token" in data
    assert data["user"]["username"] == "arjun"

    # Invalid credentials
    invalid_payload = {"username": "arjun", "password": "wrongpassword"}
    resp_fail = client.post("/api/auth/login", json=invalid_payload)
    assert resp_fail.status_code == 401


def test_task_crud_lifecycle():
    # 1. CREATE Task
    new_task = {
        "title": "Prepare Q3 Vendor Audit",
        "description": "Send audit documentation to Raghav by Thursday",
        "topic_key": "vendor_audit",
        "direction": "arjun_owes",
        "responsible_party": "Arjun Malhotra",
        "counterparty": "Raghav Sethi",
        "deadline": "2026-09-24T18:00:00",
        "status": "open",
        "priority": "high"
    }
    create_resp = client.post("/api/tasks", json=new_task)
    assert create_resp.status_code == 200
    created = create_resp.json()["data"]
    task_id = created["id"]
    assert created["title"] == "Prepare Q3 Vendor Audit"
    assert created["status"] == "open"

    # 2. READ Single Task
    get_resp = client.get(f"/api/tasks/{task_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["data"]["id"] == task_id

    # 3. LIST Tasks
    list_resp = client.get("/api/tasks")
    assert list_resp.status_code == 200
    assert list_resp.json()["count"] >= 1

    # 4. UPDATE Task (Mark status as done)
    update_payload = {"status": "done", "priority": "low"}
    update_resp = client.put(f"/api/tasks/{task_id}", json=update_payload)
    assert update_resp.status_code == 200
    assert update_resp.json()["data"]["status"] == "done"
    assert update_resp.json()["data"]["priority"] == "low"

    # 5. DELETE Task
    delete_resp = client.delete(f"/api/tasks/{task_id}")
    assert delete_resp.status_code == 200

    # 6. VERIFY Deletion
    verify_resp = client.get(f"/api/tasks/{task_id}")
    assert verify_resp.status_code == 404


def test_brief_and_ledger_endpoints():
    brief_resp = client.get("/api/brief?date=2026-09-23")
    assert brief_resp.status_code == 200
    assert brief_resp.json()["status"] == "success"
    assert "my_actions" in brief_resp.json()["data"]

    ledger_resp = client.get("/api/ledger?date=2026-09-23")
    assert ledger_resp.status_code == 200
    assert ledger_resp.json()["status"] == "success"
    assert len(ledger_resp.json()["data"]["commitments"]) >= 1


def test_rebuild_and_qa_503_fallback(monkeypatch):
    import api as api_module

    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    monkeypatch.setattr(api_module, "build_ledger", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("503 UNAVAILABLE")))
    monkeypatch.setattr(api_module, "answer_question", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("503 UNAVAILABLE")))

    rebuild_resp = client.post("/api/rebuild", json={"date_str": "2026-09-23"})
    assert rebuild_resp.status_code == 200
    assert rebuild_resp.json()["status"] == "success"
    assert rebuild_resp.json()["mode"] == "precompiled_fallback"

    qa_resp = client.post("/api/qa", json={"question": "Who owns the Mumbai lease?", "date_str": "2026-09-23"})
    assert qa_resp.status_code == 200
    assert qa_resp.json()["status"] == "success"
    assert "Mumbai" in qa_resp.json()["answer"]
