WITH selected_flights AS (
    SELECT id, departure_id, destination_id
    FROM flights
    WHERE departure_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
      AND departure_at < ((CAST(:date_to AS date) + 1)::timestamp AT TIME ZONE 'UTC')
), traffic AS (
    SELECT f.departure_id, f.destination_id, count(*) AS flight_count,
           sum(v.capacity)::bigint AS capacity, sum(v.reserved)::bigint AS reserved
    FROM selected_flights f
    JOIN v_flight_availability v ON v.flight_id = f.id
    GROUP BY f.departure_id, f.destination_id
), finance AS (
    SELECT f.departure_id, f.destination_id, sum(bs.net_amount) AS net_amount
    FROM selected_flights f
    JOIN v_booking_summary bs ON bs.flight_id = f.id
    GROUP BY f.departure_id, f.destination_id
), metrics AS (
    SELECT t.*, coalesce(fin.net_amount, 0) AS net_amount,
           round(100.0 * t.reserved / nullif(t.capacity, 0), 2) AS occupancy_percent
    FROM traffic t
    LEFT JOIN finance fin USING (departure_id, destination_id)
), ranked AS (
    SELECT *, rank() OVER (ORDER BY net_amount DESC) AS revenue_rank
    FROM metrics
)
SELECT origin.code AS origin, destination.code AS destination, r.flight_count, r.capacity, r.reserved,
       r.occupancy_percent, r.net_amount, r.revenue_rank
FROM ranked r
JOIN airports origin ON origin.id = r.departure_id
JOIN airports destination ON destination.id = r.destination_id
ORDER BY r.revenue_rank, origin.code, destination.code
