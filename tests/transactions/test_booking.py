from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
from scripts import seed_demo as module

import psycopg
import pytest


def reserve(conn, p):
    return conn.execute(
        "SELECT * FROM create_booking(%s,%s,%s,%s)",
        tuple(p[k] for k in ("customer_id", "flight_id", "passenger_id", "seat_id")),
    ).fetchone()


@pytest.fixture
def example():
    with psycopg.connect("") as conn:
        return module.seed(conn, "TEST-" + uuid4().hex[:12])


def test_rollback(example):
    payload, _, _ = example
    with psycopg.connect("") as conn:
        before = conn.execute(
            "SELECT count(*) FROM bookings WHERE flight_id=%s", (payload["flight_id"],)
        ).fetchone()
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            with conn.transaction():
                reserve(conn, {**payload, "passenger_id": -1})
        assert (
            conn.execute(
                "SELECT count(*) FROM bookings WHERE flight_id=%s",
                (payload["flight_id"],),
            ).fetchone()
            == before
        )
        assert reserve(conn, payload)[1] == "pending"


def test_last_seat_concurrent(example):
    payload, passengers, _ = example
    barrier = Barrier(2)

    def attempt(passenger):
        try:
            with psycopg.connect("") as conn:
                conn.execute("SET statement_timeout = '10s'")
                barrier.wait(timeout=10)
                reserve(conn, {**payload, "passenger_id": passenger})
            return "created"
        except psycopg.errors.UniqueViolation:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, passengers))
    assert sorted(results) == ["conflict", "created"]
    with psycopg.connect("") as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM booking_items WHERE flight_id=%s AND active",
                (payload["flight_id"],),
            ).fetchone()[0]
            == 1
        )
