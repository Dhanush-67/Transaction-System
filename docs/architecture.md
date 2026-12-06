# System Overview

## Order Service

### Responsibilities

- Place an order
- Track an order
- Cancel an order
- Coordinate Payment Service
- Coordinate Inventory Service
- Handle workflow failures and compensation

### Data

- id
- customer_id
- amount
- products[]
- status

### Endpoints

- POST /orders
- GET /orders/{id}

### Order Statuses

- PENDING
- COMPLETED
- FAILED
- PENDING_COMPENSATION

---

## Payment Service

### Responsibilities

- Process payment for an order
- Track payment status
- Refund successful payments

### Data

- payment_id
- order_id
- status
- amount

### Endpoints

- POST /payments
- GET /payments/{id}
- POST /payments/{payment_id}/refund

### Payment Statuses

- PROCESSING
- SUCCEEDED
- FAILED
- REFUNDED

---

## Inventory Service

### Responsibilities

- Track inventory
- Check availability
- Reserve items
- Commit reservations
- Release reservations

### Data

#### Inventory Item

- product_id
- available_quantity
- reserved_quantity

#### Reservation

- reservation_id
- product_id
- order_id
- quantity
- status

### Endpoints

- GET /items/{id}
- POST /reservations
- POST /reservations/{reservation_id}/commit
- POST /reservations/{reservation_id}/release

### Reservation Statuses

- RESERVED
- COMMITTED
- RELEASED

---

# Transaction Architecture

The Order Service acts as the orchestrator for the transaction.

This follows an orchestrated Saga pattern. Each service owns its own data, and the Order Service coordinates the workflow and triggers compensating actions when later steps fail.

- Order Service owns order and workflow state
- Payment Service owns payment state
- Inventory Service owns inventory and reservation state

## Happy Path

1. Client sends POST /orders
2. Order Service creates an order with status PENDING
3. Order Service asks Inventory Service to reserve the requested item
4. Inventory Service creates a RESERVED reservation
5. Order Service asks Payment Service to process payment
6. Payment Service returns SUCCEEDED
7. Order Service asks Inventory Service to commit the reservation
8. Inventory Service marks the reservation COMMITTED and reduces available stock
9. Order Service marks the order COMPLETED

```text
Client
  ↓
Order Service
  ↓
Create PENDING order
  ↓
Inventory Service
  ↓
Reserve inventory
  ↓
Payment Service
  ↓
Process payment
  ↓
Inventory Service
  ↓
Commit reservation
  ↓
Order = COMPLETED
```

# Failure and Compensation Flow

```text
Create order
    ↓
Reserve inventory
    ├─ service unavailable → FAILED
    ├─ reservation rejected → FAILED
    ↓
Process payment
    ├─ service unavailable
    │     ↓
    │   release reservation
    │     ├─ success → FAILED
    │     └─ failure → PENDING_COMPENSATION
    │
    ├─ payment failed
    │     ↓
    │   release reservation
    │     ├─ success → FAILED
    │     └─ failure → PENDING_COMPENSATION
    │
    └─ payment succeeded
          ↓
       Commit reservation
          ├─ success → COMPLETED
          │
          ├─ known failure
          │     ↓
          │   refund payment
          │     ↓
          │   release reservation
          │     ├─ both succeed → FAILED
          │     └─ cleanup incomplete → PENDING_COMPENSATION
          │
          └─ request outcome unknown
                ↓
          PENDING_COMPENSATION
```

# Compensation Rules

A compensating action reverses an earlier successful step when a later step fails.

```text
Reserve inventory → Release reservation
Successful payment → Refund payment
```

An order is marked FAILED only when the workflow has failed and all required cleanup has completed.

An order is marked PENDING_COMPENSATION when the workflow has failed but some cleanup is still unresolved.

Examples:

```text
Payment failed
Reservation released successfully
→ FAILED
```

```text
Payment succeeded
Inventory commit failed
Payment refunded
Reservation released
→ FAILED
```

```text
Payment succeeded
Inventory commit failed
Refund succeeded
Reservation release failed
→ PENDING_COMPENSATION
```

```text
Commit request times out and the Order Service cannot determine whether the reservation was committed
→ PENDING_COMPENSATION
```

## Recovery Architecture (RabbitMQ)

### Architecture Flow

