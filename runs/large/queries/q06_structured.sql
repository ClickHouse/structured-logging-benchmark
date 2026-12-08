SELECT
    Timestamp,
    TraceId AS trace_id,
    Body AS body
FROM bench.logs_structured
WHERE Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:13:39'
  AND ServiceName = 'payment'
  AND SeverityText = 'error'
  AND K8sPodName = 'payment-86748d5c74-llx8w'
ORDER BY Timestamp DESC, trace_id DESC, body DESC
LIMIT 100
