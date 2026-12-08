WITH splitByChar(' ', Line, 3) AS f
SELECT
    if(f[2] = '-', '', f[2]) AS service,
    count() AS logs,
    countIf(f[1] = 'error') AS errors,
    countIf(f[1] = 'warn') AS warnings,
    round(100 * errors / logs, 4) AS error_rate_pct
FROM bench.logs_unstructured
WHERE Timestamp >= '2026-12-03 00:00:00' AND Timestamp < '2026-12-04 00:00:00'
GROUP BY service
ORDER BY error_rate_pct DESC, service
