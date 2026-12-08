-- Large run, step 1: take ONE fixed snapshot of the source table into bench.logs_base.
-- Every benchmark table of the large run is derived from this table, never from the source again.
--
-- The snapshot is every record of otel.otel_logs before the cut, 2025-09-23 00:29:24 UTC (decision LD2), as the
-- 14 columns of the benchmark (decision LD1), with one change to the content: card data is rewritten (decision
-- LD3). Everything about that rewrite is in this file: the functions (02 to 08), the load that applies them (10)
-- and the checks that prove what was changed and what was not (11 to 14).
--
-- Statements over the source take the time range from two placeholders, so that the load can be split into
-- slices that run on the three replicas at the same time:
--   BENCH_DATASET=large python3 scripts/run_sql_file.py BENCH runs/large/sql/01_base_snapshot.sql runs/large/raw/load \
--       --replica <pod id> --only 10_load_logs_base --suffix slice1 \
--       --set "FROM=2025-09-23 00:00:00" --set "TO=2025-09-23 00:10:00"
-- The whole dataset is FROM = 2025-09-23 00:00:00, TO = 2025-09-23 00:29:24; runs/large/build_base.sh holds the
-- slices that were used and the order of the statements.

-- name: 01_create_database_bench
CREATE DATABASE IF NOT EXISTS bench

-- name: 02_function_luhn_sum
-- The sum of the check digit algorithm of payment card numbers (Luhn) over a string of decimal digits, taken
-- from the right: every second digit is doubled and, above 9, reduced by 9 (the string '0246813579' holds the
-- result for the digits 0 to 9). first_doubled = 0 for a complete number, whose last digit is the check digit
-- and is not doubled; first_doubled = 1 for a number without its check digit.
CREATE OR REPLACE FUNCTION bench_luhn_sum AS (s, first_doubled) ->
    arraySum(arrayMap(i -> if(i % 2 = first_doubled,
                              toUInt8(substring('0246813579', toUInt8(substring(s, length(s) - i + 1, 1)) + 1, 1)),
                              toUInt8(substring(s, length(s) - i + 1, 1))),
                      range(1, length(s) + 1)))

-- name: 03_function_check_digit_ok
-- True when a string of decimal digits passes the check digit test of payment card numbers.
CREATE OR REPLACE FUNCTION bench_check_digit_ok AS (s) -> bench_luhn_sum(s, 0) % 10 = 0

-- name: 04_function_digit_pool
-- Twenty decimal digits that depend only on the row's timestamp, its trace id and the position k of the number
-- in the body. Nothing of the number that is replaced goes into them.
CREATE OR REPLACE FUNCTION bench_digit_pool AS (ts, trace, k) ->
    concat(leftPad(toString(cityHash64(toUnixTimestamp64Nano(ts), toString(trace), 'card number, first half', toUInt32(k)) % 10000000000), 10, '0'),
           leftPad(toString(cityHash64(toUnixTimestamp64Nano(ts), toString(trace), 'card number, second half', toUInt32(k)) % 10000000000), 10, '0'))

-- name: 05_function_surrogate_digits
-- n digits to put in the place of a number of n digits: n - 1 digits of the pool, then a last digit that is the
-- valid check digit moved on by 1 to 9, so that the result never passes the check digit test.
CREATE OR REPLACE FUNCTION bench_surrogate_digits AS (n, ts, trace, k) ->
    concat(substring(bench_digit_pool(ts, trace, k), 1, n - 1),
           toString(((10 - bench_luhn_sum(substring(bench_digit_pool(ts, trace, k), 1, n - 1), 1) % 10) % 10
                     + 1 + cityHash64(toUnixTimestamp64Nano(ts), toString(trace), 'card number, last digit', toUInt32(k)) % 9) % 10))

