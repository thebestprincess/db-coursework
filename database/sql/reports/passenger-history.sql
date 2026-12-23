SELECT
    b.id AS booking_id,
    f.id AS flight_id,
    f.number,
    origin.code AS origin,
    destination.code AS destination,
    f.departure_at,
    b.status AS booking_status,
    s.number AS seat_number,
    b.price,
    t.id AS ticket_id,
    t.status AS ticket_status
FROM bookings b
JOIN flights f ON f.id = b.flight_id
JOIN airports origin ON origin.id = f.departure_id
JOIN airports destination ON destination.id = f.destination_id
JOIN seats s ON s.id = b.seat_id
LEFT JOIN tickets t ON t.booking_id = b.id
WHERE b.passenger_id = :passenger_id
    AND f.departure_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
    AND f.departure_at < ((CAST(:date_to AS date) + 1)::timestamp AT TIME ZONE 'UTC')
ORDER BY f.departure_at, b.id
