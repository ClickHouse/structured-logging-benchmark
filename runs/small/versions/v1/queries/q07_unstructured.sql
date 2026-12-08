SELECT
    toStartOfFiveMinutes(Timestamp) AS bucket,
    concat(toString(intDiv(toUInt16OrZero(extract(Line, '^(?:\\S+ ){7}(\\S+)')), 100)), 'xx') AS status_class,
    count() AS requests
FROM bench.logs_unstructured
WHERE Timestamp >= '2026-12-03 00:00:00' AND Timestamp < '2026-12-04 00:00:00'
  AND hasAllTokens(Line, 'frontend proxy')
  AND match(Line, '^\\S+ frontend-proxy ')
GROUP BY bucket, status_class
ORDER BY bucket, status_class
