from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from tests.transactions.test_booking import module, reserve


def pay(conn, bid, reference):
    return conn.execute("SELECT * FROM pay_booking(%s,%s)", (bid, reference)).fetchone()


def test_ticket_error_rolls_back_payment(payment_booking):
    bid, _ = payment_booking
    constraint = "test_payment_failure_" + uuid4().hex
    with psycopg.connect("") as conn:
        item_id = conn.execute(
            "SELECT id FROM booking_items WHERE booking_id=%s", (bid,)
        ).fetchone()[0]
        conn.execute(
            sql.SQL(
                "ALTER TABLE tickets ADD CONSTRAINT {} CHECK (booking_item_id <> {})"
            ).format(sql.Identifier(constraint), sql.Literal(item_id))
        )
    try:
        with pytest.raises(psycopg.errors.CheckViolation):
            with psycopg.connect("") as conn:
                pay(conn, bid, uuid4().hex)
        with psycopg.connect("") as conn:
            assert (
                conn.execute(
                    "SELECT count(*) FROM payments WHERE booking_id=%s", (bid,)
                ).fetchone()[0]
                == 0
            )
            assert (
                conn.execute(
                    "SELECT count(*) FROM tickets WHERE booking_item_id=%s", (item_id,)
                ).fetchone()[0]
                == 0
            )
            assert (
                conn.execute(
                    "SELECT status FROM bookings WHERE id=%s", (bid,)
                ).fetchone()[0]
                == "pending"
            )
    finally:
        with psycopg.connect("") as conn:
            conn.execute(
                sql.SQL("ALTER TABLE tickets DROP CONSTRAINT {}").format(
                    sql.Identifier(constraint)
                )
            )
    with psycopg.connect("") as conn:
        assert pay(conn, bid, uuid4().hex)[1]


@pytest.mark.parametrize("same_reference", [True, False])
def test_concurrent_payment(payment_booking, same_reference):
    bid, _ = payment_booking
    reference = uuid4().hex
    barrier = Barrier(2)

    def attempt(ref):
        try:
            with psycopg.connect("") as conn:
                conn.execute("SET statement_timeout='10s'")
                barrier.wait(timeout=10)
                return pay(conn, bid, ref)
        except psycopg.errors.RaiseException:
            return "conflict"

    refs = [reference, reference if same_reference else uuid4().hex]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, refs))
    if same_reference:
        assert results[0] == results[1]
        assert results[0] != "conflict"
    else:
        assert results.count("conflict") == 1
    with psycopg.connect("") as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM payments WHERE booking_id=%s", (bid,)
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM tickets t JOIN booking_items bi ON bi.id=t.booking_item_id WHERE bi.booking_id=%s",
                (bid,),
            ).fetchone()[0]
            == 1
        )


def test_reference_cannot_pay_another_booking(payment_booking):
    first, _ = payment_booking
    reference = uuid4().hex
    with psycopg.connect("") as conn:
        payload, _, _ = module.seed(conn, "REF-" + uuid4().hex[:12])
        second = reserve(conn, payload)[0]
        pay(conn, first, reference)
    with pytest.raises(psycopg.errors.UniqueViolation):
        with psycopg.connect("") as conn:
            pay(conn, second, reference)
    with psycopg.connect("") as conn:
        assert (
            conn.execute(
                "SELECT status FROM bookings WHERE id=%s", (second,)
            ).fetchone()[0]
            == "pending"
        )
