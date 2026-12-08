WITH splitByChar(' ', Line, 3)[2] AS f_service
SELECT
    toStartOfFifteenMinutes(Timestamp) AS bucket,
    if(f_service = '-', '', f_service) AS service,
    count() AS logs
FROM bench.logs_unstructured
WHERE Timestamp >= '2026-12-02 03:00:00' AND Timestamp < '2026-12-04 02:00:00'
GROUP BY bucket, service
ORDER BY bucket, service
