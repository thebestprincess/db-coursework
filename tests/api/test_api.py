import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import URL, create_engine

from app.main import create_app
from app import reports
from tests.transactions.test_booking import module


@pytest.fixture
def example():
    with psycopg.connect("") as conn:
        return module.seed(conn, "API-" + uuid4().hex[:12])


@pytest.fixture
def client():
    engine = create_engine(
        URL.create(
            "postgresql+psycopg",
            username="flight_app",
            password=os.environ["APP_DB_PASSWORD"],
            host=os.environ["PGHOST"],
            port=int(os.environ.get("PGPORT", "5432")),
            database=os.environ["PGDATABASE"],
        )
    )
    with TestClient(create_app(engine)) as client:
        yield client
    engine.dispose()


def test_booking_lifecycle_available_part(client, example):
    payload, _, _ = example
    assert client.get("/health").status_code == 200
    response = client.get("/flights?departure=SVO&sort=departure_at&direction=desc")
    assert response.status_code == 200, response.text
    assert response.json()["total"] >= 1
    url = f"/flights/{payload['flight_id']}/seats"
    assert all(s["available"] for s in client.get(url).json()["items"])
    response = client.post("/bookings", json=payload)
    assert response.status_code == 201, response.text
    booking = response.json()
    assert booking["total_amount"] == "5000.00"
    assert client.post("/bookings", json=payload).status_code == 409
    detail = client.get(f"/bookings/{booking['booking_id']}")
    assert detail.status_code == 200
    assert detail.json()["passenger_id"] == payload["passenger_id"]
    assert detail.json()["seat_id"] == payload["seat_id"]
    assert "items" not in detail.json()
    assert (
        client.get("/bookings", params={"customer_id": payload["customer_id"]}).json()[
            "total"
        ]
        == 1
    )
    assert client.get(url, params={"available": True}).json()["total"] == 1


@pytest.mark.parametrize(
    "resource,payload,update",
    [
        (
            "customers",
            {"email": "USER-{tag}@example.test"},
            {"email": "updated-{tag}@example.test"},
        ),
        (
            "passengers",
            {"full_name": "Иван", "document_number": "{tag}"},
            {"full_name": "Пётр", "document_number": "{tag}"},
        ),
        ("airlines", {"name": "{tag}"}, {"name": "updated-{tag}"}),
    ],
)
def test_crud(client, resource, payload, update):
    tag = uuid4().hex
    payload = {k: v.format(tag=tag) for k, v in payload.items()}
    update = {k: v.format(tag=tag) for k, v in update.items()}
    created = client.post("/" + resource, json=payload)
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]
    assert client.post("/" + resource, json=payload).status_code == 409
    assert client.get(f"/{resource}/{item_id}").status_code == 200
    changed = client.put(f"/{resource}/{item_id}", json=update)
    assert changed.status_code == 200, changed.text
    page = client.get(
        "/" + resource, params={"q": tag, "limit": 1, "sort": "id", "direction": "desc"}
    )
    assert page.status_code == 200
    assert page.json()["total"] == 1
    assert len(page.json()["items"]) == 1
    assert (
        client.get("/" + resource, params={"q": tag, "offset": 1}).json()["items"] == []
    )
    assert client.delete(f"/{resource}/{item_id}").status_code == 204
    assert client.get(f"/{resource}/{item_id}").status_code == 404
    assert client.put(f"/{resource}/{item_id}", json=update).status_code == 404
    assert client.delete(f"/{resource}/{item_id}").status_code == 404


def test_aircraft_seats_flights_crud(client, example):
    payload, _, _ = example
    original = client.get(f"/flights/{payload['flight_id']}").json()
    plane = client.get(f"/aircraft/{original['aircraft_id']}").json()
    created = client.post(
        "/aircraft",
        json={"registration": uuid4().hex[:20], "airline_id": plane["airline_id"]},
    )
    assert created.status_code == 201, created.text
    plane_id = created.json()["id"]
    plane_data = {"registration": uuid4().hex[:20], "airline_id": plane["airline_id"]}
    assert client.put(f"/aircraft/{plane_id}", json=plane_data).status_code == 200
    seat = client.post("/seats", json={"aircraft_id": plane_id, "number": "7A"}).json()
    assert (
        client.put(
            f"/seats/{seat['id']}", json={"aircraft_id": plane_id, "number": "7B"}
        ).status_code
        == 200
    )
    start = datetime.now(timezone.utc) + timedelta(days=5)
    flight_data = {k: original[k] for k in ["departure_id", "destination_id"]}
    flight_data.update(
        number=uuid4().hex[:15],
        aircraft_id=plane_id,
        departure_at=start.isoformat(),
        arrival_at=(start + timedelta(hours=2)).isoformat(),
    )
    created = client.post("/flights", json=flight_data)
    assert created.status_code == 201, created.text
    fid = created.json()["id"]
    assert client.put(f"/flights/{fid}", json=flight_data).status_code == 200
    seats_url = f"/flights/{fid}/seats"
    assert client.post(
        seats_url, json={"seat_id": payload["seat_id"], "price": "100.50"}
    ).status_code == 409
    assignment = client.post(seats_url, json={"seat_id": seat["id"], "price": "100.50"})
    assert assignment.status_code == 201
    assert assignment.json()["aircraft_id"] == plane_id
    other_plane = plane["id"]
    assert client.put(
        f"/flights/{fid}", json={**flight_data, "aircraft_id": other_plane}
    ).status_code == 409
    assert client.put(
        f"/seats/{seat['id']}", json={"aircraft_id": other_plane, "number": "7B"}
    ).status_code == 409
    assert (
        client.put(seats_url + f"/{seat['id']}", json={"price": "200.50"}).json()[
            "price"
        ]
        == "200.50"
    )
    assert client.delete(f"/aircraft/{plane_id}").status_code == 409
    assert client.delete(seats_url + f"/{seat['id']}").status_code == 204
    assert client.delete(f"/flights/{fid}").status_code == 204
    assert client.delete(f"/seats/{seat['id']}").status_code == 204
    assert client.delete(f"/aircraft/{plane_id}").status_code == 204


