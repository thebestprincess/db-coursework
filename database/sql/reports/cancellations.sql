-- Dates: departure cohort. Ratio counts bookings, not passengers/tickets.
SELECT a.code AS origin, z.code AS destination,
       count(bs.booking_id) AS booking_count,
       count(bs.booking_id) FILTER (WHERE bs.status = 'cancelled') AS cancelled_count,
       round(100.0 * count(bs.booking_id) FILTER (WHERE bs.status = 'cancelled')
             / nullif(count(bs.booking_id), 0), 2) AS cancellation_percent,
       coalesce(sum(bs.refunded_amount), 0) AS refunded_amount
FROM flights f JOIN airports a ON a.id = f.departure_id
JOIN airports z ON z.id = f.destination_id
LEFT JOIN v_booking_summary bs ON bs.flight_id = f.id
WHERE f.departure_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
  AND f.departure_at < ((CAST(:date_to AS date) + 1)::timestamp AT TIME ZONE 'UTC')
GROUP BY a.code, z.code
ORDER BY a.code, z.code