-- name: 06_function_surrogate_number
-- The number c as it is written in the body, with every digit replaced by the next surrogate digit and every
-- other character (the separators) kept where it is.
CREATE OR REPLACE FUNCTION bench_surrogate_number AS (c, ts, trace, k) ->
    arrayStringConcat(arrayMap(
        (ch, j) -> if(ch >= '0' AND ch <= '9', substring(bench_surrogate_digits(length(replaceRegexpAll(c, '[^0-9]', '')), ts, trace, k), j, 1), ch),
        arrayMap(i -> substring(c, i, 1), range(1, length(c) + 1)),
        arrayCumSum(arrayMap(i -> toUInt32(substring(c, i, 1) >= '0' AND substring(c, i, 1) <= '9'), range(1, length(c) + 1)))))

-- name: 07_function_rewrite_numbers
-- The body with every number replaced that the publication scan's pattern for card numbers finds in it (four
-- groups of digits separated by hyphens or spaces, or 15 to 16 digits in a row) and that passes the check digit
-- test. The surrogate has the same number of digits and the same separators and fails the check digit test.
CREATE OR REPLACE FUNCTION bench_rewrite_numbers AS (body, ts, trace) ->
    arrayFold((acc, c, k) -> if(bench_check_digit_ok(replaceRegexpAll(c, '[^0-9]', '')), replaceOne(acc, c, bench_surrogate_number(c, ts, trace, k)), acc),
              extractAll(body, '\\b(?:\\d{4}[- ]){3}\\d{1,7}\\b|\\b\\d{15,16}\\b'),
              arrayEnumerate(extractAll(body, '\\b(?:\\d{4}[- ]){3}\\d{1,7}\\b|\\b\\d{15,16}\\b')),
              body)

-- name: 08_function_rewrite_card_data
-- The body with its card data rewritten (decision LD3):
--   1. the numbers, as in bench_rewrite_numbers;
--   2. the verification code of a payment request ("creditCardCvv":<number>), replaced by a number with the same
--      number of digits that depends only on timestamp and trace id; its first digit is 1 to 9, so that the body
--      stays valid JSON.
-- The expiry date is left as it is. A body without such a number and without a verification code is returned as
-- it is; no other column is touched.
CREATE OR REPLACE FUNCTION bench_rewrite_card_data AS (body, ts, trace) ->
    if(NOT match(body, '\\b(?:\\d{4}[- ]){3}\\d{1,7}\\b|\\b\\d{15,16}\\b') AND position(body, '"creditCardCvv":') = 0,
       body,
       if(extract(body, '"creditCardCvv":(\\d+)') = '',
          bench_rewrite_numbers(body, ts, trace),
          replaceOne(bench_rewrite_numbers(body, ts, trace),
                     concat('"creditCardCvv":', extract(body, '"creditCardCvv":(\\d+)')),
                     concat('"creditCardCvv":',
                            toString(1 + cityHash64(toUnixTimestamp64Nano(ts), toString(trace), 'verification code, first digit') % 9),
                            substring(leftPad(toString(cityHash64(toUnixTimestamp64Nano(ts), toString(trace), 'verification code, other digits') % 10000000000), 10, '0'),
                                      1, length(extract(body, '"creditCardCvv":(\\d+)')) - 1)))))

-- name: 09_create_logs_base
CREATE TABLE IF NOT EXISTS bench.logs_base
(
    `Timestamp`      DateTime64(9, 'UTC'),
    `ServiceName`    LowCardinality(String),
    `SeverityText`   LowCardinality(String),
    `TraceId`        String,
    `K8sNamespace`   LowCardinality(String),
    `K8sNodeName`    LowCardinality(String),
    `K8sPodName`     LowCardinality(String),
    `ProductId`      LowCardinality(String),
    `LoyaltyLevel`   LowCardinality(String),
    `CardType`       LowCardinality(String),
    `GrpcStatusCode` UInt16,
    `AmountCents`    UInt32,
    `Quantity`       UInt64,
    `Body`           String
)
ENGINE = MergeTree
ORDER BY Timestamp