```text
Order Service
    |
    | Order enters PAYMENT_UNKNOWN
    | or PENDING_COMPENSATION
    |
    | Publish {order_id, retry_count: 0}
    v
RabbitMQ: Main Queue (order_recovery)
    |
    | Delivers recovery job
    v
Recovery Worker
    |
    | Query PostgreSQL for latest order status
    | Run existing recovery functions
    |
    +-- COMPLETED / FAILED
    |       |
    |       v
    |   ACK original message
    |   (Recovery complete)
    |
    +-- Still unresolved
            |
            +-- Retry count < 5
            |       |
            |       v
            |   RabbitMQ: Retry Queue
            |   (order_recovery_retry)
            |       |
            |       | Wait 10 seconds (TTL)
            |       | Dead-letter back to main queue
            |       v
            |   Main Queue -> Recovery Worker
            |
            +-- Retry count >= 5
                    |
                    v
                RabbitMQ: Dead-Letter Queue
                (order_recovery_dlq)
                    |
                    v
                Await manual investigation
```

### Key Components

**Order Service (Producer)**

- Saves order status in PostgreSQL.
- Publishes recovery jobs containing `order_id` and optionally `retry_count`.
- Uses persistent messages and publisher confirmations.

**RabbitMQ**

- `order_recovery`: Main queue for recovery jobs.
- `order_recovery_retry`: Holds failed recovery jobs for 10 seconds before routing them back.
- `order_recovery_dlq`: Holds jobs that exhaust their retry limit.

**Recovery Worker (Consumer)**

- Consumes recovery jobs from the main queue.
- Queries PostgreSQL for the latest order state.
- Calls `resolve_unknown_payment()` or `recover_compensation()`.
- ACKs successfully resolved jobs.
- Publishes unfinished jobs to the retry queue.
- Moves jobs to the DLQ after 5 unsuccessful attempts.

## Transaction System — Recovery Architecture

```mermaid
flowchart TD
    A["Order Service<br/>Atomically updates order + creates outbox event"]
    B[("PostgreSQL<br/>Orders + Outbox Events")]
    C["Outbox Publisher<br/>Polls unpublished events"]
    D["RabbitMQ<br/>Main Recovery Queue"]
    E["Recovery Worker<br/>Queries PostgreSQL and attempts recovery"]
    F["Completed<br/>ACK message"]
    G["Unresolved<br/>Delayed Retry Queue"]
    H["Dead-Letter Queue<br/>Retries exhausted"]

    A --> B
    B --> C
    C --> D
    D --> E
    E -->|Recovered| F
    E -->|Retry needed| G
    G -->|TTL expires| D
    E -->|Max retries reached| H
```

### Key Concepts

- **Transactional Outbox:** The order update and outbox event are committed in one PostgreSQL transaction.
- **Outbox Publisher:** Reads unpublished events, sends them to RabbitMQ, and marks them published after confirmation.
- **Recovery Worker:** Consumes recovery jobs and attempts to resolve the order.
- **Delayed Retry Queue:** Holds unresolved jobs temporarily before returning them to the main queue.
- **Dead-Letter Queue (DLQ):** Stores jobs that exhaust their retry limit.
- **Idempotency:** Duplicate messages can be processed safely without repeating completed operations.

# Containerized Architecture (Docker Compose)

The entire transaction system is containerized using Docker and orchestrated through Docker Compose.

Each microservice has its own Docker image to support independent development and deployment. The Order API, Recovery Worker, Outbox Publisher, and Order Migration container share the same Order Service image but execute different startup commands.

## System Architecture

```mermaid
flowchart TD
    Client[Client]

    subgraph Docker["Docker Compose Network"]
        O["Order Service :8001"]
        P["Payment Service :8003"]
        I["Inventory Service :8002"]

        subgraph PG["PostgreSQL Container :5432"]
            ODB[("order_db")]
            PDB[("payment_db")]
            IDB[("inventory_db")]
        end

        OP["Outbox Publisher"]
        W["Recovery Worker"]

        subgraph RMQ["RabbitMQ Container :5672"]
            MQ["Main Recovery Queue"]
            RQ["Delayed Retry Queue"]
            DLQ["Dead-Letter Queue"]
        end

        O -->|HTTP| P
        O -->|HTTP| I

        O --> ODB
        P --> PDB
        I --> IDB

        ODB -->|Poll unpublished events| OP
        OP -->|Publish recovery job| MQ
        MQ -->|Deliver job| W

        W -->|Query and update order| ODB
        W -->|HTTP| P
        W -->|HTTP| I

        W -->|Unresolved| RQ
        RQ -->|TTL expires| MQ
        W -->|Retries exhausted| DLQ
        W -.->|ACK| MQ
    end

    Client -->|HTTP :8001| O

    PV[("postgres_data volume")]
    RV[("rabbitmq_data volume")]

    PG --- PV
    RMQ --- RV
```

