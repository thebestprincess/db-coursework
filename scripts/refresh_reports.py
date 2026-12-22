"""Refresh cached daily payments/refunds using the database owner connection."""

import psycopg


def refresh(conn):
    # Regular REFRESH blocks reads of this MV while it is rebuilding.
    conn.execute("REFRESH MATERIALIZED VIEW public.mv_daily_sales")


if __name__ == "__main__":
    with psycopg.connect("") as connection:
        refresh(connection)
    print("mv_daily_sales refreshed")