-- name: 10_load_logs_base
-- parallel_distributed_insert_select = 0: with the service default (2) and three replicas, an INSERT ... SELECT
-- between local tables is executed once per replica and writes every row three times.
INSERT INTO bench.logs_base
SELECT
    Timestamp,
    ServiceName,
    SeverityText,
    TraceId,
    ResourceAttributes['k8s.namespace.name'] AS K8sNamespace,
    ResourceAttributes['k8s.node.name']      AS K8sNodeName,
    ResourceAttributes['k8s.pod.name']       AS K8sPodName,
    LogAttributes['productId']               AS ProductId,
    LogAttributes['loyalty_level']           AS LoyaltyLevel,
    LogAttributes['cardType']                AS CardType,
    toUInt16OrZero(if(LogAttributes['code'] != '', LogAttributes['code'], LogAttributes['error.code'])) AS GrpcStatusCode,
    toUInt32(100 * toUInt64OrZero(LogAttributes['amount.units.low']) + intDiv(toUInt64OrZero(LogAttributes['amount.nanos']) + 5000000, 10000000)) AS AmountCents,
    toUInt64OrZero(LogAttributes['quantity']) AS Quantity,
    bench_rewrite_card_data(Body, Timestamp, TraceId) AS Body
FROM otel.otel_logs
WHERE Timestamp >= toDateTime64('@FROM@', 9, 'UTC')
  AND Timestamp <  toDateTime64('@TO@', 9, 'UTC')
SETTINGS max_insert_threads = 8, min_insert_block_size_rows = 1048576, parallel_distributed_insert_select = 0

-- name: 11_snapshot_fingerprint
-- What the snapshot holds. "Candidate" rows are the rows whose body holds a number the card pattern finds, or a
-- verification code: the only rows the rewrite can touch, and a rewritten body is still a candidate. The same
-- sums are taken over the source in 12; every sum of this statement must equal its counterpart there.
WITH (match(Body, '\\b(?:\\d{4}[- ]){3}\\d{1,7}\\b|\\b\\d{15,16}\\b') OR position(Body, '"creditCardCvv":') > 0) AS candidate,
     cityHash64(Timestamp, ServiceName, SeverityText, TraceId, Body) AS row_fingerprint,
     cityHash64(K8sNamespace, K8sNodeName, K8sPodName, CardType, GrpcStatusCode, AmountCents, Quantity, ProductId, LoyaltyLevel) AS other_fields_fingerprint,
     if(candidate, arrayFilter(c -> bench_check_digit_ok(replaceRegexpAll(c, '[^0-9]', '')), extractAll(Body, '\\b(?:\\d{4}[- ]){3}\\d{1,7}\\b|\\b\\d{15,16}\\b')), emptyArrayString()) AS passing
SELECT count() AS rows, min(Timestamp) AS min_ts, max(Timestamp) AS max_ts,
       sum(row_fingerprint) AS row_fingerprint_sum,
       sum(other_fields_fingerprint) AS other_fields_fingerprint_sum,
       sum(length(Body)) AS body_bytes,
       countIf(NOT candidate) AS rows_without_candidate,
       sumIf(row_fingerprint, NOT candidate) AS row_fingerprint_sum_without_candidate,
       sumIf(other_fields_fingerprint, NOT candidate) AS other_fields_fingerprint_sum_without_candidate,
       countIf(candidate) AS candidate_rows,
       sumIf(row_fingerprint, candidate) AS row_fingerprint_sum_of_candidates,
       sumIf(other_fields_fingerprint, candidate) AS other_fields_fingerprint_sum_of_candidates,
       sumIf(length(Body), candidate) AS body_bytes_of_candidates,
       countIf(length(passing) > 0) AS bodies_with_a_number_passing_the_check_digit_test,
       sum(length(passing)) AS numbers_passing_the_check_digit_test,
       countIf(position(Body, '"creditCardNumber":"') > 0) AS bodies_with_a_card_number_field,
       countIf(extract(Body, '"creditCardCvv":(\\d+)') != '') AS bodies_with_a_verification_code,
       countIf(GrpcStatusCode != 0) AS rows_with_status, countIf(AmountCents != 0) AS rows_with_amount,
       countIf(ProductId != '') AS rows_with_product, countIf(LoyaltyLevel != '') AS rows_with_loyalty_level,
       countIf(K8sPodName != '') AS rows_with_pod, countIf(TraceId != '') AS rows_with_trace_id
