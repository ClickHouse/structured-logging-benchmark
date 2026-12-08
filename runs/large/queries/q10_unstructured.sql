WITH extractGroups(Line, '^(\\S+) (\\S+) ') AS f
SELECT
    Timestamp,
    if(f[2] = '-', '', f[2]) AS service,
    if(f[1] = '-', '', f[1]) AS severity,
    extract(Line, '(?s)^(?:\\S+ ){11}(?:-|"(?:[^"\\\\]|\\\\.)*") (.*)$') AS body
FROM bench.logs_unstructured
WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
  AND hasToken(Line, '00480495dbe6561dc1e5474c155811a6')
  AND match(Line, '^(?:\\S+ ){5}00480495dbe6561dc1e5474c155811a6 ')
ORDER BY Timestamp, service, body
