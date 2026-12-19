from fastapi.testclient import TestClient

from agentaegis import __version__
from agentaegis.interfaces.api.app import create_app


def test_health_reports_service_identity() -> None:
    client = TestClient(create_app())

    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "agentaegis",
        "version": __version__,
    }
