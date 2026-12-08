WITH extractGroups(Line, '^\\S+ payment (?:\\S+ ){4}(\\S+) \\S+ (\\d+) \\S+ \\S+ "gold" ') AS f
SELECT
    toStartOfInterval(Timestamp, INTERVAL 600 MILLISECOND) AS bucket,
    if(f[1] = '-', '', f[1]) AS card_type,
    count() AS payments,
    quantilesExact(0.5, 0.95, 0.99)(toUInt32OrZero(f[2])) AS p50_p95_p99_cents
FROM bench.logs_unstructured
WHERE Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:14:06'
  AND match(Line, '^\\S+ payment (?:\\S+ ){6}\\d+ \\S+ \\S+ "gold" ')
GROUP BY bucket, card_type
ORDER BY bucket, card_type
