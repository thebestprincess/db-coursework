SELECT origin.code AS origin, destination.code AS destination,
       sum(bs.paid_amount) AS paid_amount, sum(bs.refunded_amount) AS refunded_amount,
       sum(bs.net_amount) AS net_amount
FROM flights f
JOIN airports origin ON origin.id = f.departure_id
JOIN airports destination ON destination.id = f.destination_id
LEFT JOIN v_booking_summary bs ON bs.flight_id = f.id
WHERE f.departure_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
  AND f.departure_at < ((CAST(:date_to AS date) + 1)::timestamp AT TIME ZONE 'UTC')
GROUP BY origin.code, destination.code
HAVING coalesce(sum(bs.net_amount), 0) > :min_revenue
ORDER BY net_amount DESC, origin.code, destination.code
