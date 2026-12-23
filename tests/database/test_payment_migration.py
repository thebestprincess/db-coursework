"""Apply both revisions to a private database, preserving a pre-existing booking."""

import os
import subprocess
import sys
from uuid import uuid4

import psycopg
from psycopg import sql
from tests.transactions.test_booking import module, reserve


def test_payment_migration_preserves_booking():
    database = "test_migration_" + uuid4().hex
    with psycopg.connect("", autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
    try:
        env = {**os.environ, "PGDATABASE": database}

        def migrate(revision):
            subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", revision],
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )

        migrate("0001")
        with psycopg.connect("", dbname=database) as conn:
            payload, _, _ = module.seed(conn, "MIGRATION")
            bid = reserve(conn, payload)[0]
            before = conn.execute(
                "SELECT passenger_id, seat_id, price FROM bookings WHERE id=%s", (bid,)
            ).fetchall()
        migrate("head")
        with psycopg.connect("", dbname=database) as conn:
            assert (
                conn.execute(
                    "SELECT passenger_id, seat_id, price FROM bookings WHERE id=%s", (bid,)
                ).fetchall()
                == before
            )
            assert (
                conn.execute(
                    "SELECT status FROM bookings WHERE id=%s", (bid,)
                ).fetchone()[0]
                == "pending"
            )
            assert conn.execute(
                "SELECT * FROM pay_booking(%s,%s)", (bid, "migration-payment")
            ).fetchone()[1]
    finally:
        with psycopg.connect("", autocommit=True) as admin:
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(database)))
