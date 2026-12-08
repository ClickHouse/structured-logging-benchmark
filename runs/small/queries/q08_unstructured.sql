WITH extractGroups(Line, '^\\S+ frontend-proxy (?:\\S+ ){4}(\\S+) \\S+ (\\S+) \\S+ \\S+ "python-requests/2\\.32\\.3" ') AS f
SELECT
    toStartOfMinute(Timestamp) AS minute,
    if(f[1] = '-', '', f[1]) AS method,
    count() AS requests,
    quantilesExact(0.5, 0.95, 0.99)(toUInt32OrZero(f[2])) AS p50_p95_p99_ms
FROM bench.logs_unstructured
WHERE Timestamp >= '2026-12-03 01:00:00' AND Timestamp < '2026-12-03 02:00:00'
  AND match(Line, '^\\S+ frontend-proxy (?:\\S+ ){9}"python-requests/2\\.32\\.3" ')
GROUP BY minute, method
ORDER BY minute, method
