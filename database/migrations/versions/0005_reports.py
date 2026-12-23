"""Create booking and flight views and a daily sales summary"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
CREATE VIEW public.v_flight_availability AS
SELECT f.id AS flight_id, count(fs.seat_id) AS capacity,
       count(bi.id) AS reserved,
       count(fs.seat_id) - count(bi.id) AS free_seats,
       min(fs.price) FILTER (WHERE bi.id IS NULL) AS min_available_price
FROM public.flights f
LEFT JOIN public.flight_seats fs ON fs.flight_id = f.id
LEFT JOIN public.booking_items bi
  ON bi.flight_id = fs.flight_id
 AND bi.seat_id = fs.seat_id
 AND bi.active
GROUP BY f.id;

CREATE VIEW public.v_booking_summary AS
SELECT b.id AS booking_id, b.customer_id, b.flight_id, b.status, b.created_at,
       coalesce(items.item_count, 0) AS item_count,
       coalesce(items.total_amount, 0) AS total_amount,
       coalesce(p.amount, 0) AS paid_amount,
       coalesce(r.amount, 0) AS refunded_amount,
       coalesce(p.amount, 0) - coalesce(r.amount, 0) AS net_amount
FROM public.bookings b
LEFT JOIN (
    SELECT booking_id, count(*) AS item_count, sum(price) AS total_amount
    FROM public.booking_items
    GROUP BY booking_id
) items ON items.booking_id = b.id
LEFT JOIN public.payments p ON p.booking_id = b.id
LEFT JOIN public.refunds r ON r.payment_id = p.id;

CREATE MATERIALIZED VIEW public.mv_daily_sales AS
WITH events AS (
    SELECT (p.paid_at AT TIME ZONE 'UTC')::date AS event_date,
           f.departure_id, f.destination_id, p.amount AS paid_amount, 0::numeric AS refunded_amount
    FROM public.payments p
    JOIN public.bookings b ON b.id = p.booking_id
    JOIN public.flights f ON f.id = b.flight_id
    UNION ALL
    SELECT (r.created_at AT TIME ZONE 'UTC')::date,
           f.departure_id, f.destination_id, 0::numeric, r.amount
    FROM public.refunds r
    JOIN public.payments p ON p.id = r.payment_id
    JOIN public.bookings b ON b.id = p.booking_id
    JOIN public.flights f ON f.id = b.flight_id
)
SELECT event_date, departure_id, destination_id, sum(paid_amount) AS paid_amount,
       sum(refunded_amount) AS refunded_amount,
       sum(paid_amount - refunded_amount) AS net_amount
FROM events
GROUP BY event_date, departure_id, destination_id;
""")


def downgrade():
    op.execute("DROP MATERIALIZED VIEW public.mv_daily_sales")
    op.execute("DROP VIEW public.v_booking_summary")
    op.execute("DROP VIEW public.v_flight_availability")
