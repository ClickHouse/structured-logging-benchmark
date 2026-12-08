SELECT
    K8sNodeName AS node,
    K8sPodName AS pod,
    ServiceName AS service,
    countIf(SeverityText = 'error') AS errors,
    countIf(SeverityText = 'warn') AS warnings
FROM bench.logs_structured
WHERE Timestamp >= '2026-12-02 23:00:00' AND Timestamp < '2026-12-03 04:00:00'
  AND K8sNamespace = 'otel-demo'
  AND SeverityText IN ('error', 'warn')
GROUP BY node, pod, service
ORDER BY errors + warnings DESC, node, pod, service
LIMIT 20