## Docker Images and Containers

```mermaid
flowchart TD
    OI["Order Service Image"]
    PI["Payment Service Image"]
    II["Inventory Service Image"]
    PGI["Official PostgreSQL Image"]
    RMI["Official RabbitMQ Image"]

    OI --> O["Order API"]
    OI --> OM["Order Migration"]
    OI --> W["Recovery Worker"]
    OI --> OP["Outbox Publisher"]

    PI --> P["Payment API"]
    PI --> PM["Payment Migration"]

    II --> I["Inventory API"]
    II --> IM["Inventory Migration"]

    PGI --> PG["PostgreSQL"]
    RMI --> RMQ["RabbitMQ"]
```

- 3 custom application images
- 2 official infrastructure images
- 7 long-running containers
- 3 short-lived migration containers

## Container Startup Dependency Flow

```mermaid
flowchart TD
    PG["PostgreSQL"]
    RMQ["RabbitMQ"]

    PG -->|Health check passes| OM["Order Migration"]
    PG -->|Health check passes| PM["Payment Migration"]
    PG -->|Health check passes| IM["Inventory Migration"]

    OM -->|Exit code 0| O["Order API"]
    PM -->|Exit code 0| P["Payment API"]
    IM -->|Exit code 0| I["Inventory API"]

    P -->|Started| O
    I -->|Started| O

    OM -->|Exit code 0| W["Recovery Worker"]
    OM -->|Exit code 0| OP["Outbox Publisher"]

    RMQ -->|Healthy| W
    RMQ -->|Healthy| OP

    P -->|Started| W
    I -->|Started| W
```

### Startup Guarantees

- PostgreSQL must pass its health check before migrations begin.
- Migration containers apply Alembic migrations and exit.
- Application containers wait for their required migrations to complete successfully.
- The Recovery Worker and Outbox Publisher wait for RabbitMQ to become healthy.
- The Order API does not depend on RabbitMQ availability because recovery events are persisted using the transactional outbox pattern.
- Payment and Inventory API dependencies currently guarantee startup order, not application readiness.

## Container Networking

Docker Compose creates a shared network and provides DNS-based service discovery.

| Service           | Internal Address       |
| ----------------- | ---------------------- |
| Order Service     | order-service:8001     |
| Payment Service   | payment-service:8003   |
| Inventory Service | inventory-service:8002 |
| PostgreSQL        | postgres:5432          |
| RabbitMQ          | rabbitmq:5672          |

Service addresses are injected through environment variables instead of being hardcoded into application source code.

Published host ports are used for local development and debugging. Internal container-to-container communication does not require published ports.

## Persistent Storage

| Volume        | Container Mount Path     | Purpose                                                        |
| ------------- | ------------------------ | -------------------------------------------------------------- |
| postgres_data | /var/lib/postgresql/data | Persists database records and schemas                          |
| rabbitmq_data | /var/lib/rabbitmq        | Persists broker state, durable queues, and persistent messages |

Named volumes allow stored data to survive container removal and recreation.

PostgreSQL initialization scripts create the three service databases when the PostgreSQL data directory is first initialized. Alembic migration containers manage their respective database schemas.

## Key Architectural Concepts

- **Independent Images:** Each microservice has its own independently buildable image.
- **Image Reuse:** Multiple containers can execute different processes from the same image.
- **Service Discovery:** Docker DNS resolves service names to container IP addresses.
- **Environment-Based Configuration:** Application code is independent of deployment-specific addresses and credentials.
- **Persistent Volumes:** Database and message broker data survive container recreation.
- **Health Checks:** Infrastructure readiness is verified before dependent containers start.
- **Dedicated Migration Containers:** Database migrations are separated from application startup, avoiding concurrent migrations when scaling application replicas.
- **Transactional Outbox:** Recovery events remain durable even when RabbitMQ is unavailable.
- **Asynchronous Recovery:** RabbitMQ delivers recovery jobs independently of the original HTTP request.

## Starting the System

After configuring the required environment variables:

```bash
docker compose up -d --build
```

Inspect container status:

```bash
docker compose ps -a
```

Stop the system while preserving persistent data:

```bash
docker compose down
```
