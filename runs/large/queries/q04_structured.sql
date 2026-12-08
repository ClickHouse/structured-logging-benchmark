SELECT
    K8sNodeName AS node,
    K8sPodName AS pod,
    ServiceName AS service,
    countIf(SeverityText = 'error') AS errors,
    countIf(SeverityText = 'warn') AS warnings
FROM bench.logs_structured
WHERE Timestamp >= '2025-09-23 00:12:18' AND Timestamp < '2025-09-23 00:15:18'
  AND K8sNamespace = 'otel-demo'
  AND SeverityText IN ('error', 'warn')
GROUP BY node, pod, service
ORDER BY errors + warnings DESC, node, pod, service
LIMIT 20
