-- Large run: what the dataset would expose if it were published. Not a publication: nothing is exported here.
-- The patterns of 01 are those of scripts/publish_scan.py (the check made before the small dataset was published),
-- applied to the message bodies of the source table for the dataset (Timestamp < 2025-09-23 00:29:24 UTC).
-- Samples are stored with digits replaced by N and long hexadecimal or base64 runs replaced by <BLOB>.
-- Run with: BENCH_DATASET=large python3 scripts/run_sql_file.py BENCH runs/large/sql/00_publication_concerns.sql runs/large/raw/publication

-- name: 01_pattern_counts_by_service
SELECT ServiceName, count() AS rows,
       countIf(match(Body, '-----BEGIN [A-Z ]*PRIVATE KEY-----')) AS private_key_block,
       countIf(match(Body, '\\b(AKIA|ASIA)[0-9A-Z]{16}\\b')) AS aws_access_key_id,
       countIf(match(Body, '\\bgh[pousr]_[A-Za-z0-9]{30,}\\b')) AS github_token,
       countIf(match(Body, '\\bxox[abprs]-[A-Za-z0-9-]{10,}')) AS slack_token,
       countIf(match(Body, '\\bAIza[0-9A-Za-z_-]{35}\\b')) AS google_api_key,
       countIf(match(Body, '\\beyJ[A-Za-z0-9_-]{10,}\\.eyJ[A-Za-z0-9_-]{10,}\\.[A-Za-z0-9_-]{10,}')) AS json_web_token,
       countIf(match(Body, '(?i)\\b(bearer|basic)\\s+[A-Za-z0-9+/=._-]{16,}')) AS bearer_or_basic_auth,
       countIf(match(Body, '(?i)(password|passwd|pwd|secret|api[_-]?key|access[_-]?key|auth[_-]?token|client[_-]?secret)["\']?\\s*[:=]\\s*["\']?[^\\s"\',;&]{4,}')) AS password_assignment,
       countIf(match(Body, '[a-z][a-z0-9+.-]*://[^/\\s:@]+:[^/\\s:@]+@')) AS url_with_credentials,
       countIf(match(Body, '[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\\.[A-Za-z0-9-]+)*\\.[A-Za-z]{2,}')) AS email_address,
       countIf(match(Body, '\\b(?:\\d{4}[- ]){3}\\d{1,7}\\b|\\b\\d{15,16}\\b')) AS card_number_like,
       countIf(match(Body, '(?i)cvv')) AS mentions_cvv,
       countIf(match(Body, '\\b(?:\\d{1,3}\\.){3}\\d{1,3}\\b')) AS ipv4_address,
       countIf(arrayExists(x -> NOT (startsWith(x, '10.') OR startsWith(x, '192.168.') OR startsWith(x, '127.') OR startsWith(x, '169.254.')
               OR startsWith(x, '0.') OR match(x, '^172\\.(1[6-9]|2[0-9]|3[01])\\.')), extractAll(Body, '\\b(?:\\d{1,3}\\.){3}\\d{1,3}\\b'))) AS public_ipv4_address,
       countIf(match(Body, '(?i)\\b[a-z0-9.-]+\\.(internal|local|svc|amazonaws\\.com|googleapis\\.com|azure\\.com|clickhouse\\.cloud|clickhouse-staging\\.com|clickhouse\\.com)\\b')) AS internal_hostname,
       countIf(match(Body, '\\+\\d{1,3}[ -]?\\(?\\d{2,4}\\)?[ -]?\\d{3,4}[ -]?\\d{3,4}\\b')) AS phone_like
FROM otel.otel_logs WHERE Timestamp < '2025-09-23 00:29:24'
GROUP BY ServiceName WITH TOTALS ORDER BY rows DESC
FORMAT TSVWithNames

