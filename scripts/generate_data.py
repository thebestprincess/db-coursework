"""Generate test data in a separate empty database"""

import argparse
from datetime import date, datetime, timedelta, timezone
import json
import math
import random

import psycopg

TABLES = (
    "airports",
    "airlines",
    "aircraft",
    "seats",
    "flights",
    "flight_seats",
    "customers",
    "passengers",
    "bookings",
    "booking_items",
    "payments",
    "tickets",
    "refunds",
)
OPERATIONAL = ("flights", "flight_seats", "bookings", "booking_items", "payments", "tickets", "refunds")
SEAT_ROWS = 30
SEAT_LETTERS = "ABCDEF"
DAYS_BEFORE_BASE = 30
SCHEDULE_DAYS = 90
FLIGHT_INTERVAL_DAYS = 7
PEOPLE_COUNT = 120
EMPTY_FLIGHT_INTERVAL = 10
BOOKING_STATES = ("pending", "paid", "cancelled", "refunded", "paid", "pending")


def create_reference_data(conn):
    def scalar(query, args=()):
        return conn.execute(query, args).fetchone()[0]

    airport_ids = [
        scalar("INSERT INTO airports (code, city) VALUES (%s, %s) RETURNING id", pair)
        for pair in [("SVO", "Москва"), ("LED", "Санкт-Петербург"), ("KZN", "Казань"), ("AER", "Сочи")]
    ]
    airline_id = scalar("INSERT INTO airlines (name) VALUES ('Учебные авиалинии') RETURNING id")
    aircraft = []
    for aircraft_index in range(3):
        aircraft_id = scalar(
            "INSERT INTO aircraft (registration, airline_id) VALUES (%s, %s) RETURNING id",
            (f"TRAIN-{aircraft_index + 1}", airline_id),
        )
        seat_ids = [
            scalar("INSERT INTO seats (aircraft_id, number) VALUES (%s, %s) RETURNING id", (aircraft_id, f"{row}{letter}"))
            for row in range(1, SEAT_ROWS + 1)
            for letter in SEAT_LETTERS
        ]
        aircraft.append((aircraft_id, seat_ids))
    customer_ids = [
        scalar("INSERT INTO customers (email) VALUES (%s) RETURNING id", (f"user{i}@example.test",))
        for i in range(PEOPLE_COUNT)
    ]
    names = ("Иван Иванов", "Анна Петрова", "Пётр Сидоров", "Мария Смирнова")
    passenger_ids = [
        scalar(
            "INSERT INTO passengers (full_name, document_number) VALUES (%s, %s) RETURNING id",
            (f"{names[i % len(names)]} {i + 1}", f"TEST-{i:06}"),
        )
        for i in range(PEOPLE_COUNT)
    ]
    return airport_ids, aircraft, list(zip(customer_ids, passenger_ids))


def create_future_flight(conn, number, aircraft_id, departure_id, destination_id, seat_ids, rng):
    insert_flight = """
        INSERT INTO flights (number, aircraft_id, departure_id, destination_id, departure_at, arrival_at)
        VALUES (%s, %s, %s, %s, now() + interval '365 days', now() + interval '365 days 4 hours')
        RETURNING id
    """
    values = (number, aircraft_id, departure_id, destination_id)
    flight_id = conn.execute(insert_flight, values).fetchone()[0]
    prices = [rng.randrange(30, 151) * 100 for _ in seat_ids]
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO flight_seats (flight_id, seat_id, aircraft_id, price) VALUES (%s, %s, %s, %s)",
            [(flight_id, seat_id, aircraft_id, price) for seat_id, price in zip(seat_ids, prices)],
        )
    return flight_id


def create_booking(conn, flight_id, seat_id, person, created_at, state, payment_reference):
    customer_id, passenger_id = person
    booking_id = conn.execute(
        "SELECT booking_id FROM create_booking(%s, %s, %s, %s)",
        (customer_id, flight_id, passenger_id, seat_id),
    ).fetchone()[0]
    conn.execute("UPDATE bookings SET created_at = %s WHERE id = %s", (created_at, booking_id))
    if state in ("paid", "refunded"):
        paid_at = created_at + timedelta(minutes=15)
        payment_id = conn.execute(
            "SELECT payment_id FROM pay_booking(%s, %s)",
            (booking_id, payment_reference),
        ).fetchone()[0]
        conn.execute("UPDATE payments SET paid_at = %s WHERE id = %s", (paid_at, payment_id))
        update_tickets = """
            UPDATE tickets
            SET issued_at = %s
            WHERE booking_item_id IN (SELECT id FROM booking_items WHERE booking_id = %s)
        """
        conn.execute(update_tickets, (paid_at, booking_id))
    if state in ("cancelled", "refunded"):
        refund_id = conn.execute("SELECT refund_id FROM cancel_booking(%s)", (booking_id,)).fetchone()[0]
        if refund_id is not None:
            conn.execute("UPDATE refunds SET created_at = %s WHERE id = %s", (created_at + timedelta(days=2), refund_id))


