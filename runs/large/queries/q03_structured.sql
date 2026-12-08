SELECT
    ServiceName AS service,
    count() AS logs,
    countIf(SeverityText = 'error') AS errors,
    countIf(SeverityText = 'warn') AS warnings,
    round(100 * errors / logs, 4) AS error_rate_pct
FROM bench.logs_structured
WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
GROUP BY service
ORDER BY error_rate_pct DESC, service