-- name: 02_card_data_in_the_payment_service
-- Card numbers, verification codes and expiry dates of the load generator's payment requests: where they are (body,
-- attributes), how many, and whether the numbers pass the check digit test of real card numbers. Sample minute.
WITH LogAttributes['request.creditCard.creditCardNumber'] AS card,
     arrayMap(x -> toUInt8(reinterpretAsUInt8(x) - 48), arrayReverse(ngrams(replaceRegexpAll(card, '[^0-9]', ''), 1))) AS digits,
     arraySum(arrayMap((d, i) -> if(i % 2 = 0, if(d * 2 > 9, d * 2 - 9, d * 2), d), digits, arrayEnumerate(digits))) % 10 = 0 AS check_digit_ok
SELECT count() AS payment_rows,
       countIf(card != '') AS rows_with_card_number_attribute,
       countIf(card != '' AND position(Body, card) > 0) AS of_which_also_in_the_body,
       countIf(LogAttributes['request.creditCard.creditCardCvv'] != '') AS rows_with_cvv_attribute,
       countIf(LogAttributes['request.creditCard.creditCardExpirationYear'] != '') AS rows_with_expiry_attribute,
       uniqExactIf(card, card != '') AS distinct_card_numbers,
       countIf(card != '' AND check_digit_ok) AS rows_with_valid_check_digit,
       uniqExactIf(card, card != '' AND check_digit_ok) AS distinct_card_numbers_with_valid_check_digit,
       uniqExactIf(length(replaceRegexpAll(card, '[^0-9]', '')), card != '') AS distinct_lengths,
       topKIf(4)(substring(card, 1, 1), card != '') AS most_common_first_digits,
       countIf(match(Body, '(?i)creditCardNumber')) AS bodies_naming_the_card_number_field,
       countIf(match(Body, '(?i)cvv')) AS bodies_naming_the_cvv_field,
       countIf(LogAttributes['lastFourDigits'] != '') AS rows_with_last_four_digits
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:13:00' AND Timestamp < '2025-09-23 00:14:00' AND ServiceName = 'payment'
FORMAT Vertical

-- name: 03_card_data_templates
SELECT ServiceName, SeverityText, count() AS rows,
       topK(3)(substring(replaceRegexpAll(replaceRegexpAll(Body, '[0-9a-fA-F]{12,}|[A-Za-z0-9+/_=-]{24,}', '<BLOB>'), '[0-9]+', 'N'), 1, 300)) AS templates
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:13:00' AND Timestamp < '2025-09-23 00:14:00'
  AND (match(Body, '\\b(?:\\d{4}[- ]){3}\\d{1,7}\\b|\\b\\d{15,16}\\b') OR match(Body, '(?i)cvv'))
GROUP BY ServiceName, SeverityText ORDER BY rows DESC
FORMAT Vertical

-- name: 04_email_domains
SELECT lower(domain) AS domain, count() AS occurrences, uniqExact(address) AS distinct_addresses, arraySort(groupUniqArray(ServiceName)) AS services
FROM (SELECT ServiceName, arrayJoin(extractAll(Body, '[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\\.[A-Za-z0-9-]+)*\\.[A-Za-z]{2,}')) AS address,
             substring(address, position(address, '@') + 1) AS domain
      FROM otel.otel_logs WHERE Timestamp < '2025-09-23 00:29:24' AND position(Body, '@') > 0)
GROUP BY domain ORDER BY occurrences DESC LIMIT 40
FORMAT TSVWithNames

-- name: 05_postal_addresses_and_user_ids
SELECT ServiceName, count() AS rows,
       countIf(position(Body, 'streetAddress') > 0 OR position(Body, 'street_address') > 0) AS bodies_with_street_address,
       countIf(position(Body, 'zipCode') > 0 OR position(Body, 'zip_code') > 0) AS bodies_with_zip_code,
       countIf(match(Body, '(?i)user_?id')) AS bodies_naming_a_user_id,
       countIf(match(Body, '(?i)session_?id')) AS bodies_naming_a_session_id
FROM otel.otel_logs WHERE Timestamp >= '2025-09-23 00:13:00' AND Timestamp < '2025-09-23 00:14:00'
GROUP BY ServiceName ORDER BY rows DESC
FORMAT TSVWithNames

