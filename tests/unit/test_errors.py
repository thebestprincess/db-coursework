import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import DBAPIError
from app.main import create_app


@pytest.mark.parametrize(
    "sqlstate,status,code",
    [
        ("23505", 409, "conflict"),
        ("23503", 409, "related_record"),
        ("40001", 409, "transaction_conflict"),
        ("40P01", 409, "transaction_conflict"),
        ("23514", 422, "constraint_violation"),
        ("42883", 503, "dependency_unavailable"),
        ("08006", 503, "database_unavailable"),
        ("42501", 500, "database_error"),
    ],
)
def test_safe_database_errors(sqlstate, status, code):
    app = create_app(object())

    @app.get("/test-error")
    def fail():
        original = Exception("private-passenger-document")
        original.sqlstate = sqlstate
        raise DBAPIError("private-sql", {"password": "private-password"}, original)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/test-error")
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert "private" not in response.text
