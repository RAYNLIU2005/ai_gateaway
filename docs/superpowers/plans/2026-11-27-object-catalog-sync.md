# Object Catalog Sync Implementation Plan

> **For agentic workers:** Execute task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Discover business tables and views automatically and show whom each object is granted to.

**Architecture:** One backend worker per deployment interval reads only PostgreSQL relation metadata, replacing a management database snapshot atomically. The catalog and grant detail APIs read only the management database; registration, approvals, and execution admission stay independent.

**Tech Stack:** PostgreSQL, Psycopg, FastAPI, SQLAlchemy, Vue.

**Spec:** User-approved design in this chat: startup attempt, configurable 15-minute default, no automatic registration, effective grants by default, last snapshot survives failures.

## Task 1: Scheduled snapshot and catalog API

- [x] Add real dual-database acceptance for startup discovery, overlapping workers, failure retention, object removal, and missing registered objects; prove the new API fails before implementation.
- [x] Implement `gateway.catalog` and the migration for `catalog_objects` and `catalog_sync_state`. Wire worker lifecycle into `gateway.main`, `GATEWAY_CATALOG_SYNC_INTERVAL_SECONDS` into settings, and add paginated `GET /api/admin/object-catalog` without changing `/api/admin/objects`.
- [x] Update operational and API documentation, run backend checks and integration, then commit the module.

## Task 2: Per-object grants and directory UI

- [ ] Add real integration cases for application, tenant, and object scoping and effective/disabled/revoked statuses. Add frontend tests for qualified names and request filters.
- [ ] Add paginated `GET /api/admin/object-catalog/grants`, and connect the directory to snapshot status and a row-level authorization detail panel. Preserve the approved-only picker.
- [ ] Update role/API acceptance documentation and run `make check` and `make integration`; commit the module.
