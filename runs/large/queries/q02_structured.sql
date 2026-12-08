SELECT
    toStartOfInterval(Timestamp, INTERVAL 3 SECOND) AS bucket,
    SeverityText AS severity,
    count() AS logs
FROM bench.logs_structured
WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
GROUP BY bucket, severity
ORDER BY bucket, severity
