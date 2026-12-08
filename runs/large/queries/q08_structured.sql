SELECT
    toStartOfInterval(Timestamp, INTERVAL 600 MILLISECOND) AS bucket,
    CardType AS card_type,
    count() AS payments,
    quantilesExact(0.5, 0.95, 0.99)(AmountCents) AS p50_p95_p99_cents
FROM bench.logs_structured
WHERE Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:14:06'
  AND ServiceName = 'payment'
  AND LoyaltyLevel = 'gold'
  AND AmountCents > 0
GROUP BY bucket, card_type
ORDER BY bucket, card_type
