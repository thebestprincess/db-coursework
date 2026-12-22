from decimal import Decimal
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from tests.transactions.test_booking import module, reserve
from tests.transactions.test_payment import pay
from tests.transactions.test_cancellation import cancel


@pytest.fixture(scope="module")
def dataset():
    fixtures = []
    with psycopg.connect("") as conn:
        for index in range(3):
            fixtures.append(module.seed(conn, "REPORT-" + uuid4().hex[:12]))
        first, empty, pending = [f[0] for f in fixtures]
        for data, day in [
            (first, "2090-01-10"),
            (empty, "2090-01-20"),
            (pending, "2090-02-10"),
        ]:
            conn.execute(
                "UPDATE flights SET departure_at=%s::date + interval '12 hours', arrival_at=%s::date + interval '14 hours' WHERE id=%s",
                (day, day, data["flight_id"]),
            )
        conn.execute(
            "UPDATE flights SET departure_id=destination_id, destination_id=departure_id WHERE id=%s",
            (pending["flight_id"],),
        )
        for data, price in [(first, 100), (pending, 300)]:
            conn.execute(
                "UPDATE flight_seats SET price=%s WHERE flight_id=%s",
                (price, data["flight_id"]),
            )
        conn.execute(
            "UPDATE flight_seats SET price=200 WHERE flight_id=%s AND seat_id=%s",
            (first["flight_id"], fixtures[0][2][1]),
        )
        conn.execute(
            "UPDATE flight_seats SET price=400 WHERE flight_id=%s AND seat_id=%s",
            (pending["flight_id"], fixtures[2][2][1]),
        )
        paid_bid = reserve(conn, first)[0]
        paid_pid, _ = pay(conn, paid_bid, uuid4().hex)
        cancelled_bid = reserve(
            conn,
            {**first, "passenger_id": fixtures[0][1][1], "seat_id": fixtures[0][2][1]},
        )[0]
        cancelled_pid, _ = pay(conn, cancelled_bid, uuid4().hex)
        _, refund_id = cancel(conn, cancelled_bid)
        pending_bid = reserve(conn, pending)[0]
        conn.execute(
            "UPDATE payments SET paid_at='2090-01-05T12:00:00Z' WHERE id=%s",
            (paid_pid,),
        )
        conn.execute(
            "UPDATE payments SET paid_at='2090-01-06T12:00:00Z' WHERE id=%s",
            (cancelled_pid,),
        )
        conn.execute(
            "UPDATE refunds SET created_at='2090-02-02T12:00:00Z' WHERE id=%s",
            (refund_id,),
        )
        conn.execute("REFRESH MATERIALIZED VIEW mv_daily_sales")
    try:
        yield dict(
            first=first,
            empty=empty,
            pending=pending,
            paid_bid=paid_bid,
            cancelled_bid=cancelled_bid,
            pending_bid=pending_bid,
            cancelled_passenger=fixtures[0][1][1],
            refund_id=refund_id,
        )
    finally:
        # Remove only this fixture's data; audit remains as historical evidence.
        flight_ids = [f[0]["flight_id"] for f in fixtures]
        with psycopg.connect("") as conn:
            booking_ids = [
                r[0]
                for r in conn.execute(
                    "SELECT id FROM bookings WHERE flight_id=ANY(%s)", (flight_ids,)
                )
            ]
            conn.execute(
                "DELETE FROM refunds WHERE payment_id IN (SELECT id FROM payments WHERE booking_id=ANY(%s))",
                (booking_ids,),
            )
            conn.execute(
                "DELETE FROM payments WHERE booking_id=ANY(%s)", (booking_ids,)
            )
            conn.execute(
                "DELETE FROM tickets WHERE booking_item_id IN (SELECT id FROM booking_items WHERE booking_id=ANY(%s))",
                (booking_ids,),
            )
            conn.execute(
                "DELETE FROM booking_items WHERE booking_id=ANY(%s)", (booking_ids,)
            )
            conn.execute("DELETE FROM bookings WHERE id=ANY(%s)", (booking_ids,))
            conn.execute(
                "DELETE FROM flight_seats WHERE flight_id=ANY(%s)", (flight_ids,)
            )
            conn.execute("DELETE FROM flights WHERE id=ANY(%s)", (flight_ids,))
            conn.execute("REFRESH MATERIALIZED VIEW mv_daily_sales")


def report(client, name, **extra):
    params = dict(date_from="2090-01-01", date_to="2090-02-28", **extra)
    result = client.get("/reports/" + name, params=params)
    assert result.status_code == 200, result.text
    return result.json()["items"]


def test_availability_and_occupancy(payment_client, dataset):
    available = {r["flight_id"]: r for r in report(payment_client, "availability")}
    first = available[dataset["first"]["flight_id"]]
    assert first["free_seats"] == 1
    assert Decimal(first["min_available_price"]) == 200
    occupancy = {r["flight_id"]: r for r in report(payment_client, "occupancy")}
    assert occupancy[dataset["first"]["flight_id"]]["reserved"] == 1
    assert Decimal(occupancy[dataset["first"]["flight_id"]]["occupancy_percent"]) == 50
    assert occupancy[dataset["empty"]["flight_id"]]["reserved"] == 0
    assert occupancy[dataset["empty"]["flight_id"]]["capacity"] == 2


