-- Large run, Phase 2: the ten proposed queries, written against the source table otel.otel_logs.
-- Each statement computes the proposed columns from the source columns and attributes inside the query, so the
-- proposal is known to return sensible results before any benchmark table exists. The results are also a third,
-- independent answer that the structured and the unstructured form of every query can be compared with later.
-- Dataset: Timestamp < 2025-09-23 00:29:24 UTC. Windows (half-open): 00:00:36 to 00:28:48 (1,692 s), 00:12:54 to
-- 00:27:18 (864 s), 00:12:18 to 00:15:18 (180 s), 00:13:30 to 00:14:06 (36 s), 00:13:30 to 00:13:39 (9 s).
-- Run with: BENCH_DATASET=large python3 scripts/run_sql_file.py BENCH runs/large/sql/00_proposal_checks.sql runs/large/raw/proposal_checks

-- name: q01
SELECT toStartOfInterval(Timestamp, INTERVAL 9 SECOND) AS bucket, ServiceName AS service, count() AS logs
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
GROUP BY bucket, service
ORDER BY bucket, service
FORMAT TSVWithNames

-- name: q02
SELECT toStartOfInterval(Timestamp, INTERVAL 3 SECOND) AS bucket, SeverityText AS severity, count() AS logs
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
GROUP BY bucket, severity
ORDER BY bucket, severity
FORMAT TSVWithNames

-- name: q03
SELECT ServiceName AS service, count() AS logs, countIf(SeverityText = 'error') AS errors,
       countIf(SeverityText = 'warn') AS warnings, round(100 * errors / logs, 4) AS error_rate_pct
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
GROUP BY service
ORDER BY error_rate_pct DESC, service
FORMAT TSVWithNames

-- name: q04
SELECT ResourceAttributes['k8s.node.name'] AS node, ResourceAttributes['k8s.pod.name'] AS pod, ServiceName AS service,
       countIf(SeverityText = 'error') AS errors, countIf(SeverityText = 'warn') AS warnings
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:12:18' AND Timestamp < '2025-09-23 00:15:18'
  AND ResourceAttributes['k8s.namespace.name'] = 'otel-demo'
  AND SeverityText IN ('error', 'warn')
GROUP BY node, pod, service
ORDER BY errors + warnings DESC, node, pod, service
LIMIT 20
FORMAT TSVWithNames

-- name: q04_groups_before_limit
SELECT count() AS groups, sum(c) AS rows_matching FROM
(SELECT ResourceAttributes['k8s.node.name'] AS node, ResourceAttributes['k8s.pod.name'] AS pod, ServiceName AS service, count() AS c
 FROM otel.otel_logs
 WHERE Timestamp >= '2025-09-23 00:12:18' AND Timestamp < '2025-09-23 00:15:18'
   AND ResourceAttributes['k8s.namespace.name'] = 'otel-demo' AND SeverityText IN ('error', 'warn')
 GROUP BY node, pod, service)
FORMAT Vertical

-- name: q05
SELECT toStartOfInterval(Timestamp, INTERVAL 6 SECOND) AS bucket, ServiceName AS service, count() AS matches,
       uniqExact(TraceId) AS traces
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
  AND hasAllTokens(lower(Body), 'cache full')
  AND positionCaseInsensitive(Body, 'cache full') > 0
GROUP BY bucket, service
ORDER BY bucket, service
FORMAT TSVWithNames

-- name: q06
SELECT Timestamp, TraceId AS trace_id, Body AS body
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:13:39'
  AND ServiceName = 'payment'
  AND SeverityText = 'error'
  AND ResourceAttributes['k8s.pod.name'] = 'payment-86748d5c74-llx8w'
ORDER BY Timestamp DESC, trace_id DESC, body DESC
LIMIT 100
FORMAT TSVWithNames

-- name: q07
-- The records of the frontend that carry a gRPC status code (the counterpart of "the proxy's access log lines").
SELECT toStartOfInterval(Timestamp, INTERVAL 3 SECOND) AS bucket,
       toUInt16OrZero(if(LogAttributes['code'] != '', LogAttributes['code'], LogAttributes['error.code'])) AS status_code,
       count() AS logs
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
  AND ServiceName = 'frontend'
  AND status_code != 0
GROUP BY bucket, status_code
ORDER BY bucket, status_code
FORMAT TSVWithNames

-- name: q07_every_frontend_record
-- Variant with the predicates of the small run only (service): records without a status code form a group 0.
SELECT toStartOfInterval(Timestamp, INTERVAL 3 SECOND) AS bucket,
       toUInt16OrZero(if(LogAttributes['code'] != '', LogAttributes['code'], LogAttributes['error.code'])) AS status_code,
       count() AS logs
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
  AND ServiceName = 'frontend'
