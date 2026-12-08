WITH substring(Line, 1, position(Line, ' ') - 1) AS f_severity
SELECT
    toStartOfInterval(Timestamp, INTERVAL 3 SECOND) AS bucket,
    if(f_severity = '-', '', f_severity) AS severity,
    count() AS logs
FROM bench.logs_unstructured
WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
GROUP BY bucket, severity
ORDER BY bucket, severity
