from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from tests.transactions.test_payment import pay


def cancel(conn, bid):
    return conn.execute("SELECT * FROM cancel_booking(%s)", (bid,)).fetchone()


def test_cancel_rolls_back_all_changes(payment_booking):
    bid, _ = payment_booking
    constraint = "test_cancel_failure_" + uuid4().hex
    with psycopg.connect("") as conn:
        payment_id, tickets = pay(conn, bid, uuid4().hex)
        conn.execute(
            sql.SQL(
                "ALTER TABLE bookings ADD CONSTRAINT {} CHECK (id <> {} OR status <> 'cancelled')"
            ).format(sql.Identifier(constraint), sql.Literal(bid))
        )
    try:
        with pytest.raises(psycopg.errors.CheckViolation):
            with psycopg.connect("") as conn:
                cancel(conn, bid)
        with psycopg.connect("") as conn:
            assert (
                conn.execute(
                    "SELECT count(*) FROM refunds WHERE payment_id=%s", (payment_id,)
                ).fetchone()[0]
                == 0
            )
            assert (
                conn.execute(
                    "SELECT status FROM tickets WHERE id=%s", (tickets[0],)
                ).fetchone()[0]
                == "valid"
            )
            assert (
                conn.execute(
                    "SELECT bool_and(active) FROM booking_items WHERE booking_id=%s",
                    (bid,),
                ).fetchone()[0]
                is True
            )
            assert (
                conn.execute(
                    "SELECT status FROM bookings WHERE id=%s", (bid,)
                ).fetchone()[0]
                == "paid"
            )
    finally:
        with psycopg.connect("") as conn:
            conn.execute(
                sql.SQL("ALTER TABLE bookings DROP CONSTRAINT {}").format(
                    sql.Identifier(constraint)
                )
            )
    with psycopg.connect("") as conn:
        assert cancel(conn, bid)[1] is not None


@pytest.mark.parametrize("race", ["cancel_cancel", "pay_cancel"])
def test_concurrent_cancellation(payment_booking, race):
    bid, _ = payment_booking
    if race == "cancel_cancel":
        with psycopg.connect("") as conn:
            pay(conn, bid, uuid4().hex)
    barrier = Barrier(2)

    def attempt(operation):
        try:
            with psycopg.connect("") as conn:
                conn.execute("SET statement_timeout='10s'")
                barrier.wait(timeout=10)
                return (
                    pay(conn, bid, uuid4().hex)
                    if operation == "pay"
                    else cancel(conn, bid)
                )
        except psycopg.errors.RaiseException:
            return "conflict"

    operations = ["pay" if race == "pay_cancel" else "cancel", "cancel"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        result = list(pool.map(attempt, operations))
    assert result[1][0] == "cancelled"
    if race == "cancel_cancel":
        assert result[0] == result[1]
    with psycopg.connect("") as conn:
        payments = conn.execute(
            "SELECT id FROM payments WHERE booking_id=%s", (bid,)
        ).fetchall()
        refunds = conn.execute(
            "SELECT r.id FROM refunds r JOIN payments p ON p.id=r.payment_id WHERE p.booking_id=%s",
            (bid,),
        ).fetchall()
        assert len(payments) == len(refunds)
        assert len(payments) == (0 if result[0] == "conflict" else 1)
        assert (
            conn.execute("SELECT status FROM bookings WHERE id=%s", (bid,)).fetchone()[
                0
            ]
            == "cancelled"
        )
        assert (
            conn.execute(
                "SELECT bool_or(active) FROM booking_items WHERE booking_id=%s", (bid,)
            ).fetchone()[0]
            is False
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM tickets t JOIN booking_items bi ON bi.id=t.booking_item_id WHERE bi.booking_id=%s AND t.status <> 'void'",
                (bid,),
            ).fetchone()[0]
            == 0
        )
