from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app


def test_credentials_required():
    client = TestClient(app)
    path = f"/demo/runs/{uuid4()}/reviews"
    assert client.get(path).status_code == 401
    assert (
        client.post(
            path + "/ENG-362",
            json={
                "current_owner": None,
                "proposed_owner": "demo-07",
                "decision": "approved",
                "reason": "Capacity verified",
            },
        ).status_code
        == 401
    )


def test_actor_cannot_be_supplied_by_caller():
    client = TestClient(app)
    response = client.post(
        f"/demo/runs/{uuid4()}/reviews/ENG-362",
        headers={"Authorization": "Bearer test"},
        json={
            "current_owner": None,
            "proposed_owner": "demo-07",
            "decision": "approved",
            "reason": "Capacity verified",
            "actor": "team-lead",
        },
    )
    assert response.status_code == 422
