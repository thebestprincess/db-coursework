from sqlalchemy import text

def create(conn, data):
    return (
        conn.execute(
            text(
                "SELECT * FROM public.create_booking(:customer_id, :flight_id, :passenger_id, :seat_id)"
            ),
            data,
        )
        .mappings()
        .one()
    )

def pay(conn, booking_id, reference):
    return (
        conn.execute(
            text(
                "SELECT * FROM public.pay_booking(CAST(:id AS bigint), CAST(:reference AS text))"
            ),
            {"id": booking_id, "reference": reference},
        )
        .mappings()
        .one()
    )

def cancel(conn, booking_id):
    return (
        conn.execute(
            text("SELECT * FROM public.cancel_booking(CAST(:id AS bigint))"),
            {"id": booking_id},
        )
        .mappings()
        .one()
    )

def exists(conn, booking_id):
    return conn.execute(
        text("SELECT id FROM bookings WHERE id=:id"), {"id": booking_id}
    ).first()

def detail(conn, booking_id):
    row = (
        conn.execute(
            text("""
                SELECT
                    b.*,
                    COALESCE((
                        SELECT sum(price)
                        FROM booking_items
                        WHERE booking_id=b.id
                    ), 0) AS total_amount
                FROM bookings b WHERE b.id=:id"""),
            {"id": booking_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    return {
        **row,
        "items": conn.execute(
            text(
                "SELECT id, passenger_id, seat_id, price, active FROM booking_items WHERE booking_id=:id ORDER BY id"
            ),
            {"id": booking_id},
        )
        .mappings()
        .all(),
    }

def listing(conn, customer_id, flight_id, status, limit, offset, direction):
    clauses, params = [], {"limit": limit, "offset": offset}
    for field, value in {
        "customer_id": customer_id,
        "flight_id": flight_id,
        "status": status,
    }.items():
        if value is not None:
            clauses.append(f"b.{field}=:{field}")
            params[field] = value
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    assert direction in ("asc", "desc")
    count = conn.execute(
        text("SELECT count(*) FROM bookings b" + where), params
    ).scalar_one()
    rows = (
        conn.execute(
            text(
                """
                SELECT
                    b.*,
                    COALESCE((SELECT sum(price) FROM booking_items WHERE booking_id=b.id), 0) AS total_amount
                FROM bookings b
                """
                + where
                + f" ORDER BY b.created_at {direction}, b.id {direction} LIMIT :limit OFFSET :offset"
            ),
            params,
        )
        .mappings()
        .all()
    )
    return dict(items=rows, total=count, limit=limit, offset=offset)