FROM bench.logs_base
FORMAT Vertical

-- name: 12_source_fingerprint
-- The same sums over the source, with the rewrite applied the way the load applies it, and what the rewrite does:
-- how many bodies it changes, that no length changes, and how many numbers pass the check digit test before and
-- after it.
WITH bench_rewrite_card_data(Body, Timestamp, TraceId) AS NewBody,
     (match(Body, '\\b(?:\\d{4}[- ]){3}\\d{1,7}\\b|\\b\\d{15,16}\\b') OR position(Body, '"creditCardCvv":') > 0) AS candidate,
     cityHash64(Timestamp, ServiceName, SeverityText, TraceId, NewBody) AS row_fingerprint,
     cityHash64(ResourceAttributes['k8s.namespace.name'], ResourceAttributes['k8s.node.name'], ResourceAttributes['k8s.pod.name'],
                LogAttributes['cardType'],
                toUInt16OrZero(if(LogAttributes['code'] != '', LogAttributes['code'], LogAttributes['error.code'])),
                toUInt32(100 * toUInt64OrZero(LogAttributes['amount.units.low']) + intDiv(toUInt64OrZero(LogAttributes['amount.nanos']) + 5000000, 10000000)),
                toUInt64OrZero(LogAttributes['quantity']),
                LogAttributes['productId'], LogAttributes['loyalty_level']) AS other_fields_fingerprint,
     if(candidate, arrayFilter(c -> bench_check_digit_ok(replaceRegexpAll(c, '[^0-9]', '')), extractAll(Body, '\\b(?:\\d{4}[- ]){3}\\d{1,7}\\b|\\b\\d{15,16}\\b')), emptyArrayString()) AS passing_before,
     if(candidate, arrayFilter(c -> bench_check_digit_ok(replaceRegexpAll(c, '[^0-9]', '')), extractAll(NewBody, '\\b(?:\\d{4}[- ]){3}\\d{1,7}\\b|\\b\\d{15,16}\\b')), emptyArrayString()) AS passing_after
