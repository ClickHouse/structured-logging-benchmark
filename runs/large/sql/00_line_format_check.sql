-- Large run, Phase 2: the proposed log line, built and read back without creating a table.
-- GENERATED from runs/large/dataset.json with the token rules of scripts/line_format.py (tok, num, quoted), so the
-- escaping is literally that of the small run. The 14 proposed columns are computed from the source table inside
-- each statement. Sample: the 9 second window 00:13:30 to 00:13:39 (4,999,935 rows).
-- Run with: BENCH_DATASET=large python3 scripts/run_sql_file.py BENCH runs/large/sql/00_line_format_check.sql runs/large/raw/proposal_checks
--
-- Line = twelve space-separated positional fields, then the original Body verbatim:
--   severity service namespace node pod trace_id card_type grpc_status amount_cents quantity product_id "loyalty level" <body...>

-- name: line_round_trip
-- Build every line of the sample, parse it back with the regular expression of the small run and compare two
-- order-independent fingerprints with the same fingerprints of the typed values.
WITH
    x -> replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(x,
            '\\\\', '\0'), '\\s', ' '), '\\t', '\t'), '\\n', '\n'), '\\r', '\r'), '\\-', '-'), '\0', '\\') AS untok,
    x -> replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(substring(x, 2, length(x) - 2),
            '\\\\', '\0'), '\\"', '"'), '\\t', '\t'), '\\n', '\n'), '\\r', '\r'), '\0', '\\') AS unquote,
    typed AS
    (
        SELECT
        Timestamp,
        ServiceName,
        SeverityText,
        TraceId,
        ResourceAttributes['k8s.namespace.name'] AS K8sNamespace,
        ResourceAttributes['k8s.node.name'] AS K8sNodeName,
        ResourceAttributes['k8s.pod.name'] AS K8sPodName,
        LogAttributes['productId'] AS ProductId,
        LogAttributes['loyalty_level'] AS LoyaltyLevel,
        LogAttributes['cardType'] AS CardType,
        toUInt16OrZero(if(LogAttributes['code'] != '', LogAttributes['code'], LogAttributes['error.code'])) AS GrpcStatusCode,
        toUInt32(100 * toUInt64OrZero(LogAttributes['amount.units.low']) + intDiv(toUInt64OrZero(LogAttributes['amount.nanos']) + 5000000, 10000000)) AS AmountCents,
        toUInt64OrZero(LogAttributes['quantity']) AS Quantity,
        Body
        FROM otel.otel_logs
        WHERE Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:13:39'
    ),
    lines AS
    (
        SELECT *, concat(
            if(SeverityText = '', '-', if(SeverityText = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(SeverityText, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(ServiceName = '', '-', if(ServiceName = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(ServiceName, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(K8sNamespace = '', '-', if(K8sNamespace = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(K8sNamespace, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(K8sNodeName = '', '-', if(K8sNodeName = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(K8sNodeName, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(K8sPodName = '', '-', if(K8sPodName = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(K8sPodName, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(TraceId = '', '-', if(TraceId = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(TraceId, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(CardType = '', '-', if(CardType = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(CardType, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(GrpcStatusCode = 0, '-', toString(GrpcStatusCode)), ' ',
            if(AmountCents = 0, '-', toString(AmountCents)), ' ',
            if(Quantity = 0, '-', toString(Quantity)), ' ',
            if(ProductId = '', '-', if(ProductId = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(ProductId, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(LoyaltyLevel = '', '-', concat('"', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(LoyaltyLevel, '\\', '\\\\'), '"', '\\"'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'), '"')), ' ',
            Body) AS Line
        FROM typed
    )
SELECT
    count() AS rows,
    countIf(length(g) != 13) AS unparsed_lines,
    sum(cityHash64(Timestamp, ServiceName, SeverityText, TraceId, Body)) AS typed_row_fingerprint_sum,
    sum(cityHash64(Timestamp, untok(f[2]), untok(f[1]), untok(f[6]), g[13])) AS parsed_row_fingerprint_sum,
    sum(cityHash64(K8sNamespace, K8sNodeName, K8sPodName, CardType, GrpcStatusCode, AmountCents, Quantity, ProductId, LoyaltyLevel)) AS typed_other_fields_fingerprint_sum,
    sum(cityHash64(untok(f[3]), untok(f[4]), untok(f[5]), untok(f[7]), toUInt16OrZero(f[8]), toUInt32OrZero(f[9]),
                   toUInt64OrZero(f[10]), untok(f[11]), if(g[12] = '-', '', unquote(g[12])))) AS parsed_other_fields_fingerprint_sum,
    typed_row_fingerprint_sum = parsed_row_fingerprint_sum AND typed_other_fields_fingerprint_sum = parsed_other_fields_fingerprint_sum
        AND unparsed_lines = 0 AS round_trip_ok,
    round(avg(length(Line)), 1) AS avg_line_bytes, max(length(Line)) AS max_line_bytes,
    round(avg(length(Line) - length(Body)), 1) AS avg_prefix_bytes,
    countIf(CardType != '') AS rows_with_card_type, countIf(GrpcStatusCode != 0) AS rows_with_status,
    countIf(AmountCents != 0) AS rows_with_amount, countIf(Quantity != 0) AS rows_with_quantity,
    countIf(ProductId != '') AS rows_with_product, countIf(LoyaltyLevel != '') AS rows_with_loyalty_level
FROM
(
    SELECT *,
        extractGroups(Line, '(?s)^(\\S+) (\\S+) (\\S+) (\\S+) (\\S+) (\\S+) (\\S+) (\\S+) (\\S+) (\\S+) (\\S+) (-|"(?:[^"\\\\]|\\\\.)*") (.*)$') AS g,
        arrayMap(x -> if(x = '-', '', x), g) AS f
    FROM lines
)
SETTINGS max_threads = 8
FORMAT Vertical

-- name: line_examples
-- One line of each kind that carries one of the six fields, and one that carries none.
WITH
    typed AS
    (
        SELECT
        Timestamp,
        ServiceName,
        SeverityText,
        TraceId,
        ResourceAttributes['k8s.namespace.name'] AS K8sNamespace,
        ResourceAttributes['k8s.node.name'] AS K8sNodeName,
        ResourceAttributes['k8s.pod.name'] AS K8sPodName,
        LogAttributes['productId'] AS ProductId,
        LogAttributes['loyalty_level'] AS LoyaltyLevel,
        LogAttributes['cardType'] AS CardType,
        toUInt16OrZero(if(LogAttributes['code'] != '', LogAttributes['code'], LogAttributes['error.code'])) AS GrpcStatusCode,
        toUInt32(100 * toUInt64OrZero(LogAttributes['amount.units.low']) + intDiv(toUInt64OrZero(LogAttributes['amount.nanos']) + 5000000, 10000000)) AS AmountCents,
        toUInt64OrZero(LogAttributes['quantity']) AS Quantity,
        Body
        FROM otel.otel_logs
        WHERE Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:13:31'
    )
SELECT kind, Timestamp, concat(
            if(SeverityText = '', '-', if(SeverityText = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(SeverityText, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(ServiceName = '', '-', if(ServiceName = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(ServiceName, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(K8sNamespace = '', '-', if(K8sNamespace = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(K8sNamespace, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(K8sNodeName = '', '-', if(K8sNodeName = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(K8sNodeName, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(K8sPodName = '', '-', if(K8sPodName = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(K8sPodName, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(TraceId = '', '-', if(TraceId = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(TraceId, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(CardType = '', '-', if(CardType = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(CardType, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(GrpcStatusCode = 0, '-', toString(GrpcStatusCode)), ' ',
            if(AmountCents = 0, '-', toString(AmountCents)), ' ',
            if(Quantity = 0, '-', toString(Quantity)), ' ',
            if(ProductId = '', '-', if(ProductId = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(ProductId, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(LoyaltyLevel = '', '-', concat('"', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(LoyaltyLevel, '\\', '\\\\'), '"', '\\"'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'), '"')), ' ',
            Body) AS Line
FROM
(
    SELECT *, multiIf(ProductId != '', '1 cart, item added', AmountCents != 0 AND TraceId != '', '2 payment completed, with amount',
                      CardType != '', '3 payment completed, no amount', GrpcStatusCode != 0, '4 frontend, gRPC status',
                      ServiceName = 'email', '5 no field of the six, email', ServiceName = 'cart' AND startsWith(Body, ' '), '6 no field of the six, cart console line', '') AS kind
    FROM typed
)
WHERE kind != ''
ORDER BY kind, Timestamp, Line
LIMIT 1 BY kind
FORMAT Vertical
