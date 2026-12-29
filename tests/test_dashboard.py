from fastapi.testclient import TestClient

from app.main import app


def test_dashboard_assets():
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    assert "Synthetic data" in response.text
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    for asset in ("dashboard.js", "style.css"):
        assert client.get(f"/assets/{asset}").status_code == 200
