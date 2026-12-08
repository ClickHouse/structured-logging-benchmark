-- Content checks. Each statement returns one row: rows, row_fingerprint_sum, other_fields_fingerprint_sum.
-- All three values must equal the ones in runs/large/reproduce/manifest.json for both tables: the structured
-- table's columns, and the fields parsed back out of every log line, are then the same fourteen values per record.
-- The statements are those of runs/large/sql/03_structured.sql (03) and runs/large/sql/02_unstructured.sql (04).

-- name: structured_fingerprint
SELECT
    count() AS rows,
    sum(cityHash64(Timestamp, ServiceName, SeverityText, TraceId, Body)) AS row_fingerprint_sum,
    sum(cityHash64(K8sNamespace, K8sNodeName, K8sPodName, CardType, GrpcStatusCode, AmountCents, Quantity,
                   ProductId, LoyaltyLevel)) AS other_fields_fingerprint_sum
FROM bench.logs_structured

-- name: unstructured_round_trip
WITH
    extractGroups(Line, '(?s)^(\\S+) (\\S+) (\\S+) (\\S+) (\\S+) (\\S+) (\\S+) (\\S+) (\\S+) (\\S+) (\\S+) (-|"(?:[^"\\\\]|\\\\.)*") (.*)$') AS g,
    arrayMap(x -> if(x = '-', '', x), g) AS f,
    x -> replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(x,
            '\\\\', '\0'), '\\s', ' '), '\\t', '\t'), '\\n', '\n'), '\\r', '\r'), '\\-', '-'), '\0', '\\') AS untok,
    x -> replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(substring(x, 2, length(x) - 2),
            '\\\\', '\0'), '\\"', '"'), '\\t', '\t'), '\\n', '\n'), '\\r', '\r'), '\0', '\\') AS unquote
SELECT
    count() AS rows,
    countIf(length(g) != 13) AS unparsed_lines,
    sum(cityHash64(Timestamp, untok(f[2]), untok(f[1]), untok(f[6]), g[13])) AS row_fingerprint_sum,
    sum(cityHash64(untok(f[3]), untok(f[4]), untok(f[5]), untok(f[7]), toUInt16OrZero(f[8]), toUInt32OrZero(f[9]),
                   toUInt64OrZero(f[10]), untok(f[11]), if(g[12] = '-', '', unquote(g[12])))) AS other_fields_fingerprint_sum
FROM bench.logs_unstructured
