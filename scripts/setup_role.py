import os
import psycopg
from psycopg import sql

# Owner is used only for migrations/seeding; business tables have no direct API writes.
with psycopg.connect("") as conn:
    if not conn.execute(
        "SELECT 1 FROM pg_roles WHERE rolname = 'flight_app'"
    ).fetchone():
        conn.execute("CREATE ROLE flight_app LOGIN")
    conn.execute(
        sql.SQL("ALTER ROLE flight_app PASSWORD {}").format(
            sql.Literal(os.environ["APP_DB_PASSWORD"])
        )
    )
    conn.execute("GRANT USAGE ON SCHEMA public TO flight_app")
    conn.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON airports, airlines, aircraft, seats, flights, flight_seats, customers, passengers TO flight_app"
    )
    conn.execute("GRANT SELECT ON bookings, booking_items TO flight_app")
    # Reports need read-only access to financial data and prepared views.
    for relation in (
        "payments",
        "tickets",
        "refunds",
        "v_flight_availability",
        "v_booking_summary",
        "mv_daily_sales",
    ):
        if (
            conn.execute("SELECT to_regclass(%s)", ("public." + relation,)).fetchone()[
                0
            ]
            is not None
        ):
            conn.execute(
                sql.SQL("GRANT SELECT ON {} TO flight_app").format(
                    sql.Identifier("public", relation)
                )
            )
    for table in (
        "airports",
        "airlines",
        "aircraft",
        "seats",
        "flights",
        "customers",
        "passengers",
    ):
        conn.execute(
            sql.SQL("GRANT USAGE ON SEQUENCE {} TO flight_app").format(
                sql.Identifier(table + "_id_seq")
            )
        )
    for signature in (
        "public.create_booking(bigint,bigint,bigint,bigint)",
        "public.pay_booking(bigint,text)",
        "public.cancel_booking(bigint)",
    ):
        if (
            conn.execute("SELECT to_regprocedure(%s)", (signature,)).fetchone()[0]
            is not None
        ):
            # Signatures come only from this fixed source-code list.
            conn.execute(
                sql.SQL("GRANT EXECUTE ON FUNCTION " + signature + " TO flight_app")
            )