-- name: 06_templates_of_sensitive_looking_bodies
-- For the patterns of 01 that are not about cards or e-mail: what the matching bodies look like. Sample minute.
SELECT pattern, ServiceName, count() AS rows,
       topK(3)(substring(replaceRegexpAll(replaceRegexpAll(Body, '[0-9a-fA-F]{12,}|[A-Za-z0-9+/_=-]{24,}', '<BLOB>'), '[0-9]+', 'N'), 1, 240)) AS templates
FROM otel.otel_logs
ARRAY JOIN arrayFilter(x -> x != '', [
    if(match(Body, '-----BEGIN [A-Z ]*PRIVATE KEY-----|\\b(AKIA|ASIA)[0-9A-Z]{16}\\b|\\bgh[pousr]_[A-Za-z0-9]{30,}\\b|\\bxox[abprs]-[A-Za-z0-9-]{10,}|\\bAIza[0-9A-Za-z_-]{35}\\b'), 'key_or_token', ''),
    if(match(Body, '\\beyJ[A-Za-z0-9_-]{10,}\\.eyJ[A-Za-z0-9_-]{10,}\\.[A-Za-z0-9_-]{10,}'), 'json_web_token', ''),
    if(match(Body, '(?i)\\b(bearer|basic)\\s+[A-Za-z0-9+/=._-]{16,}'), 'bearer_or_basic_auth', ''),
    if(match(Body, '(?i)(password|passwd|pwd|secret|api[_-]?key|access[_-]?key|auth[_-]?token|client[_-]?secret)["\']?\\s*[:=]\\s*["\']?[^\\s"\',;&]{4,}'), 'password_assignment', ''),
    if(match(Body, '[a-z][a-z0-9+.-]*://[^/\\s:@]+:[^/\\s:@]+@'), 'url_with_credentials', ''),
    if(match(Body, '(?i)\\b[a-z0-9.-]+\\.(internal|local|svc|amazonaws\\.com|googleapis\\.com|azure\\.com|clickhouse\\.cloud|clickhouse-staging\\.com|clickhouse\\.com)\\b'), 'internal_hostname', ''),
    if(match(Body, '\\+\\d{1,3}[ -]?\\(?\\d{2,4}\\)?[ -]?\\d{3,4}[ -]?\\d{3,4}\\b'), 'phone_like', ''),
    if(arrayExists(x -> NOT (startsWith(x, '10.') OR startsWith(x, '192.168.') OR startsWith(x, '127.') OR startsWith(x, '169.254.')
               OR startsWith(x, '0.') OR match(x, '^172\\.(1[6-9]|2[0-9]|3[01])\\.')), extractAll(Body, '\\b(?:\\d{1,3}\\.){3}\\d{1,3}\\b')), 'public_ipv4_address', '')]) AS pattern
WHERE Timestamp >= '2025-09-23 00:13:00' AND Timestamp < '2025-09-23 00:14:00'
GROUP BY pattern, ServiceName ORDER BY pattern, rows DESC
FORMAT Vertical

-- name: 07_identifiers_of_the_environment
-- Values of the positional fields that name the environment the logs came from.
SELECT uniqExact(ResourceAttributes['k8s.node.name']) AS nodes, uniqExact(ResourceAttributes['k8s.pod.name']) AS pods,
       uniqExact(ResourceAttributes['k8s.namespace.name']) AS namespaces,
       arraySort(groupUniqArray(replaceRegexpAll(ResourceAttributes['k8s.node.name'], '-[a-z0-9]{8}-[a-z0-9]{4}$', '-<id>'))) AS node_name_shapes
FROM otel.otel_logs WHERE Timestamp >= '2025-09-23 00:13:00' AND Timestamp < '2025-09-23 00:14:00'
FORMAT Vertical

-- name: 08_password_assignments
-- The rows behind the two matches of the pattern password_assignment in 01 (all under the empty service name).
-- The value after the key is replaced before anything is stored.
SELECT ResourceAttributes['k8s.namespace.name'] AS namespace,
       replaceRegexpAll(ResourceAttributes['k8s.pod.name'], '-[a-z0-9]{5,10}(-[a-z0-9]{5})?$', '-<id>') AS pod_shape,
       SeverityText, length(Body) AS body_bytes,
       substring(replaceRegexpAll(replaceRegexpAll(replaceRegexpAll(Body,
           '(?i)((?:password|passwd|pwd|secret|api[_-]?key|access[_-]?key|auth[_-]?token|client[_-]?secret)["\']?\\s*[:=]\\s*["\']?)[^\\s"\',;&]{4,}', '\\1<VALUE>'),
           '[0-9a-fA-F]{12,}|[A-Za-z0-9+/_=-]{24,}', '<BLOB>'), '[0-9]+', 'N'), 1, 400) AS template
