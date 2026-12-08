WITH splitByChar(' ', Line, 3) AS f
SELECT
    if(f[2] = '-', '', f[2]) AS service,
    count() AS logs,
    countIf(f[1] = 'error') AS errors,
    countIf(f[1] = 'warn') AS warnings,
    round(100 * errors / logs, 4) AS error_rate_pct
FROM bench.logs_unstructured
WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
GROUP BY service
ORDER BY error_rate_pct DESC, service