def test_passenger_history_and_unsold(payment_client, dataset):
    history = report(
        payment_client, "passenger-history", passenger_id=dataset["cancelled_passenger"]
    )
    assert len(history) == 1
    assert history[0]["booking_id"] == dataset["cancelled_bid"]
    assert history[0]["booking_status"] == "cancelled"
    assert history[0]["ticket_status"] == "void"
    assert Decimal(history[0]["price"]) == 200
    unsold = {r["flight_id"] for r in report(payment_client, "unsold-flights")}
    assert unsold == {dataset["empty"]["flight_id"], dataset["pending"]["flight_id"]}


def test_revenue_and_cancellations(payment_client, dataset):
    revenue = report(payment_client, "revenue-threshold", min_revenue=99)
    assert len(revenue) == 1
    assert Decimal(revenue[0]["paid_amount"]) == 300
    assert Decimal(revenue[0]["refunded_amount"]) == 200
    assert Decimal(revenue[0]["net_amount"]) == 100
    assert report(payment_client, "revenue-threshold", min_revenue=100) == []
    cancellations = {r["origin"]: r for r in report(payment_client, "cancellations")}
    assert cancellations["SVO"]["booking_count"] == 2
    assert cancellations["SVO"]["cancelled_count"] == 1
    assert Decimal(cancellations["SVO"]["cancellation_percent"]) == 50
    assert Decimal(cancellations["SVO"]["refunded_amount"]) == 200


def test_monthly_report_and_refresh(payment_client, dataset):
    rows = report(payment_client, "monthly-revenue")
    assert [r["month"] for r in rows] == ["2090-01-01", "2090-02-01"]
    assert [Decimal(r["net_amount"]) for r in rows] == [300, -200]
    assert [Decimal(r["cumulative_net_amount"]) for r in rows] == [300, 100]
    assert rows[0]["previous_net_amount"] is None
    assert Decimal(rows[1]["previous_net_amount"]) == 300
    assert Decimal(rows[1]["net_change"]) == -500
    # The cache changes only after REFRESH, not automatically after writes.
    with psycopg.connect("") as conn:
        conn.execute(
            "UPDATE refunds SET created_at='2090-03-02T12:00:00Z' WHERE id=%s",
            (dataset["refund_id"],),
        )
    try:
        assert report(payment_client, "monthly-revenue") == rows
        with psycopg.connect("") as conn:
            conn.execute("REFRESH MATERIALIZED VIEW mv_daily_sales")
        updated = report(payment_client, "monthly-revenue")
        assert Decimal(updated[1]["net_amount"]) == 0
        assert Decimal(updated[1]["cumulative_net_amount"]) == 300
    finally:
        with psycopg.connect("") as conn:
            conn.execute(
                "UPDATE refunds SET created_at='2090-02-02T12:00:00Z' WHERE id=%s",
                (dataset["refund_id"],),
            )
            conn.execute("REFRESH MATERIALIZED VIEW mv_daily_sales")


def test_ranking_and_pagination(payment_client, dataset):
    rows = report(payment_client, "route-ranking")
    assert len(rows) == 2
    assert [(r["origin"], r["revenue_rank"]) for r in rows] == [("SVO", 1), ("LED", 2)]
    assert rows[0]["flight_count"] == 2
    assert rows[0]["capacity"] == 4
    assert rows[0]["reserved"] == 1
    assert Decimal(rows[0]["occupancy_percent"]) == 25
    assert Decimal(rows[0]["net_amount"]) == 100
    assert Decimal(rows[1]["net_amount"]) == 0
    assert report(payment_client, "route-ranking", limit=1, offset=1) == rows[1:]


def test_empty_period_and_inclusive_boundary(payment_client, dataset):
    result = payment_client.get(
        "/reports/occupancy",
        params={"date_from": "2090-01-10", "date_to": "2090-01-10"},
    )
    assert result.status_code == 200
    assert [r["flight_id"] for r in result.json()["items"]] == [
        dataset["first"]["flight_id"]
    ]
    result = payment_client.get(
        "/reports/monthly-revenue",
        params={"date_from": "2091-01-01", "date_to": "2091-02-28"},
    )
    assert result.status_code == 200
    assert [Decimal(r["net_amount"]) for r in result.json()["items"]] == [0, 0]


def test_views_and_read_only_role(payment_client, dataset):
    assert all(r["available"] for r in payment_client.get("/reports").json())
    with payment_client.app.state.engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT total_amount, paid_amount, refunded_amount, net_amount FROM v_booking_summary WHERE booking_id=:id"
            ),
            {"id": dataset["cancelled_bid"]},
        ).one()
        assert tuple(row) == (200, 200, 200, 0)
    with pytest.raises(ProgrammingError):
        with payment_client.app.state.engine.begin() as conn:
            conn.execute(text("REFRESH MATERIALIZED VIEW mv_daily_sales"))
