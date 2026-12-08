WITH substring(Line, 1, position(Line, ' ') - 1) AS f_severity
SELECT
    toStartOfFiveMinutes(Timestamp) AS bucket,
    if(f_severity = '-', '', f_severity) AS severity,
    count() AS logs
FROM bench.logs_unstructured
WHERE Timestamp >= '2026-12-03 00:00:00' AND Timestamp < '2026-12-04 00:00:00'
GROUP BY bucket, severity
ORDER BY bucket, severity
