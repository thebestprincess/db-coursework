from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from tests.transactions.test_payment import pay
from tests.transactions.test_cancellation import cancel


def entries(conn, entity, iid):
    return conn.execute(
        "SELECT operation, old_data, new_data, changed_at FROM audit_log WHERE entity=%s AND entity_id=%s ORDER BY id",
        (entity, iid),
    ).fetchall()


def test_audit_business_lifecycle(payment_booking):
    bid, _ = payment_booking
    with psycopg.connect("") as conn:
        _, tickets = pay(conn, bid, uuid4().hex)
        cancel(conn, bid)
        booking_events = entries(conn, "bookings", bid)
        ticket_events = entries(conn, "tickets", tickets[0])
        assert [e[0] for e in booking_events] == ["INSERT", "UPDATE", "UPDATE"]
        assert booking_events[0][1] is None
        assert booking_events[0][2]["status"] == "pending"
        assert booking_events[1][1]["status"] == "pending"
        assert booking_events[1][2]["status"] == "paid"
        assert booking_events[2][1]["status"] == "paid"
        assert booking_events[2][2]["status"] == "cancelled"
        assert all(e[3] is not None for e in booking_events + ticket_events)
        assert [e[0] for e in ticket_events] == ["INSERT", "UPDATE"]
        assert ticket_events[0][1] is None
        assert ticket_events[0][2]["status"] == "valid"
        assert ticket_events[1][1]["status"] == "valid"
        assert ticket_events[1][2]["status"] == "void"
        # An idempotent retry must not add audit events.
        cancel(conn, bid)
        assert entries(conn, "bookings", bid) == booking_events
        assert entries(conn, "tickets", tickets[0]) == ticket_events


@pytest.mark.parametrize("status", ["paid", "cancelled"])
def test_cannot_skip_payment_or_cancellation_steps(payment_booking, status):
    bid, _ = payment_booking
    with pytest.raises(psycopg.errors.CheckViolation):
        with psycopg.connect("") as conn:
            conn.execute("UPDATE bookings SET status=%s WHERE id=%s", (status, bid))
    with psycopg.connect("") as conn:
        assert (
            conn.execute("SELECT status FROM bookings WHERE id=%s", (bid,)).fetchone()[
                0
            ]
            == "pending"
        )
        assert len(entries(conn, "bookings", bid)) == 1


def test_cannot_reopen_cancelled_booking(payment_booking):
    bid, _ = payment_booking
    with psycopg.connect("") as conn:
        cancel(conn, bid)
    with pytest.raises(psycopg.errors.CheckViolation):
        with psycopg.connect("") as conn:
            conn.execute("UPDATE bookings SET status='pending' WHERE id=%s", (bid,))


def test_ticket_needs_payment(payment_booking):
    bid, _ = payment_booking
    with psycopg.connect("") as conn:
        item = conn.execute(
            "SELECT id FROM booking_items WHERE booking_id=%s", (bid,)
        ).fetchone()[0]
    with pytest.raises(psycopg.errors.CheckViolation):
        with psycopg.connect("") as conn:
            conn.execute("INSERT INTO tickets(booking_item_id) VALUES (%s)", (item,))


def test_cannot_reactivate_ticket(payment_booking):
    bid, _ = payment_booking
    with psycopg.connect("") as conn:
        _, tickets = pay(conn, bid, uuid4().hex)
        cancel(conn, bid)
    with pytest.raises(psycopg.errors.CheckViolation):
        with psycopg.connect("") as conn:
            conn.execute("UPDATE tickets SET status='valid' WHERE id=%s", (tickets[0],))


def test_audit_rollback(payment_booking):
    bid, _ = payment_booking
    with psycopg.connect("") as conn:
        before = entries(conn, "bookings", bid)
    with psycopg.connect("") as conn:
        _, tickets = pay(conn, bid, uuid4().hex)
        assert len(entries(conn, "bookings", bid)) == len(before) + 1
        assert entries(conn, "tickets", tickets[0])
        conn.rollback()
    with psycopg.connect("") as conn:
        assert entries(conn, "bookings", bid) == before
        assert entries(conn, "tickets", tickets[0]) == []
        assert (
            conn.execute("SELECT status FROM bookings WHERE id=%s", (bid,)).fetchone()[
                0
            ]
            == "pending"
        )


def test_delete_audit_preserves_old_data(payment_booking):
    bid, _ = payment_booking
    with psycopg.connect("") as conn:
        _, tickets = pay(conn, bid, uuid4().hex)
        cancel(conn, bid)
        conn.execute("DELETE FROM tickets WHERE id=%s", (tickets[0],))
        conn.execute(
            "DELETE FROM refunds WHERE payment_id IN (SELECT id FROM payments WHERE booking_id=%s)",
            (bid,),
        )
        conn.execute("DELETE FROM payments WHERE booking_id=%s", (bid,))
        conn.execute("DELETE FROM booking_items WHERE booking_id=%s", (bid,))
        conn.execute("DELETE FROM bookings WHERE id=%s", (bid,))
        for entity, iid in [("bookings", bid), ("tickets", tickets[0])]:
            event = entries(conn, entity, iid)[-1]
            assert event[0] == "DELETE"
            assert event[1]["id"] == iid
            assert event[2] is None


def test_api_cannot_edit_audit(payment_client):
    for query in ["DELETE FROM audit_log", "UPDATE audit_log SET operation=operation"]:
        with pytest.raises(ProgrammingError):
            with payment_client.app.state.engine.begin() as conn:
                conn.execute(text(query))
