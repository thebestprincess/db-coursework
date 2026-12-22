-- Dates: departure in UTC. Only future flights with free seats.
SELECT f.id AS flight_id, f.number, a.code AS origin, z.code AS destination,
       f.departure_at, v.free_seats, v.min_available_price
FROM flights f
JOIN airports a ON a.id = f.departure_id
JOIN airports z ON z.id = f.destination_id
JOIN v_flight_availability v ON v.flight_id = f.id
WHERE f.departure_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
  AND f.departure_at < ((CAST(:date_to AS date) + 1)::timestamp AT TIME ZONE 'UTC')
  AND f.departure_at > now() AND v.free_seats > 0
ORDER BY f.departure_at, f.id
