from datetime import date
import hashlib
import json
import os
import subprocess
import sys
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest

from scripts.generate_data import generate, TABLES


def test_generator_reproducible_and_non_destructive():
    hashes = []
    for _ in range(2):
        database = "test_generator_" + uuid4().hex
        with psycopg.connect("", autocommit=True) as admin:
            admin.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database))
            )
        try:
            subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                env={**os.environ, "PGDATABASE": database},
                check=True,
                capture_output=True,
                text=True,
            )
            with psycopg.connect("", dbname=database) as conn:
                result = generate(conn, rows=1000, seed=42, base_date=date(2027, 1, 1))
                assert result["operational_rows"] >= 1000
                assert {
                    r[0] for r in conn.execute("SELECT DISTINCT status FROM bookings")
                } == {"pending", "paid", "cancelled"}
                assert (
                    conn.execute(
                        "SELECT count(*) FROM bookings b JOIN flights f ON f.id=b.flight_id WHERE f.departure_at < '2027-01-01T00:00:00Z' AND b.status='pending'"
                    ).fetchone()[0]
                    == 0
                )
                assert (
                    conn.execute("SELECT count(*) FROM mv_daily_sales").fetchone()[0]
                    > 0
                )
                data = {
                    table: conn.execute(
                        f"SELECT * FROM {table} ORDER BY 1,2"
                    ).fetchall()
                    for table in TABLES
                }
                hashes.append(
                    hashlib.sha256(
                        json.dumps(data, default=str, sort_keys=True).encode()
                    ).hexdigest()
                )
                before = conn.execute("SELECT count(*) FROM bookings").fetchone()[0]
                with pytest.raises(ValueError, match="пустой"):
                    generate(conn, rows=1000, seed=42, base_date=date(2027, 1, 1))
                assert (
                    conn.execute("SELECT count(*) FROM bookings").fetchone()[0]
                    == before
                )
        finally:
            with psycopg.connect("", autocommit=True) as admin:
                admin.execute(
                    sql.SQL("DROP DATABASE {}").format(sql.Identifier(database))
                )
    assert hashes[0] == hashes[1]
