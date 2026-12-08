SELECT
    ServiceName AS service,
    count() AS logs,
    countIf(SeverityText = 'error') AS errors,
    countIf(SeverityText = 'warn') AS warnings,
    round(100 * errors / logs, 4) AS error_rate_pct
FROM bench.logs_structured
WHERE Timestamp >= '2026-12-03 00:00:00' AND Timestamp < '2026-12-04 00:00:00'
GROUP BY service
ORDER BY error_rate_pct DESC, service
