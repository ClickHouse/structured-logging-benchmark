SELECT
    toStartOfMinute(Timestamp) AS minute,
    HttpMethod AS method,
    count() AS requests,
    quantilesExact(0.5, 0.95, 0.99)(DurationMs) AS p50_p95_p99_ms
FROM bench.logs_structured
WHERE Timestamp >= '2026-12-03 01:00:00' AND Timestamp < '2026-12-03 02:00:00'
  AND ServiceName = 'frontend-proxy'
  AND UserAgent = 'python-requests/2.32.3'
GROUP BY minute, method
ORDER BY minute, method
