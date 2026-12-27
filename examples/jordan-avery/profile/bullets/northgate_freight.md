# Northgate Freight, Software Engineer (Jul 2022 to now)

What the system is: an order-routing service that assigns each order to a warehouse. Never called: a data platform.

### 1. Order routing (always on the page)

Cut order-routing latency by **35% (1.4s to 0.9s)** by batching inventory lookups in a **Java and Spring Boot** service that assigns orders to 40 warehouses

- Shows: latency, backend services, SQL, batching, microservices
- May also say: PostgreSQL, REST APIs, integration tests, code reviews
- Facts and source: p95 over two weeks before and after; context/northgate_notes.md
- Limits: I owned the batching; a teammate wrote the cache

### 2. Event consumers

Prevented lost orders during outages by making **Apache Kafka** consumers idempotent and replayable, with **zero lost orders in 12 months**

- Shows: event-driven architecture, reliability, distributed systems, fault tolerance
- May also say: retries, dead-letter queue, data consistency
- Facts and source: context/northgate_notes.md

### 3. Alerting

Halved false pages **(22 to 11 a week)** for a 6-person on-call rotation by replacing fixed thresholds with rate-based **Prometheus** alerts

- Shows: observability, monitoring, on-call, reliability
- May also say: Grafana dashboards, runbooks, incident response

### 4. Carrier onboarding (not on the master)

Shortened carrier onboarding from **3 weeks to 4 days** by designing a REST API and validation layer that 14 carriers use to send rates

- Shows: API design, third-party integrations, stakeholders, design documents
- May also say: OpenAPI, documentation, cross-functional work with operations
- Facts and source: context/northgate_notes.md
