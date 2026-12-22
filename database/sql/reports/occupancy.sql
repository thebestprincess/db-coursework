-- Dates: departure in UTC. Unpaid active reservations occupy seats too.
SELECT f.id AS flight_id, f.number, v.capacity, v.reserved, v.free_seats,
       round(100.0 * v.reserved / nullif(v.capacity, 0), 2) AS occupancy_percent
FROM flights f JOIN v_flight_availability v ON v.flight_id = f.id
WHERE f.departure_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
  AND f.departure_at < ((CAST(:date_to AS date) + 1)::timestamp AT TIME ZONE 'UTC')
ORDER BY f.departure_at, f.id
