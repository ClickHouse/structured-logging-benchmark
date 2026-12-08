SELECT
    toStartOfFifteenMinutes(Timestamp) AS bucket,
    ServiceName AS service,
    count() AS logs
FROM bench.logs_structured
WHERE Timestamp >= '2026-12-02 03:00:00' AND Timestamp < '2026-12-04 02:00:00'
GROUP BY bucket, service
ORDER BY bucket, service
