from sqlalchemy import text

def listing(conn, flight_id, available, limit, offset):
    params = dict(id=flight_id, available=available, limit=limit, offset=offset)
    base = """
        SELECT fs.seat_id, s.number, fs.price,
        NOT EXISTS (
            SELECT 1 
            FROM booking_items bi 
            WHERE bi.flight_id=fs.flight_id AND bi.seat_id=fs.seat_id AND bi.active
        ) AS available
        FROM flight_seats fs 
        JOIN seats s ON s.id=fs.seat_id 
        WHERE fs.flight_id=:id
        """
    filtered = (
        " FROM ("
        + base
        + ") AS inventory "
        + "WHERE (CAST(:available AS boolean) IS NULL OR available=:available)"
    )
    total = conn.execute(text("SELECT count(*)" + filtered), params).scalar_one()
    rows = (
        conn.execute(
            text(
                "SELECT *"
                + filtered
                + " ORDER BY number, seat_id LIMIT :limit OFFSET :offset"
            ),
            params,
        )
        .mappings()
        .all()
    )
    return dict(items=rows, total=total, limit=limit, offset=offset)


def insert(conn, flight_id, seat_id, price):
    return (
        conn.execute(
            text(
                """
                INSERT INTO flight_seats(flight_id, seat_id, aircraft_id, price)
                SELECT id, :seat_id, aircraft_id, :price 
                FROM flights 
                WHERE id=:id 
                RETURNING *
                """
            ),
            dict(id=flight_id, seat_id=seat_id, price=price),
        )
        .mappings()
        .first()
    )


def update(conn, flight_id, seat_id, price):
    return (
        conn.execute(
            text(
                """
                UPDATE flight_seats 
                SET price=:price 
                WHERE flight_id=:id AND seat_id=:seat_id 
                RETURNING *
                """
            ),
            dict(id=flight_id, seat_id=seat_id, price=price),
        )
        .mappings()
        .first()
    )


def delete(conn, flight_id, seat_id):
    return conn.execute(
        text(
            """
            DELETE FROM flight_seats 
            WHERE flight_id=:id AND seat_id=:seat_id 
            RETURNING seat_id
            """
        ),
        dict(id=flight_id, seat_id=seat_id),
    ).first()