FROM otel.otel_logs
WHERE Timestamp < '2025-09-23 00:29:24' AND ServiceName = ''
  AND match(Body, '(?i)(password|passwd|pwd|secret|api[_-]?key|access[_-]?key|auth[_-]?token|client[_-]?secret)["\']?\\s*[:=]\\s*["\']?[^\\s"\',;&]{4,}')
FORMAT Vertical

-- name: 09_addresses_outside_private_ranges
-- IPv4 addresses in bodies that are not in a private range, by their first two numbers. 34.118.224.0/20 is the
-- range Google Kubernetes Engine uses by default for the services of a cluster (addresses inside a cluster).
-- Sample minute.
SELECT concat(splitByChar('.', address)[1], '.', splitByChar('.', address)[2], '.x.x') AS first_two_numbers,
       count() AS occurrences, uniqExact(address) AS distinct_addresses,
       countIf(isIPAddressInRange(address, '34.118.224.0/20')) AS in_the_default_service_range_of_the_platform,
       arraySort(groupUniqArray(ServiceName)) AS services
FROM (SELECT ServiceName, arrayJoin(extractAll(Body, '\\b(?:\\d{1,3}\\.){3}\\d{1,3}\\b')) AS address
      FROM otel.otel_logs
      WHERE Timestamp >= '2025-09-23 00:13:00' AND Timestamp < '2025-09-23 00:14:00' AND match(Body, '\\b(?:\\d{1,3}\\.){3}\\d{1,3}\\b'))
WHERE NOT (startsWith(address, '10.') OR startsWith(address, '192.168.') OR startsWith(address, '127.') OR startsWith(address, '169.254.')
           OR startsWith(address, '0.') OR match(address, '^172\\.(1[6-9]|2[0-9]|3[01])\\.'))
  AND isIPv4String(address)
GROUP BY first_two_numbers ORDER BY occurrences DESC LIMIT 15
FORMAT TSVWithNames

-- name: 10_user_ids
-- What the bodies that name a user id hold: a value in the form of a UUID, the placeholder of a message template
-- (the value is then in the attribute userId), or nothing. Sample minute.
SELECT ServiceName, count() AS rows,
       countIf(match(Body, '(?i)user_?id')) AS bodies_naming_a_user_id,
       countIf(match(Body, '(?i)user_?id\\W{1,3}[0-9a-f]{8}-[0-9a-f]{4}-')) AS of_which_with_a_value,
       countIf(match(Body, '(?i)user_?id\\W{1,3}\\{')) AS of_which_with_a_placeholder,
       countIf(match(Body, '(?i)user_?id') AND NOT match(Body, '(?i)user_?id\\W{1,3}[0-9a-f]{8}-[0-9a-f]{4}-')
               AND NOT match(Body, '(?i)user_?id\\W{1,3}\\{')) AS of_which_with_neither,
       uniqExactIf(extract(Body, '(?i)user_?id\\W{1,3}([0-9a-f]{8}-[0-9a-f-]{20,})'),
                   match(Body, '(?i)user_?id\\W{1,3}[0-9a-f]{8}-[0-9a-f]{4}-')) AS distinct_values_in_bodies,
       countIf(LogAttributes['userId'] != '') AS rows_with_the_attribute,
       uniqExactIf(LogAttributes['userId'], LogAttributes['userId'] != '') AS distinct_values_in_the_attribute
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:13:00' AND Timestamp < '2025-09-23 00:14:00'
GROUP BY ServiceName HAVING bodies_naming_a_user_id > 0 OR rows_with_the_attribute > 0 ORDER BY rows DESC
FORMAT TSVWithNames
