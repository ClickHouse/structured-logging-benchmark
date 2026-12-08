WITH extractGroups(Line, '^\\S+ cart (?:\\S+ ){7}(\\S+) (\\S+) ') AS f
SELECT
    f[2] AS product,
    count() AS additions,
    countIf(toUInt64OrZero(f[1]) >= 5) AS quantity_5_or_more,
    countIf(toUInt64OrZero(f[1]) >= 10) AS quantity_10_or_more,
    round(avg(toUInt64OrZero(f[1])), 2) AS avg_quantity,
    sum(toUInt64OrZero(f[1])) AS items
FROM bench.logs_unstructured
WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
  AND hasAllTokens(Line, 'cart')
  AND match(Line, '^\\S+ cart (?:\\S+ ){8}(?:[^-\\s]|-\\S)')
GROUP BY product
ORDER BY quantity_5_or_more DESC, additions DESC, product
LIMIT 15
