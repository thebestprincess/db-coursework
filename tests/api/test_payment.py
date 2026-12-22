from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError


def test_payment_and_retry(payment_client, payment_booking):
    bid, payload = payment_booking
    # Changing today's tariff must not change the booked price.
    with psycopg.connect("") as conn:
        conn.execute(
            "UPDATE flight_seats SET price=9000 WHERE flight_id=%s",
            (payload["flight_id"],),
        )
    url = f"/bookings/{bid}/payment"
    body = {"payment_reference": uuid4().hex}
    first = payment_client.post(url, json=body)
    assert first.status_code == 200, first.text
    assert len(first.json()["ticket_ids"]) == 1
    assert payment_client.post(url, json=body).json() == first.json()
    assert payment_client.get(f"/bookings/{bid}").json()["status"] == "paid"
    assert (
        payment_client.post(url, json={"payment_reference": uuid4().hex}).status_code
        == 409
    )
    with psycopg.connect("") as conn:
        assert conn.execute(
            "SELECT amount FROM payments WHERE booking_id=%s", (bid,)
        ).fetchall() == [(5000,)]
        assert conn.execute(
            "SELECT t.id FROM tickets t JOIN booking_items bi ON bi.id=t.booking_item_id WHERE bi.booking_id=%s",
            (bid,),
        ).fetchall() == [(first.json()["ticket_ids"][0],)]


@pytest.mark.parametrize(
    "state,expected", [("cancelled", 409), ("departed", 422), ("inactive", 409)]
)
def test_payment_unavailable(payment_client, payment_booking, state, expected):
    bid, payload = payment_booking
    with psycopg.connect("") as conn:
        if state == "cancelled":
            conn.execute("SELECT * FROM cancel_booking(%s)", (bid,))
        elif state == "inactive":
            conn.execute(
                "UPDATE booking_items SET active=false WHERE booking_id=%s", (bid,)
            )
        else:
            conn.execute(
                "UPDATE flights SET departure_at=now()-interval '1 day' WHERE id=%s",
                (payload["flight_id"],),
            )
    result = payment_client.post(
        f"/bookings/{bid}/payment", json={"payment_reference": uuid4().hex}
    )
    assert result.status_code == expected, result.text
    with psycopg.connect("") as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM payments WHERE booking_id=%s", (bid,)
            ).fetchone()[0]
            == 0
        )


def test_invalid_reference_and_missing_booking(payment_client, payment_booking):
    bid, _ = payment_booking
    for reference in ["", " ", "x" * 101]:
        assert (
            payment_client.post(
                f"/bookings/{bid}/payment", json={"payment_reference": reference}
            ).status_code
            == 422
        )
    assert (
        payment_client.post(
            "/bookings/9223372036854775807/payment",
            json={"payment_reference": "missing"},
        ).status_code
        == 404
    )


def test_no_direct_financial_writes(payment_client):
    for query in ["DELETE FROM payments", "DELETE FROM tickets"]:
        with pytest.raises(ProgrammingError):
            with payment_client.app.state.engine.begin() as conn:
                conn.execute(text(query))
