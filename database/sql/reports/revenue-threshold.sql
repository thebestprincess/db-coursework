-- Dates: departure cohort, not cash date. Revenue = payments minus refunds.
SELECT a.code AS origin, z.code AS destination,
       sum(bs.paid_amount) AS paid_amount, sum(bs.refunded_amount) AS refunded_amount,
       sum(bs.net_amount) AS net_amount
FROM flights f JOIN airports a ON a.id = f.departure_id
JOIN airports z ON z.id = f.destination_id
LEFT JOIN v_booking_summary bs ON bs.flight_id = f.id
WHERE f.departure_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
  AND f.departure_at < ((CAST(:date_to AS date) + 1)::timestamp AT TIME ZONE 'UTC')
GROUP BY a.code, z.code
HAVING coalesce(sum(bs.net_amount), 0) > :min_revenue
ORDER BY net_amount DESC, a.code, z.code
