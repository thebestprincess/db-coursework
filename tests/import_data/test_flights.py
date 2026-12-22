import csv
from uuid import uuid4

import psycopg
import pytest

from scripts.import_flights import COLUMNS, ImportFailure, import_flights


def row_for(conn, bid):
    row = conn.execute(
        "SELECT f.aircraft_id, f.departure_id, f.destination_id FROM flights f JOIN bookings b ON b.flight_id=f.id WHERE b.id=%s",
        (bid,),
    ).fetchone()
    return dict(
        number="CSV-" + uuid4().hex[:12],
        aircraft_id=row[0],
        departure_id=row[1],
        destination_id=row[2],
        departure_at="2030-01-01T10:00:00+03:00",
        arrival_at="2030-01-01T12:00:00+03:00",
    )


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_valid_import_and_database_duplicate(tmp_path, payment_booking):
    with psycopg.connect("") as conn:
        first = row_for(conn, payment_booking[0])
        second = {**first, "number": "CSV-" + uuid4().hex[:12]}
        path = write_csv(tmp_path / "flights.csv", [first, second])
        assert import_flights(conn, path) == {"imported": 2}
        assert (
            conn.execute(
                "SELECT count(*) FROM flights WHERE number=ANY(%s)",
                ([first["number"], second["number"]],),
            ).fetchone()[0]
            == 2
        )
        with pytest.raises(ImportFailure) as error:
            import_flights(conn, path)
        assert error.value.errors[0]["line"] == 2


@pytest.mark.parametrize("invalid", ["date", "foreign_key", "duplicate", "existing"])
def test_atomic_failed_import(tmp_path, payment_booking, invalid):
    with psycopg.connect("") as conn:
        first = row_for(conn, payment_booking[0])
        second = {**first, "number": "CSV-" + uuid4().hex[:12]}
        if invalid == "date":
            second["arrival_at"] = "bad-date"
        elif invalid == "foreign_key":
            second["aircraft_id"] = 9223372036854775807
        elif invalid == "duplicate":
            second = first.copy()
        else:
            import_flights(conn, write_csv(tmp_path / "existing.csv", [second]))
        with pytest.raises(ImportFailure) as error:
            import_flights(conn, write_csv(tmp_path / "bad.csv", [first, second]))
        assert error.value.errors[0]["line"] == 3
        assert (
            conn.execute(
                "SELECT count(*) FROM flights WHERE number=%s", (first["number"],)
            ).fetchone()[0]
            == 0
        )


def test_bad_header_and_empty_file(tmp_path):
    with psycopg.connect("") as conn:
        path = tmp_path / "bad.csv"
        path.write_text("unexpected\nvalue\n")
        with pytest.raises(ImportFailure):
            import_flights(conn, path)
        write_csv(path, [])
        with pytest.raises(ImportFailure):
            import_flights(conn, path)
