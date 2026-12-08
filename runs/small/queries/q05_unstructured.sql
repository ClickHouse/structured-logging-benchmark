WITH
    extract(Line, '(?s)^(?:\\S+ ){11}(?:-|"(?:[^"\\\\]|\\\\.)*") (.*)$') AS f_body,
    extractGroups(Line, '^\\S+ (\\S+) \\S+ \\S+ \\S+ (\\S+) ') AS f
SELECT
    toStartOfTenMinutes(Timestamp) AS bucket,
    if(f[1] = '-', '', f[1]) AS service,
    count() AS matches,
    uniqExact(if(f[2] = '-', '', f[2])) AS traces
FROM bench.logs_unstructured
WHERE Timestamp >= '2026-12-02 03:00:00' AND Timestamp < '2026-12-04 02:00:00'
  AND hasAllTokens(Line, 'cache full')
  AND hasAllTokens(lower(f_body), 'cache full')
  AND positionCaseInsensitive(f_body, 'cache full') > 0
GROUP BY bucket, service
ORDER BY bucket, service
