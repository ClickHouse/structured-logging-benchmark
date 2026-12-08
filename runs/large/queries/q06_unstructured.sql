WITH extract(Line, '^(?:\\S+ ){5}(\\S+)') AS f_trace
SELECT
    Timestamp,
    if(f_trace = '-', '', f_trace) AS trace_id,
    extract(Line, '(?s)^(?:\\S+ ){11}(?:-|"(?:[^"\\\\]|\\\\.)*") (.*)$') AS body
FROM bench.logs_unstructured
WHERE Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:13:39'
  AND match(Line, '^error payment \\S+ \\S+ payment-86748d5c74-llx8w ')
ORDER BY Timestamp DESC, trace_id DESC, body DESC
LIMIT 100
