WITH extractGroups(Line, '^(\\S+) (\\S+) ') AS f
SELECT
    Timestamp,
    if(f[2] = '-', '', f[2]) AS service,
    if(f[1] = '-', '', f[1]) AS severity,
    extract(Line, '(?s)^(?:\\S+ ){11}(?:-|"(?:[^"\\\\]|\\\\.)*") (.*)$') AS body
FROM bench.logs_unstructured
WHERE Timestamp >= '2026-12-03 00:00:00' AND Timestamp < '2026-12-04 00:00:00'
  AND hasToken(Line, '098974345ceafb50c15ba18381e09dc2')
  AND match(Line, '^(?:\\S+ ){5}098974345ceafb50c15ba18381e09dc2 ')
ORDER BY Timestamp, service, body
