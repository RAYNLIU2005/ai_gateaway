# Direct Feishu Object Grants Implementation Plan

> **历史实施计划**：保留当时的方案或步骤，不作为当前操作说明或待办。现行说明见[文档入口](../../gateway-design.md)。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let owners grant multiple reviewed objects to a registered group or person without approval or free-text application/tenant entry.

**Architecture:** Add a scoped management write path that uses the existing grant table, uniqueness rule, audit transaction and SQL admission. Expose an owner-only scope list derived from valid execution-token metadata.

**Tech Stack:** FastAPI, SQLAlchemy, PostgreSQL, Vue, TypeScript.

**Spec:** `docs/superpowers/specs/2026-11-27-feishu-direct-object-grants-design.md`

## Global Constraints

- Keep existing approval and Agent execution behavior. No wildcard tenant, token secrets, or new execution route.
- Only owners may directly grant. Validate the whole batch and persist new grants with the audit event in one management transaction.

### Task 1: Direct-grant management API

- [x] Add PostgreSQL/OpenLDAP acceptance coverage in `backend/tests/test_integration.py` for `/object-grants/scopes` and `/feishu-subjects/{type}/{id}/object-grants`. Check `created`/`existing` counts, `approval_id is None`, matching and nonmatching scope, regrant after revoke, and atomic failure when audit is rejected. Run `make integration` with the new test selected to confirm the missing route breaks it.
- [x] Add `backend/migrations/011_direct_object_grants.sql` with `ALTER TABLE object_grants ALTER COLUMN approval_id DROP NOT NULL`. Update ORM and HTTP grant output types in `backend/gateway/admin/models.py` and `backend/gateway/schemas.py`.
- [x] Extract shared registration and active-grant upsert to `backend/gateway/admin/grant_service.py`, used by both the approval service and owner-only handlers in `backend/gateway/admin/permissions.py`. Validate active scope and insert `grant.direct_created` in the same mutation transaction. Include it in permission history.
- [x] Update contract, permission matrix, and migration instructions. Run `make check-backend` and `make integration`; commit only the verified backend module and related docs.

### Task 2: Subject row action and batch dialog

- [x] Add frontend API and scope-selection regression tests; run Vitest to verify they fail for the missing feature.
- [x] Add `frontend/src/components/DirectObjectGrantForm.vue` and invoke it from `FeishuSubjectsPage.vue` gated by a dedicated owner ability. Use `/objects` pagination with selected rows held across pages, scope-list auto-selection only when unique, and created/existing feedback after saving. Expose the direct-grant source in `PermissionsPage.vue`.
- [x] Run `make check` and `make integration`; commit the frontend module and finish without merging, pushing or deploying.
