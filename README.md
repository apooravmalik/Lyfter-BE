# Lyftr AI - Containerized Webhook API

This project implements a production-style FastAPI service for ingesting WhatsApp-like messages exactly once, featuring HMAC-SHA256 signature validation, structured logging, database persistence (SQLite), and observability via Prometheus metrics and filtration endpoints.

---

## 🛠️ Setup Used

This project was developed using **VSCode + Gemini**.

---

## 🏃 How to Run

This application is containerized using Docker and Docker Compose.

### Prerequisites

* Docker Engine
* Docker Compose (V1 or V2 - V2 is assumed via the `docker compose` command)

### Environment Variables

The application requires the `WEBHOOK_SECRET` environment variable to be set. The evaluation script will use `"testsecret"`.

```bash
# Set the environment variable in your terminal session
export WEBHOOK_SECRET="a_secure_random_key_for_prod"
export DATABASE_URL="sqlite:////data/app.db"
````

### Build and Start

Use the provided `Makefile` targets to manage the service:

| Command | Action | URL |
| :--- | :--- | :--- |
| `make up` | Builds the image and starts the container in detached mode. | `http://localhost:8000` |
| `make down` | Stops and removes containers, networks, and the DB volume. | N/A |
| `make logs` | Follows the structured JSON logs for the `api` service. | N/A |
| `make test` | Runs the Pytest suite against the application logic. | N/A |

-----

## 🔗 How to Hit Endpoints

The service runs on `http://localhost:8000`.

### 1\. Webhook Ingestion (`POST /webhook`)

Ingests messages with required signature validation.

  * **URL:** `POST http://localhost:8000/webhook`
  * **Headers:**
      * `Content-Type: application/json`
      * `X-Signature: <hex HMAC-SHA256 of raw body using WEBHOOK_SECRET>`
  * **Body (Example, compact JSON required for signing):**
    ```json
    {"message_id":"m1","from":"+919876543210","to":"+14155550100","ts":"2025-01-15T10:00:00Z","text":"Hello"}
    ```
  * **Success Response (200):** `{"status": "ok"}` (also returned for duplicates - idempotency)
  * **Failure Responses:** `401 Unauthorized` (Invalid Signature) or `422 Unprocessable Entity` (Invalid Payload)

### 2\. Message Listing (`GET /messages`)

Lists messages with filtering and pagination.

  * **URL:** `GET http://localhost:8000/messages?limit=2&from=+919876543210`
  * **Query Params:** `limit`, `offset`, `from` (exact match), `since` (ISO-8601, `ts >= since`), `q` (text substring search)

### 3\. Analytics (`GET /stats`)

Provides aggregated information about messages and senders.

  * **URL:** `GET http://localhost:8000/stats`
  * **Response includes:** `total_messages`, `senders_count`, `messages_per_sender` (top 10), `first_message_ts`, `last_message_ts`

### 4\. Observability (`GET /metrics`, `/health/live`, `/health/ready`)

  * **Liveness:** `GET http://localhost:8000/health/live` (Always returns 200)
  * **Readiness:** `GET http://localhost:8000/health/ready` (Returns 200 if DB is ready and `WEBHOOK_SECRET` is set)
  * **Metrics:** `GET http://localhost:8000/metrics` (Prometheus text format)

-----

## 💡 Design Decisions

### HMAC Signature Verification

The HMAC signature verification is implemented as an asynchronous FastAPI dependency (`verify_signature` in `app/utils.py`). This ensures:

  * **Security:** Signature validation runs **before** deserialization and business logic, preventing CPU work on unauthorized requests.
  * **Integrity:** We use `hmac.compare_digest` for constant-time comparison to mitigate potential timing attacks.

### Pagination Contract

The `/messages` endpoint uses standard `limit` and `offset` query parameters. The response adheres to the contract by always returning:

  * `data`: The paginated list of messages.
  * `total`: The total count of matching records **ignoring pagination**, which is critical for front-end clients to display the correct number of pages.
  * The default ordering is deterministic: `ORDER BY ts ASC, message_id ASC`.

### /stats and Metrics Implementation

  * **`/stats`:** The aggregation logic is performed in a single request using SQLAlchemy's aggregate functions (`func.count`, `func.min`, `func.max`, `distinct`, `group_by`) to ensure efficiency for thousands of rows.
  * **`/metrics`:** This optional endpoint uses the `prometheus_client` library to expose metrics in the required text format.
      * **Tracking:** Metrics collection is implemented in middleware (for `http_requests_total` and latency) and directly in the `/webhook` route (for `webhook_requests_total`) to accurately track different failure outcomes (`created`, `duplicate`, `invalid_signature`, etc.).

---

## 📈 Future Prospects for Scalability

While the current architecture meets all constraints (SQLite only, single service), several key areas can be improved for production-level scalability and performance:

### 1\. Database Migration

The most significant bottleneck is **SQLite**. For true scalability, the database must be migrated:

  * **PostgreSQL/MySQL:** Use a robust, external database engine to support high concurrency, larger data volumes, and replication.
  * **FastAPI Database Async:** Transitioning to an async database driver (e.g., `asyncpg` for Postgres) would allow the FastAPI application to maintain high throughput by preventing database I/O from blocking the event loop.

### 2\. Introducing a Caching Layer

To drastically improve performance for read-heavy endpoints like `/stats` and popular filtered queries on `/messages`:

  * **Redis Cache:** Implement Redis to cache the results of `/stats` and frequently requested `/messages` pages. The `/stats` endpoint could be cached for a short period (e.g., 60 seconds) as it doesn't need real-time accuracy.

### 3\. Decoupling Webhook Processing

To handle spikes in message traffic, the immediate database write in `/webhook` should be replaced with a queuing system:

  * **Asynchronous Queue (e.g., Redis Queue/Celery):** The `/webhook` endpoint would validate the signature and payload, immediately push the message to a queue (e.g., Kafka or RabbitMQ), log the event, and return 200. A separate worker process would then consume the queue and handle the idempotent database insertion. This keeps the API response time low and the service highly resilient to load.

<!-- end list -->