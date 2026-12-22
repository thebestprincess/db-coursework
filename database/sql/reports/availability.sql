-- Dates: departure in UTC. Filter flights before aggregating their seats.
SELECT f.id AS flight_id, f.number, a.code AS origin, z.code AS destination,
       f.departure_at, count(fs.seat_id) - count(bi.id) AS free_seats,
       min(fs.price) FILTER (WHERE bi.id IS NULL) AS min_available_price
FROM flights f
JOIN airports a ON a.id = f.departure_id
JOIN airports z ON z.id = f.destination_id
JOIN flight_seats fs ON fs.flight_id = f.id
LEFT JOIN booking_items bi
  ON bi.flight_id = fs.flight_id AND bi.seat_id = fs.seat_id AND bi.active
WHERE f.departure_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
  AND f.departure_at < ((CAST(:date_to AS date) + 1)::timestamp AT TIME ZONE 'UTC')
  AND f.departure_at > now()
GROUP BY f.id, a.code, z.code
HAVING count(fs.seat_id) - count(bi.id) > 0
ORDER BY f.departure_at, f.id
