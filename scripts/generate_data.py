"""Deterministic coursework data. Run only against a separate, empty database."""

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
OPERATIONAL = (
    "flights",
    "flight_seats",
    "bookings",
    "booking_items",
    "payments",
    "tickets",
    "refunds",
)


def generate(conn, *, rows, seed, base_date):
    if rows < 1:
        raise ValueError("rows must be positive")
    rng = random.Random(seed)
    base = datetime.combine(base_date, datetime.min.time(), timezone.utc)
    with conn.transaction():
        # Prevent concurrent writes between the emptiness check and population.
        conn.execute("LOCK TABLE " + ", ".join(TABLES) + " IN SHARE ROW EXCLUSIVE MODE")
        if any(
            conn.execute(f"SELECT EXISTS(SELECT 1 FROM {table})").fetchone()[0]
            for table in TABLES
        ):
            raise ValueError(
                "БД должна быть пустой. Используйте отдельный Compose-проект."
            )

        def scalar(query, args=()):
            return conn.execute(query, args).fetchone()[0]

        airports = [
            scalar("INSERT INTO airports(code,city) VALUES (%s,%s) RETURNING id", pair)
            for pair in [
                ("SVO", "Москва"),
                ("LED", "Санкт-Петербург"),
                ("KZN", "Казань"),
                ("AER", "Сочи"),
            ]
        ]
        airline = scalar(
            "INSERT INTO airlines(name) VALUES ('Учебные авиалинии') RETURNING id"
        )
        aircraft = []
        for index in range(3):
            plane = scalar(
                "INSERT INTO aircraft(registration,airline_id) VALUES (%s,%s) RETURNING id",
                (f"TRAIN-{index + 1}", airline),
            )
            seats = [
                scalar(
                    "INSERT INTO seats(aircraft_id,number) VALUES (%s,%s) RETURNING id",
                    (plane, f"{row}{letter}"),
                )
                for row in range(1, 31)
                for letter in "ABCDEF"
            ]
            aircraft.append((plane, seats))
        customers = [
            scalar(
                "INSERT INTO customers(email) VALUES (%s) RETURNING id",
                (f"user{i}@example.test",),
            )
            for i in range(120)
        ]
        passengers = [
            scalar(
                "INSERT INTO passengers(full_name,document_number) VALUES (%s,%s) RETURNING id",
                (
                    f"{['Иван', 'Анна', 'Пётр', 'Мария'][i % 4]} {['Иванов', 'Петрова', 'Сидоров', 'Смирнова'][i % 4]} {i + 1}",
                    f"TEST-{i:06}",
                ),
            )
            for i in range(120)
        ]
        # Each aircraft has 180 seats; a regular flight contributes at least 200 operational rows.
        # Every tenth has no bookings (181 rows), so 181 is the guaranteed minimum.
        flights = max(2, math.ceil(rows / 181))
        for index in range(flights):
            plane, seats = aircraft[index % len(aircraft)]
            origin, destination = rng.sample(airports, 2)
            departure = base + timedelta(
                days=(index * 7) % 90 - 30, hours=6 + index % 16
            )
            duration = timedelta(hours=rng.choice([2, 3, 4]))
            # Business functions require a future flight. Build the valid process,
            # then restore fixed historical dates as an administrative seed step.
            flight = scalar(
                "INSERT INTO flights(number,aircraft_id,departure_id,destination_id,departure_at,arrival_at) VALUES (%s,%s,%s,%s,now()+interval '365 days',now()+interval '365 days 4 hours') RETURNING id",
                (f"ED{index + 1:06}", plane, origin, destination),
            )
            prices = [rng.randrange(30, 151) * 100 for _ in seats]
            with conn.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO flight_seats(flight_id,seat_id,aircraft_id,price) VALUES (%s,%s,%s,%s)",
                    [(flight, s, plane, p) for s, p in zip(seats, prices)],
                )
            if index % 10 != 0:
                for state in range(6):
                    person = (index * 6 + state) % len(passengers)
                    created = departure - timedelta(days=10, hours=state)
                    bid = scalar(
                        "SELECT booking_id FROM create_booking(%s,%s,%s,%s)",
                        (customers[person], flight, passengers[person], seats[state]),
                    )
                    conn.execute(
                        "UPDATE bookings SET created_at=%s WHERE id=%s", (created, bid)
                    )
                    # Historical flights have no unresolved unpaid reservations.
                    paid = state in (1, 3, 4) or (departure < base and state in (0, 5))
                    if paid:
                        pid = scalar(
                            "SELECT payment_id FROM pay_booking(%s,%s)",
                            (bid, f"seed-{seed}-{index}-{state}"),
                        )
                        conn.execute(
                            "UPDATE payments SET paid_at=%s WHERE id=%s",
                            (created + timedelta(minutes=15), pid),
                        )
                        conn.execute(
                            "UPDATE tickets SET issued_at=%s WHERE booking_item_id IN (SELECT id FROM booking_items WHERE booking_id=%s)",
                            (created + timedelta(minutes=15), bid),
                        )
                    if state in (2, 3):
                        refund = conn.execute(
                            "SELECT refund_id FROM cancel_booking(%s)", (bid,)
                        ).fetchone()[0]
                        if refund is not None:
                            conn.execute(
                                "UPDATE refunds SET created_at=%s WHERE id=%s",
                                (created + timedelta(days=2), refund),
                            )
            conn.execute(
                "UPDATE flights SET departure_at=%s,arrival_at=%s WHERE id=%s",
                (departure, departure + duration, flight),
            )
        # Also demonstrate a flight with no inventory at the interval boundary.
        conn.execute(
            "INSERT INTO flights(number,aircraft_id,departure_id,destination_id,departure_at,arrival_at) VALUES (%s,%s,%s,%s,%s,%s)",
            (
                "ED-EMPTY",
                aircraft[0][0],
                airports[0],
                airports[1],
                base,
                base + timedelta(hours=2),
            ),
        )
        conn.execute("REFRESH MATERIALIZED VIEW mv_daily_sales")
        counts = {table: scalar(f"SELECT count(*) FROM {table}") for table in TABLES}
        total = sum(counts[t] for t in OPERATIONAL)
        assert total >= rows
        return {
            "seed": seed,
            "base_date": str(base_date),
            "counts": counts,
            "operational_rows": total,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scale", choices=["demo", "performance"], default="demo")
    parser.add_argument(
        "--rows", type=int, help="Minimum operational rows; defaults: 1000 or 100000"
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--base-date", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    rows = (
        args.rows
        if args.rows is not None
        else (100000 if args.scale == "performance" else 1000)
    )
    try:
        with psycopg.connect("") as conn:
            result = generate(conn, rows=rows, seed=args.seed, base_date=args.base_date)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, psycopg.Error) as exc:
        parser.exit(
            1,
            f"Загрузка отменена: {exc if isinstance(exc, ValueError) else exc.sqlstate}\n",
        )


if __name__ == "__main__":
    main()
