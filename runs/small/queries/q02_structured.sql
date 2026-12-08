SELECT
    toStartOfFiveMinutes(Timestamp) AS bucket,
    SeverityText AS severity,
    count() AS logs
FROM bench.logs_structured
WHERE Timestamp >= '2026-12-03 00:00:00' AND Timestamp < '2026-12-04 00:00:00'
GROUP BY bucket, severity
ORDER BY bucket, severity
