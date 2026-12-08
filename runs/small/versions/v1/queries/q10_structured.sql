SELECT
    Timestamp,
    ServiceName AS service,
    SeverityText AS severity,
    Body AS body
FROM bench.logs_structured
WHERE Timestamp >= '2026-12-03 00:00:00' AND Timestamp < '2026-12-04 00:00:00'
  AND TraceId = '098974345ceafb50c15ba18381e09dc2'
ORDER BY Timestamp, service, body
