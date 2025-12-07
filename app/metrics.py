# /app/metrics.py

from prometheus_client import Counter, Histogram, generate_latest

# --- Metric Definitions ---

# 1. Counter for total HTTP requests (Required)
# Labels: path, status
HTTP_REQUESTS_TOTAL = Counter(
    'http_requests_total',
    'Total HTTP requests received',
    ['path', 'status']
)

# 2. Counter for webhook processing outcomes (Required)
# Labels: result (e.g., created, duplicate, invalid_signature, validation_error)
WEBHOOK_REQUESTS_TOTAL = Counter(
    'webhook_requests_total',
    'Total webhook messages processed by outcome',
    ['result']
)

# 3. Latency measurement (Required)
# We use a Histogram for bucketed latency. Units are milliseconds (ms).
REQUEST_LATENCY_MS = Histogram(
    'request_latency_ms',
    'Request latency in milliseconds',
    ['path'],
    buckets=[10, 50, 100, 500, 1000, 5000, float('inf')]
)

def get_metrics_content() -> bytes:
    """Returns the Prometheus metrics in the text exposition format."""
    return generate_latest()