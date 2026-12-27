# EXAMPLE, not read by tailorsmith: copy this form, one file per job or project

Name the file after the entry, for example `acme_corp.md`. Best bullet first. Every line here is approved: a tailored resume may use it as it is or reword it around its facts.

## Entry: Acme Corp, Software Engineer (Jun 2023 to now)

What the system is: an order-routing service for 40 warehouses. Never called: a data platform.

### 1. Order routing (always on the page)

Cut order-routing time by **35% (1.4s to 0.9s)** by batching inventory lookups in a **Java** and **PostgreSQL** service used by 40 warehouses

- Shows: latency, backend services, SQL, batching
- May also say: Spring Boot, REST APIs, integration tests, code review
- Facts and source: p95 over two weeks before and after, Grafana; `context/acme_review_2024.md`
- Limits: I owned the batching, a teammate wrote the cache

### 2. Alerting

Halved false pages for a 6-person on-call rotation by replacing fixed thresholds with rate-based alerts in Prometheus

- Shows: observability, on-call, reliability
- May also say: incident response, runbooks
- Facts and source: 22 to 11 pages a week, March to May 2024
