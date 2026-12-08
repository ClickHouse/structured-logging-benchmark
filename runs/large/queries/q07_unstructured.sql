SELECT
    toStartOfInterval(Timestamp, INTERVAL 3 SECOND) AS bucket,
    toUInt16OrZero(extract(Line, '^(?:\\S+ ){7}(\\S+)')) AS status_code,
    count() AS logs
FROM bench.logs_unstructured
WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
  AND hasAllTokens(Line, 'frontend')
  AND match(Line, '^\\S+ frontend (?:\\S+ ){5}\\d+ ')
GROUP BY bucket, status_code
ORDER BY bucket, status_code