GROUP BY bucket, status_code
ORDER BY bucket, status_code
FORMAT TSVWithNames

-- name: q08
-- Completed payments of gold members that carry an amount.
WITH toUInt32(100 * toUInt64OrZero(LogAttributes['amount.units.low'])
              + intDiv(toUInt64OrZero(LogAttributes['amount.nanos']) + 5000000, 10000000)) AS amount_cents
SELECT toStartOfInterval(Timestamp, INTERVAL 600 MILLISECOND) AS bucket, LogAttributes['cardType'] AS card_type,
       count() AS payments, quantilesExact(0.5, 0.95, 0.99)(amount_cents) AS p50_p95_p99_cents
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:14:06'
  AND ServiceName = 'payment'
  AND LogAttributes['loyalty_level'] = 'gold'
  AND amount_cents > 0
GROUP BY bucket, card_type
ORDER BY bucket, card_type
FORMAT TSVWithNames

-- name: q08_every_gold_record
-- Variant with the predicates of the small run only (service, one value of a second field): records without an
-- amount enter the percentiles as 0.
WITH toUInt32(100 * toUInt64OrZero(LogAttributes['amount.units.low'])
              + intDiv(toUInt64OrZero(LogAttributes['amount.nanos']) + 5000000, 10000000)) AS amount_cents
SELECT toStartOfInterval(Timestamp, INTERVAL 600 MILLISECOND) AS bucket, LogAttributes['cardType'] AS card_type,
       count() AS payments, quantilesExact(0.5, 0.95, 0.99)(amount_cents) AS p50_p95_p99_cents
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:14:06'
  AND ServiceName = 'payment'
  AND LogAttributes['loyalty_level'] = 'gold'
GROUP BY bucket, card_type
ORDER BY bucket, card_type
FORMAT TSVWithNames

-- name: q09
-- The records of the cart service that name a product (items added to a cart).
SELECT LogAttributes['productId'] AS product, count() AS additions,
       countIf(toUInt64OrZero(LogAttributes['quantity']) >= 5) AS quantity_5_or_more,
       countIf(toUInt64OrZero(LogAttributes['quantity']) >= 10) AS quantity_10_or_more,
       round(avg(toUInt64OrZero(LogAttributes['quantity'])), 2) AS avg_quantity,
       sum(toUInt64OrZero(LogAttributes['quantity'])) AS items
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
  AND ServiceName = 'cart'
  AND product != ''
GROUP BY product
ORDER BY quantity_5_or_more DESC, additions DESC, product
LIMIT 15
FORMAT TSVWithNames

-- name: q09_every_cart_record
-- Variant with the predicates of the small run only (service): records without a product form one group.
SELECT LogAttributes['productId'] AS product, count() AS additions,
       countIf(toUInt64OrZero(LogAttributes['quantity']) >= 5) AS quantity_5_or_more,
       countIf(toUInt64OrZero(LogAttributes['quantity']) >= 10) AS quantity_10_or_more,
       round(avg(toUInt64OrZero(LogAttributes['quantity'])), 2) AS avg_quantity,
       sum(toUInt64OrZero(LogAttributes['quantity'])) AS items
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
  AND ServiceName = 'cart'
GROUP BY product
ORDER BY quantity_5_or_more DESC, additions DESC, product
LIMIT 15
FORMAT TSVWithNames

-- name: q10
SELECT Timestamp, ServiceName AS service, SeverityText AS severity, Body AS body
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
  AND TraceId = '00480495dbe6561dc1e5474c155811a6'
ORDER BY Timestamp, service, body
FORMAT TSVWithNames

-- name: q10_trace_id_elsewhere
-- The same identifier as a token anywhere in a record (the text index of the unstructured table answers this), next
-- to the records that carry it in the TraceId column (the answer of the query).
SELECT count() AS rows_mentioning_the_id, countIf(TraceId = '00480495dbe6561dc1e5474c155811a6') AS rows_with_it_as_trace_id,
       countIf(position(Body, '00480495dbe6561dc1e5474c155811a6') > 0) AS rows_with_it_in_the_body
FROM otel.otel_logs
WHERE Timestamp < '2025-09-23 00:29:24'
  AND (TraceId = '00480495dbe6561dc1e5474c155811a6' OR position(Body, '00480495dbe6561dc1e5474c155811a6') > 0)
FORMAT Vertical
