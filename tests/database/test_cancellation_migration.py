import os
import subprocess
import sys
from uuid import uuid4

import psycopg
from psycopg import sql
from tests.transactions.test_booking import module, reserve
from tests.transactions.test_payment import pay


def test_cancellation_migration_preserves_paid_booking():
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

        migrate("0002")
        with psycopg.connect("", dbname=database) as conn:
            payload, _, _ = module.seed(conn, "MIGRATION-CANCEL")
            bid = reserve(conn, payload)[0]
            payment_id, tickets = pay(conn, bid, "migration-payment")
            old_ticket = conn.execute(
                "SELECT id, booking_item_id, issued_at FROM tickets WHERE id=%s",
                (tickets[0],),
            ).fetchone()
        migrate("0003")
        with psycopg.connect("", dbname=database) as conn:
            assert (
                conn.execute(
                    "SELECT id, booking_item_id, issued_at FROM tickets WHERE id=%s",
                    (tickets[0],),
                ).fetchone()
                == old_ticket
            )
            assert (
                conn.execute(
                    "SELECT status FROM tickets WHERE id=%s", (tickets[0],)
                ).fetchone()[0]
                == "valid"
            )
            assert (
                conn.execute(
                    "SELECT status FROM bookings WHERE id=%s", (bid,)
                ).fetchone()[0]
                == "paid"
            )
            assert (
                conn.execute(
                    "SELECT amount FROM payments WHERE id=%s", (payment_id,)
                ).fetchone()[0]
                == 5000
            )
            assert conn.execute("SELECT count(*) FROM refunds").fetchone()[0] == 0
            assert (
                conn.execute("SELECT * FROM cancel_booking(%s)", (bid,)).fetchone()[1]
                is not None
            )
    finally:
        with psycopg.connect("", autocommit=True) as admin:
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(database)))