SELECT count() AS rows, min(Timestamp) AS min_ts, max(Timestamp) AS max_ts,
       sum(row_fingerprint) AS row_fingerprint_sum,
       sum(other_fields_fingerprint) AS other_fields_fingerprint_sum,
       sum(length(NewBody)) AS body_bytes,
       countIf(NOT candidate) AS rows_without_candidate,
       sumIf(row_fingerprint, NOT candidate) AS row_fingerprint_sum_without_candidate,
       sumIf(other_fields_fingerprint, NOT candidate) AS other_fields_fingerprint_sum_without_candidate,
       countIf(candidate) AS candidate_rows,
       sumIf(row_fingerprint, candidate) AS row_fingerprint_sum_of_candidates,
       sumIf(other_fields_fingerprint, candidate) AS other_fields_fingerprint_sum_of_candidates,
       sumIf(length(NewBody), candidate) AS body_bytes_of_candidates,
       countIf(length(passing_after) > 0) AS bodies_with_a_number_passing_the_check_digit_test,
       sum(length(passing_after)) AS numbers_passing_the_check_digit_test,
       countIf(position(NewBody, '"creditCardNumber":"') > 0) AS bodies_with_a_card_number_field,
       countIf(extract(NewBody, '"creditCardCvv":(\\d+)') != '') AS bodies_with_a_verification_code,
       -- what the rewrite does: the source against the rewritten body
       sum(cityHash64(Timestamp, ServiceName, SeverityText, TraceId, Body)) AS row_fingerprint_sum_of_the_source_unchanged,
       countIf(NewBody != Body) AS rewritten_bodies,
       countIf(NewBody != Body AND NOT candidate) AS rewritten_bodies_that_are_not_candidates,
       countIf(NewBody != Body AND position(Body, '"creditCardNumber":"') > 0) AS rewritten_bodies_with_a_card_number_field,
       countIf(NewBody != Body AND position(Body, '"creditCardNumber":"') = 0) AS rewritten_bodies_without_a_card_number_field,
       sumIf(length(Body), NewBody != Body) AS bytes_of_rewritten_bodies_before,
       sumIf(length(NewBody), NewBody != Body) AS bytes_of_rewritten_bodies_after,
       countIf(length(NewBody) != length(Body)) AS bodies_whose_length_changed,
       countIf(length(passing_before) > 0) AS bodies_with_a_passing_number_before,
       sum(length(passing_before)) AS passing_numbers_before,
       countIf(position(Body, '"creditCardNumber":"') > 0 AND length(passing_before) = 0) AS card_number_fields_whose_number_did_not_pass_before,
       countIf(extract(Body, '"creditCardCvv":(\\d+)') != '') AS verification_codes_before,
       countIf(extract(Body, '"creditCardCvv":(\\d+)') != '' AND extract(NewBody, '"creditCardCvv":(\\d+)') = extract(Body, '"creditCardCvv":(\\d+)')) AS verification_codes_equal_to_the_old_one_by_coincidence,
       countIf(candidate AND replaceRegexpAll(NewBody, '[0-9]', '0') != replaceRegexpAll(Body, '[0-9]', '0')) AS bodies_that_differ_in_more_than_digits
FROM otel.otel_logs
WHERE Timestamp >= toDateTime64('@FROM@', 9, 'UTC')
  AND Timestamp <  toDateTime64('@TO@', 9, 'UTC')
FORMAT Vertical

-- name: 13_card_number_census_of_the_source
-- Which numbers the rewrite replaces, by service: the card number field of the payment requests, and numbers
-- outside such a field that pass the check digit test by chance. The text in front of the latter is stored with
-- digits replaced by N.
WITH extractAll(Body, '\\b(?:\\d{4}[- ]){3}\\d{1,7}\\b|\\b\\d{15,16}\\b') AS found,
     arrayFilter(c -> bench_check_digit_ok(replaceRegexpAll(c, '[^0-9]', '')), found) AS passing
SELECT ServiceName,
       count() AS rows,
       countIf(length(found) > 0) AS bodies_the_pattern_matches,
       sum(length(found)) AS numbers_the_pattern_finds,
       countIf(length(passing) > 0) AS bodies_with_a_passing_number,
       sum(length(passing)) AS passing_numbers,
       max(length(passing)) AS most_passing_numbers_in_one_body,
       countIf(position(Body, '"creditCardNumber":"') > 0) AS bodies_with_a_card_number_field,
       countIf(position(Body, '"creditCardNumber":"') > 0 AND arrayExists(c -> position(Body, concat('"creditCardNumber":"', c, '"')) > 0, passing)) AS of_which_the_field_holds_a_passing_number,
       sum(length(arrayFilter(c -> position(Body, concat('"creditCardNumber":"', c, '"')) = 0, passing))) AS passing_numbers_outside_a_card_number_field,
       sum(length(arrayFilter(c -> position(Body, concat('"creditCardNumber":"', c, '"')) = 0, found))) AS numbers_the_pattern_finds_outside_a_card_number_field,
       sum(length(arrayFilter(c -> position(Body, concat('"creditCardNumber":"', c, '"')) = 0
                                   AND NOT match(substring(Body, 1, position(Body, c) - 1), 'span_id(":"|=)$'), found))) AS of_which_not_directly_behind_a_span_id_label,
       countIf(extract(Body, '"creditCardCvv":(\\d+)') != '') AS bodies_with_a_verification_code,
       countIf(position(Body, 'creditCardCvv') > 0 AND NOT match(Body, '"creditCardCvv":[1-9][0-9]*[,}]')) AS verification_codes_in_another_form,
       arraySort(groupUniqArrayIf(length(extract(Body, '"creditCardCvv":(\\d+)')), extract(Body, '"creditCardCvv":(\\d+)') != '')) AS digits_of_the_verification_code,
       arraySort(groupUniqArrayArray(arrayMap(c -> replaceRegexpAll(c, '[0-9]', 'N'), passing))) AS forms_of_the_passing_numbers,
       topKArray(8)(arrayMap(c -> replaceRegexpAll(substring(Body, greatest(1, toInt64(position(Body, c)) - 12), 12), '[0-9]', 'N'),
                             arrayFilter(c -> position(Body, concat('"creditCardNumber":"', c, '"')) = 0, passing))) AS text_in_front_of_passing_numbers_outside_a_card_number_field
