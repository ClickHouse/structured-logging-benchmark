SELECT
    ProductId AS product,
    count() AS additions,
    countIf(Quantity >= 5) AS quantity_5_or_more,
    countIf(Quantity >= 10) AS quantity_10_or_more,
    round(avg(Quantity), 2) AS avg_quantity,
    sum(Quantity) AS items
FROM bench.logs_structured
WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
  AND ServiceName = 'cart'
  AND ProductId != ''
GROUP BY product
ORDER BY quantity_5_or_more DESC, additions DESC, product
LIMIT 15
