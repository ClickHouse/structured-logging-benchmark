SELECT
    toStartOfInterval(Timestamp, INTERVAL 9 SECOND) AS bucket,
    ServiceName AS service,
    count() AS logs
FROM bench.logs_structured
WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
GROUP BY bucket, service
ORDER BY bucket, service
