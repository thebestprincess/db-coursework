-- Dates: departure in UTC. A refunded/void ticket is not a current sale.
SELECT f.id AS flight_id, f.number, f.departure_at
FROM flights f
WHERE f.departure_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
  AND f.departure_at < ((CAST(:date_to AS date) + 1)::timestamp AT TIME ZONE 'UTC')
  AND NOT EXISTS (
      SELECT 1 FROM bookings b JOIN booking_items bi ON bi.booking_id = b.id
      JOIN tickets t ON t.booking_item_id = bi.id
      WHERE b.flight_id = f.id AND b.status = 'paid' AND t.status = 'valid'
  )
ORDER BY f.departure_at, f.id
