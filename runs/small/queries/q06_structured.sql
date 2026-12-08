SELECT
    Timestamp,
    TraceId AS trace_id,
    Body AS body
FROM bench.logs_structured
WHERE Timestamp >= '2026-12-03 01:00:00' AND Timestamp < '2026-12-03 01:15:00'
  AND ServiceName = 'payment'
  AND SeverityText = 'error'
  AND K8sPodName = 'payment-6b86776f95-85lkx'
ORDER BY Timestamp DESC, trace_id DESC, body DESC
LIMIT 100