def test_airports_crud(client):
    # Find an unused IATA-like code in this isolated test database.
    import itertools

    with psycopg.connect("") as conn:
        taken = {r[0] for r in conn.execute("SELECT code FROM airports")}
    code = next(
        "".join(c)
        for c in itertools.product("XYZ", repeat=3)
        if "".join(c) not in taken
    )
    result = client.post("/airports", json={"code": code, "city": "Тест"})
    assert result.status_code == 201
    iid = result.json()["id"]
    assert (
        client.put(
            f"/airports/{iid}", json={"code": code, "city": "Другой"}
        ).status_code
        == 200
    )
    assert client.delete(f"/airports/{iid}").status_code == 204


@pytest.mark.parametrize(
    "url",
    [
        "/flights?limit=0",
        "/customers?offset=-1",
        "/flights?sort=id;DROP%20TABLE%20flights",
        "/flights?departure=bad",
        "/bookings/-1",
        "/reports/occupancy?date_from=2026-12-02&date_to=2026-12-01",
    ],
)
def test_invalid_queries(client, url):
    result = client.get(url)
    assert result.status_code == 422, result.text
    assert "error" in result.json()


def test_input_and_foreign_key_errors(client, example):
    assert client.post("/customers", json={"email": "bad"}).status_code == 422
    assert (
        client.post(
            "/passengers", json={"full_name": " ", "document_number": "x"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/customers", json={"email": "a@b.test", "is_admin": True}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/aircraft", json={"registration": "bad", "airline_id": 999999999}
        ).status_code
        == 409
    )
    payload, _, _ = example
    invalid = {**payload, "passenger_id": 999999999}
    assert client.post("/bookings", json=invalid).status_code == 409
    assert (
        client.get("/bookings", params={"flight_id": payload["flight_id"]}).json()[
            "total"
        ]
        == 0
    )
    assert client.post("/bookings", json=payload).status_code == 201


def test_report_adapter(client, example, tmp_path, monkeypatch):
    monkeypatch.setattr(reports, "REPORT_DIR", tmp_path)
    params = {"date_from": "2020-01-01", "date_to": "2100-01-01", "limit": 1}
    assert len(client.get("/reports").json()) == 8
    assert client.get("/reports/occupancy", params=params).status_code == 503
    assert client.get("/reports/unknown", params=params).status_code == 404
    assert client.get("/reports/passenger-history", params=params).status_code == 422
    (tmp_path / "occupancy.sql").write_text(
        "SELECT id FROM flights WHERE departure_at >= CAST(:date_from AS date) AND departure_at < CAST(:date_to AS date) ORDER BY id"
    )
    result = client.get("/reports/occupancy", params=params)
    assert result.status_code == 200, result.text
    assert len(result.json()["items"]) == 1


def test_openapi(client):
    spec = client.get("/openapi.json").json()
    assert "/bookings/{booking_id}/payment" in spec["paths"]
    assert "CustomerOut" in spec["components"]["schemas"]
    assert client.get("/docs").status_code == 200


def test_api_role_cannot_change_booking_status(client, example):
    from sqlalchemy import text
    from sqlalchemy.exc import ProgrammingError

    payload, _, _ = example
    bid = client.post("/bookings", json=payload).json()["booking_id"]
    with pytest.raises(ProgrammingError):
        with client.app.state.engine.begin() as conn:
            conn.execute(
                text("UPDATE bookings SET status='paid' WHERE id=:id"), {"id": bid}
            )
    assert client.get(f"/bookings/{bid}").json()["status"] == "pending"


def test_flight_requires_timezone_and_valid_route(client):
    payload = {
        "number": "AB100",
        "aircraft_id": 1,
        "departure_id": 1,
        "destination_id": 2,
        "departure_at": "2030-01-01T10:00:00",
        "arrival_at": "2030-01-01T12:00:00",
    }
    assert client.post("/flights", json=payload).status_code == 422
    payload.update(
        departure_at="2030-01-01T12:00:00+03:00", arrival_at="2030-01-01T10:00:00+03:00"
    )
    assert client.post("/flights", json=payload).status_code == 422
    payload.update(arrival_at="2030-01-01T14:00:00+03:00", destination_id=1)
    assert client.post("/flights", json=payload).status_code == 422
