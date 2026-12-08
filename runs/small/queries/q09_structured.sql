SELECT
    substringIndex(UrlPath, '?', 1) AS path,
    count() AS requests,
    countIf(HttpStatusCode >= 500) AS errors_5xx,
    countIf(DurationMs >= 1000) AS slow_1s,
    round(avg(DurationMs), 2) AS avg_duration_ms,
    sum(BytesSent) AS bytes_sent
FROM bench.logs_structured
WHERE Timestamp >= '2026-12-02 03:00:00' AND Timestamp < '2026-12-04 02:00:00'
  AND ServiceName = 'frontend-proxy'
GROUP BY path
ORDER BY errors_5xx DESC, requests DESC, path
LIMIT 15
