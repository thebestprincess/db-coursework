WITH available_flights AS (
    SELECT
        f.id AS flight_id,
        f.number,
        f.departure_id,
        f.destination_id,
        f.departure_at,
        count(*) AS free_seats,
        min(fs.price) AS min_available_price
    FROM flights f
    JOIN flight_seats fs ON fs.flight_id = f.id
    WHERE f.departure_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
        AND f.departure_at < ((CAST(:date_to AS date) + 1)::timestamp AT TIME ZONE 'UTC')
        AND f.departure_at > now()
        AND NOT EXISTS (
            SELECT 1
            FROM bookings b
            WHERE b.flight_id = fs.flight_id
            AND b.seat_id = fs.seat_id
            AND b.status IN ('pending', 'paid')
        )
        GROUP BY f.id
)
SELECT
    f.flight_id,
    f.number,
    origin.code AS origin,
    destination.code AS destination,
    f.departure_at,
    f.free_seats,
    f.min_available_price
FROM available_flights f
JOIN airports origin ON origin.id = f.departure_id
JOIN airports destination ON destination.id = f.destination_id
ORDER BY f.departure_at, f.flight_id
