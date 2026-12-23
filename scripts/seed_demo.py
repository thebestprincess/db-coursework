import psycopg
import json

def seed(conn, prefix="DEMO"):
    """small fixture"""

    def scalar(query, params):
        return conn.execute(query, params).fetchone()[0]

    departure = scalar(
        """
        INSERT INTO airports(code, city) 
        VALUES ('SVO','Москва') 
        ON CONFLICT(code) DO 
        UPDATE SET city=EXCLUDED.city 
        RETURNING id
        """,
        (),
    )

    destination = scalar(
        """
        INSERT INTO airports(code, city) 
        VALUES ('LED','Санкт-Петербург') 
        ON CONFLICT(code) DO 
        UPDATE SET city=EXCLUDED.city 
        RETURNING id
        """,
        (),
    )

    airline = scalar(
        """
        INSERT INTO airlines(name) 
        VALUES (%s) 
        ON CONFLICT(name) DO 
        UPDATE SET name=EXCLUDED.name 
        RETURNING id
        """,
        (prefix,),
    )

    plane = scalar(
        """
        INSERT INTO aircraft(registration,airline_id) 
        VALUES (%s,%s) 
        ON CONFLICT(registration) DO 
        UPDATE SET registration=EXCLUDED.registration 
        RETURNING id
        """,
        (prefix, airline),
    )

    flight = conn.execute("SELECT id FROM flights WHERE number=%s", (prefix,)).fetchone()
    if flight:
        flight = flight[0]
    else:
        flight = scalar(
            """
            INSERT INTO flights(number, aircraft_id, departure_id, destination_id, departure_at, arrival_at) 
            VALUES (%s, %s, %s, %s, now() + interval '30 days', now() + interval '30 days 2 hours') 
            RETURNING id
            """,
            (prefix, plane, departure, destination),
        )

    seat_ids = []

    for number in ("1A", "1B"):
        seat = scalar(
            """
            INSERT INTO seats(aircraft_id,number) 
            VALUES (%s,%s) 
            ON CONFLICT(aircraft_id,number) DO 
            UPDATE SET number=EXCLUDED.number 
            RETURNING id
            """,
            (plane, number),
        )

        conn.execute(
            """
            INSERT INTO flight_seats (flight_id, seat_id, price)
            VALUES (%s, %s, 5000)
            ON CONFLICT DO NOTHING
            """, 
            (flight, seat)
        )

        seat_ids.append(seat)

    customer = scalar(
        """
        INSERT INTO customers(email) 
        VALUES (%s) 
        ON CONFLICT(email) DO 
        UPDATE SET email=EXCLUDED.email 
        RETURNING id
        """,
        (prefix + "@example.test",),
    )

    passengers = [
        scalar(
            """
            INSERT INTO passengers(full_name,document_number) 
            VALUES (%s,%s) 
            ON CONFLICT(document_number) DO 
            UPDATE SET full_name=EXCLUDED.full_name 
            RETURNING id
            """,
            ("Тестовый пассажир " + str(i), prefix + str(i)),
        )
        for i in range(2)
    ]

    return (
        dict(
            customer_id=customer,
            flight_id=flight,
            passenger_id=passengers[0],
            seat_id=seat_ids[0],
        ),
        passengers,
        seat_ids,
    )


if __name__ == "__main__":
    with psycopg.connect("") as conn:
        payload, _, _ = seed(conn)

    print("POST /bookings:")
    print(json.dumps(payload))
