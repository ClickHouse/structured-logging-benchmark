WITH extract(Line, '^(?:\\S+ ){5}(\\S+)') AS f_trace
SELECT
    Timestamp,
    if(f_trace = '-', '', f_trace) AS trace_id,
    extract(Line, '(?s)^(?:\\S+ ){11}(?:-|"(?:[^"\\\\]|\\\\.)*") (.*)$') AS body
FROM bench.logs_unstructured
WHERE Timestamp >= '2026-12-03 01:00:00' AND Timestamp < '2026-12-03 01:15:00'
  AND match(Line, '^error payment \\S+ \\S+ payment-6b86776f95-85lkx ')
ORDER BY Timestamp DESC, trace_id DESC, body DESC
LIMIT 100
