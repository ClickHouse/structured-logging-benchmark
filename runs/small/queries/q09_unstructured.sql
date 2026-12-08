WITH extractGroups(Line, '^\\S+ frontend-proxy (?:\\S+ ){5}(\\S+) (\\S+) (\\S+) ([^ ?]*)') AS f
SELECT
    if(f[4] = '-', '', f[4]) AS path,
    count() AS requests,
    countIf(toUInt16OrZero(f[1]) >= 500) AS errors_5xx,
    countIf(toUInt32OrZero(f[2]) >= 1000) AS slow_1s,
    round(avg(toUInt32OrZero(f[2])), 2) AS avg_duration_ms,
    sum(toUInt64OrZero(f[3])) AS bytes_sent
FROM bench.logs_unstructured
WHERE Timestamp >= '2026-12-02 03:00:00' AND Timestamp < '2026-12-04 02:00:00'
  AND hasAllTokens(Line, 'frontend proxy')
  AND match(Line, '^\\S+ frontend-proxy ')
GROUP BY path
ORDER BY errors_5xx DESC, requests DESC, path
LIMIT 15
