WITH extractGroups(Line, '^(\\S+) (\\S+) \\S+ (\\S+) (\\S+) ') AS f
SELECT
    if(f[3] = '-', '', f[3]) AS node,
    if(f[4] = '-', '', f[4]) AS pod,
    if(f[2] = '-', '', f[2]) AS service,
    countIf(f[1] = 'error') AS errors,
    countIf(f[1] = 'warn') AS warnings
FROM bench.logs_unstructured
WHERE Timestamp >= '2025-09-23 00:12:18' AND Timestamp < '2025-09-23 00:15:18'
  AND match(Line, '^(?:error|warn) \\S+ otel-demo ')
GROUP BY node, pod, service
ORDER BY errors + warnings DESC, node, pod, service
LIMIT 20