def generate(conn, *, rows, seed, base_date):
    if rows < 1:
        raise ValueError("Количество строк должно быть положительным")
    rng = random.Random(seed)
    base = datetime.combine(base_date, datetime.min.time(), timezone.utc)
    with conn.transaction():
        tables = ", ".join(TABLES)
        conn.execute(f"LOCK TABLE {tables} IN SHARE ROW EXCLUSIVE MODE")
        for table in TABLES:
            if conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                raise ValueError(f"Таблица {table} должна быть пустой")

        airport_ids, aircraft, people = create_reference_data(conn)
        rows_per_flight = 1 + SEAT_ROWS * len(SEAT_LETTERS)
        flight_count = max(2, math.ceil(rows / rows_per_flight))
        for flight_index in range(flight_count):
            aircraft_id, seat_ids = aircraft[flight_index % len(aircraft)]
            departure_id, destination_id = rng.sample(airport_ids, 2)
            day = (flight_index * FLIGHT_INTERVAL_DAYS) % SCHEDULE_DAYS - DAYS_BEFORE_BASE
            departure = base + timedelta(days=day, hours=6 + flight_index % 16)
            duration = timedelta(hours=rng.choice([2, 3, 4]))
            number = f"ED{flight_index + 1:06}"
            flight_id = create_future_flight(conn, number, aircraft_id, departure_id, destination_id, seat_ids, rng)
            if flight_index % EMPTY_FLIGHT_INTERVAL != 0:
                first_person = flight_index * len(BOOKING_STATES)
                for seat_index, state in enumerate(BOOKING_STATES):
                    person = people[(first_person + seat_index) % len(people)]
                    created_at = departure - timedelta(days=10, hours=seat_index)
                    if state == "pending" and departure < base:
                        state = "paid"
                    reference = f"seed-{seed}-{flight_index}-{seat_index}"
                    create_booking(conn, flight_id, seat_ids[seat_index], person, created_at, state, reference)

            conn.execute(
                "UPDATE flights SET departure_at = %s, arrival_at = %s WHERE id = %s",
                (departure, departure + duration, flight_id),
            )
        insert_empty_flight = """
            INSERT INTO flights (number, aircraft_id, departure_id, destination_id, departure_at, arrival_at)
            VALUES (%s, %s, %s, %s, %s, %s)
        """
        values = ("ED-EMPTY", aircraft[0][0], airport_ids[0], airport_ids[1], base, base + timedelta(hours=2))
        conn.execute(insert_empty_flight, values)
        conn.execute("REFRESH MATERIALIZED VIEW public.mv_daily_sales")
        counts = {table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in TABLES}
        total = sum(counts[table] for table in OPERATIONAL)
        assert total >= rows
        return {"seed": seed, "base_date": str(base_date), "counts": counts, "operational_rows": total}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scale", choices=["demo", "performance"], default="demo")
    parser.add_argument("--rows", type=int, help="Минимальное число строк в рабочих таблицах")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--base-date", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    rows = args.rows
    if rows is None:
        rows = 100000 if args.scale == "performance" else 1000
    try:
        with psycopg.connect("") as conn:
            result = generate(conn, rows=rows, seed=args.seed, base_date=args.base_date)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except ValueError as exc:
        parser.exit(1, f"Генерация отменена: {exc}\n")
    except psycopg.Error as exc:
        reason = f"Ошибка базы данных (SQLSTATE {exc.sqlstate})" if exc.sqlstate else "Ошибка базы данных"
        if isinstance(exc, psycopg.OperationalError) and not exc.sqlstate:
            reason = "Проверьте подключение к базе данных"
        parser.exit(1, f"Генерация отменена: {reason}\n")


if __name__ == "__main__":
    main()