FROM otel.otel_logs
WHERE Timestamp >= toDateTime64('@FROM@', 9, 'UTC')
  AND Timestamp <  toDateTime64('@TO@', 9, 'UTC')
GROUP BY ServiceName WITH TOTALS
HAVING bodies_the_pattern_matches > 0 OR bodies_with_a_verification_code > 0
ORDER BY bodies_the_pattern_matches DESC
FORMAT Vertical

-- name: 14_header_fields_needing_escape
-- The positional log line stores these fields as bare space-delimited tokens. Count the rows where a token would
-- need escaping (whitespace, backslash, or a literal '-'), and the bodies that contain a line break. Expected:
-- all zeros.
SELECT countIf(match(ServiceName, '[\\s\\\\]') OR ServiceName = '-')   AS service,
       countIf(match(SeverityText, '[\\s\\\\]') OR SeverityText = '-') AS severity,
       countIf(match(TraceId, '[\\s\\\\]') OR TraceId = '-')           AS trace_id,
       countIf(match(K8sNamespace, '[\\s\\\\]') OR K8sNamespace = '-') AS namespace,
       countIf(match(K8sNodeName, '[\\s\\\\]') OR K8sNodeName = '-')   AS node,
       countIf(match(K8sPodName, '[\\s\\\\]') OR K8sPodName = '-')     AS pod,
       countIf(match(CardType, '[\\s\\\\]') OR CardType = '-')         AS card_type,
       countIf(match(ProductId, '[\\s\\\\]') OR ProductId = '-')       AS product_id,
       countIf(match(LoyaltyLevel, '["\\\\\\n\\r\\t]'))                AS loyalty_level_needing_quote_escape,
       countIf(position(Body, '\n') > 0)                               AS bodies_with_a_line_break
FROM bench.logs_base
FORMAT Vertical

-- name: 15_drop_function_rewrite_card_data
-- The helper functions are objects of the whole service. They are dropped when the snapshot is built and
-- checked; 02 to 08 create them again.
DROP FUNCTION IF EXISTS bench_rewrite_card_data

-- name: 16_drop_function_rewrite_numbers
DROP FUNCTION IF EXISTS bench_rewrite_numbers

-- name: 17_drop_function_surrogate_number
DROP FUNCTION IF EXISTS bench_surrogate_number

-- name: 18_drop_function_surrogate_digits
DROP FUNCTION IF EXISTS bench_surrogate_digits

-- name: 19_drop_function_digit_pool
DROP FUNCTION IF EXISTS bench_digit_pool

-- name: 20_drop_function_check_digit_ok
DROP FUNCTION IF EXISTS bench_check_digit_ok

-- name: 21_drop_function_luhn_sum
DROP FUNCTION IF EXISTS bench_luhn_sum
