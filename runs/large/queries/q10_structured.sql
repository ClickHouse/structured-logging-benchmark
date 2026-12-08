SELECT
    Timestamp,
    ServiceName AS service,
    SeverityText AS severity,
    Body AS body
FROM bench.logs_structured
WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
  AND TraceId = '00480495dbe6561dc1e5474c155811a6'
ORDER BY Timestamp, service, body
