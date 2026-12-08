WITH splitByChar(' ', Line, 3)[2] AS f_service
SELECT
    toStartOfInterval(Timestamp, INTERVAL 9 SECOND) AS bucket,
    if(f_service = '-', '', f_service) AS service,
    count() AS logs
FROM bench.logs_unstructured
WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
GROUP BY bucket, service
ORDER BY bucket, service
