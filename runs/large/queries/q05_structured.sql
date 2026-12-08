SELECT
    toStartOfInterval(Timestamp, INTERVAL 6 SECOND) AS bucket,
    ServiceName AS service,
    count() AS matches,
    uniqExact(TraceId) AS traces
FROM bench.logs_structured
WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
  AND hasAllTokens(Body, 'cache full')
  AND positionCaseInsensitive(Body, 'cache full') > 0
GROUP BY bucket, service
ORDER BY bucket, service
