from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError


@pytest.mark.parametrize("paid", [False, True])
def test_cancel_and_rebook(payment_client, payment_booking, paid):
    bid, payload = payment_booking
    payment = None
    if paid:
        response = payment_client.post(
            f"/bookings/{bid}/payment", json={"payment_reference": uuid4().hex}
        )
        assert response.status_code == 200
        payment = response.json()
    result = payment_client.post(f"/bookings/{bid}/cancel")
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "cancelled"
    assert (result.json()["refund_id"] is not None) == paid
    assert payment_client.post(f"/bookings/{bid}/cancel").json() == result.json()
    assert payment_client.get(f"/bookings/{bid}").json()["status"] == "cancelled"
    assert (
        payment_client.post(
            f"/bookings/{bid}/payment", json={"payment_reference": uuid4().hex}
        ).status_code
        == 409
    )
    with psycopg.connect("") as conn:
        assert (
            conn.execute(
                "SELECT bool_or(active) FROM booking_items WHERE booking_id=%s", (bid,)
            ).fetchone()[0]
            is False
        )
        if paid:
            assert conn.execute(
                "SELECT payment_id, amount FROM refunds WHERE payment_id=%s",
                (payment["payment_id"],),
            ).fetchall() == [(payment["payment_id"], 5000)]
            assert (
                conn.execute(
                    "SELECT status FROM tickets WHERE id=%s",
                    (payment["ticket_ids"][0],),
                ).fetchone()[0]
                == "void"
            )
        else:
            assert (
                conn.execute(
                    "SELECT count(*) FROM payments WHERE booking_id=%s", (bid,)
                ).fetchone()[0]
                == 0
            )
    # Both the seat and passenger become available; the old record stays in history.
    second = payment_client.post("/bookings", json=payload)
    assert second.status_code == 201, second.text
    assert second.json()["booking_id"] != bid
    assert payment_client.get(f"/bookings/{bid}").json()["items"][0]["active"] is False


def test_cancel_departed_flight(payment_client, payment_booking):
    bid, payload = payment_booking
    with psycopg.connect("") as conn:
        conn.execute(
            "UPDATE flights SET departure_at=now()-interval '1 day' WHERE id=%s",
            (payload["flight_id"],),
        )
    assert payment_client.post(f"/bookings/{bid}/cancel").status_code == 422
    assert payment_client.get(f"/bookings/{bid}").json()["status"] == "pending"
    assert payment_client.get(f"/bookings/{bid}").json()["items"][0]["active"] is True


def test_cancel_unknown_and_refund_permissions(payment_client):
    assert (
        payment_client.post("/bookings/9223372036854775807/cancel").status_code == 404
    )
    with pytest.raises(ProgrammingError):
        with payment_client.app.state.engine.begin() as conn:
            conn.execute(text("DELETE FROM refunds"))
