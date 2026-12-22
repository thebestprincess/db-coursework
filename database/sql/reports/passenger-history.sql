-- Dates: departure in UTC. Show cancelled bookings and void tickets as history.
SELECT b.id AS booking_id, f.id AS flight_id, f.number,
       a.code AS origin, z.code AS destination, f.departure_at,
       b.status AS booking_status, s.number AS seat_number, bi.price,
       t.id AS ticket_id, t.status AS ticket_status
FROM booking_items bi
JOIN bookings b ON b.id = bi.booking_id
JOIN flights f ON f.id = b.flight_id
JOIN airports a ON a.id = f.departure_id
JOIN airports z ON z.id = f.destination_id
JOIN seats s ON s.id = bi.seat_id
LEFT JOIN tickets t ON t.booking_item_id = bi.id
WHERE bi.passenger_id = :passenger_id
  AND f.departure_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
  AND f.departure_at < ((CAST(:date_to AS date) + 1)::timestamp AT TIME ZONE 'UTC')
ORDER BY f.departure_at, b.id, bi.id
