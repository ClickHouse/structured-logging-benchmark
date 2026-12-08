SELECT
    toStartOfFiveMinutes(Timestamp) AS bucket,
    concat(toString(intDiv(HttpStatusCode, 100)), 'xx') AS status_class,
    count() AS requests
FROM bench.logs_structured
WHERE Timestamp >= '2026-12-03 00:00:00' AND Timestamp < '2026-12-04 00:00:00'
  AND ServiceName = 'frontend-proxy'
GROUP BY bucket, status_class
ORDER BY bucket, status_class
