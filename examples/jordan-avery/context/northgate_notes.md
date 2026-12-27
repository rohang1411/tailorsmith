# Notes on my work at Northgate Freight

2023-03. Routing: p95 went from 1.4 s to 0.9 s after the batching change (two weeks before and after). The service runs on ECS behind a load balancer. PostgreSQL holds inventory; the slow part was one query per warehouse. I added an index and moved to one query per batch. Integration tests with Testcontainers.

2023-09. Outage at the message broker. Orders were read twice and some never. I made the consumers idempotent (order id as key), added a dead-letter queue and a replay command. No lost orders since, 12 months on.

2024-02. Alerts. 22 false pages a week before, 11 after. Wrote the runbooks the rotation uses now.

2024-06. Carrier onboarding. Wrote the design document, reviewed it with operations and two carriers. REST API with an OpenAPI description. 14 carriers. Onboarding went from about 3 weeks to 4 days. Rate files used to come by e-mail.

Also: rotated secrets into AWS Secrets Manager; helped move two cron jobs to EventBridge schedules; reviewed most pull requests of our intern.
