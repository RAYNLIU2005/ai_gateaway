# Unified Feishu Subjects Implementation Plan

> **历史实施计划**：保留当时的方案或步骤，不作为当前操作说明或待办。现行说明见[文档入口](../../gateway-design.md)。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Register groups and people in one three-field directory and require both approvals and object grants to reference it.

**Architecture:** Existing management and SQL paths retain their responsibilities. The subject key identifies a directory entry; the grant scope also includes the application and tenant.

**Tech Stack:** FastAPI, SQLAlchemy, PostgreSQL, Vue, TypeScript.

**Spec:** `docs/superpowers/specs/2026-11-27-feishu-subjects-design.md`

## Global Constraints

- No Feishu API calls, new execution route, alternate database path, or relaxation of Agent identity checks.
- Preserve historical records and do not activate grants for previously disabled or unregistered groups.

### Task 1: Management API, migration and execution policy

- [x] In `backend/tests/test_integration.py`, require `POST feishu-subjects` to return exactly the three directory fields, assert `/approvals` rejects unregistered people, and exercise scope isolation with real grants. Add a migration regression with legacy rows representing enabled/disabled groups and people. Run `make integration` and confirm the missing migration or endpoint causes failure.
- [x] Add `backend/migrations/010_feishu_subjects.sql`: backfill directory from the union of historic keys, revoke unmatched active group grants with audit, add both composite foreign keys, and drop `chat_groups`. Change `backend/gateway/db.py` runtime ACL to the new table.
- [x] Replace `ChatGroup` and `/groups` in `backend/gateway/admin/` and `schemas.py` with `FeishuSubject`, `FeishuSubjectCreate`, and `FeishuSubjectPatch`. Validate both subject types in `approval_service.py`. In `execution.py` remove only the old enable guard. In `admin/catalog.py`, join on the composite key and return `subject_name` for each type.
- [x] Run `make check-backend` and `make integration`; commit the verified backend module with its API and permission documentation.

### Task 2: Admin UI

- [x] Add API regression coverage in the frontend test suite for the paged subject filter and composite patch route. Run the corresponding Vitest test before implementation.
- [x] Update `frontend/src/lib/{contracts,api,access,navigation}.ts` and `router.ts`; replace `GroupsPage.vue` with `FeishuSubjectsPage.vue`. Update `components/ApprovalForm.vue` to use one type-filtered subject picker, preserving separate application and tenant inputs. Update `components/ObjectGrants.vue` and permission descriptions to use the common subject name without group status.
- [x] Run `make check` and `make integration`, check the full diff, then commit the verified frontend module and documentation.
