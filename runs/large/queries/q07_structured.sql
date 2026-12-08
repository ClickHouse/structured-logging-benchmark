SELECT
    toStartOfInterval(Timestamp, INTERVAL 3 SECOND) AS bucket,
    GrpcStatusCode AS status_code,
    count() AS logs
FROM bench.logs_structured
WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
  AND ServiceName = 'frontend'
  AND GrpcStatusCode != 0
GROUP BY bucket, status_code
ORDER BY bucket, status_code
