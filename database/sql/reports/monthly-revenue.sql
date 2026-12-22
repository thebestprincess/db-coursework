-- Dates: actual UTC payment/refund dates, from the last MV refresh.
-- Include empty months; first month's previous amount/delta is NULL.
WITH months AS (
    SELECT generate_series(date_trunc('month', CAST(:date_from AS timestamp)),
                           date_trunc('month', CAST(:date_to AS timestamp)), interval '1 month')::date AS month
), totals AS (
    SELECT date_trunc('month', event_date)::date AS month,
           sum(paid_amount) AS paid_amount, sum(refunded_amount) AS refunded_amount,
           sum(net_amount) AS net_amount
    FROM mv_daily_sales
    WHERE event_date BETWEEN CAST(:date_from AS date) AND CAST(:date_to AS date)
    GROUP BY date_trunc('month', event_date)::date
), filled AS (
    SELECT m.month, coalesce(t.paid_amount, 0) AS paid_amount,
           coalesce(t.refunded_amount, 0) AS refunded_amount, coalesce(t.net_amount, 0) AS net_amount
    FROM months m LEFT JOIN totals t ON t.month = m.month
), compared AS (
    SELECT *, lag(net_amount) OVER (ORDER BY month) AS previous_net_amount,
           sum(net_amount) OVER (ORDER BY month ROWS UNBOUNDED PRECEDING) AS cumulative_net_amount
    FROM filled
)
SELECT *, net_amount - previous_net_amount AS net_change
FROM compared ORDER BY month
