"""Versioned, machine-readable contract for the authenticated tenant API.

The compatibility application remains Flask while durable endpoint contracts
are stabilized and selected route groups move to FastAPI. Keeping this OpenAPI
document in source control makes request/response shapes, authentication and
pagination independently reviewable throughout that incremental migration.
"""

from __future__ import annotations

from typing import Any


API_VERSION = "1.0.0"


def _response(description: str, schema: dict[str, Any] | None = None) -> dict[str, Any]:
    content = {"application/json": {"schema": schema or {"type": "object"}}}
    return {"description": description, "content": content}


def _operation(summary: str, *, tags: list[str], auth: bool = True,
               request_schema: dict[str, Any] | None = None,
               success_code: str = "200", success_schema: dict[str, Any] | None = None,
               extra_responses: dict[str, Any] | None = None,
               parameters: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    operation: dict[str, Any] = {
        "summary": summary,
        "tags": tags,
        "responses": {
            success_code: _response("Successful response.", success_schema),
            "400": {"$ref": "#/components/responses/BadRequest"},
            "401": {"$ref": "#/components/responses/Unauthorized"},
            "429": {"$ref": "#/components/responses/RateLimited"},
            "503": {"$ref": "#/components/responses/Unavailable"},
        },
    }
    if auth:
        operation["security"] = [{"bearerAuth": []}]
    if request_schema is not None:
        operation["requestBody"] = {
            "required": True,
            "content": {"application/json": {"schema": request_schema}},
        }
    if parameters:
        operation["parameters"] = parameters
    if extra_responses:
        operation["responses"].update(extra_responses)
    return operation


def openapi_document() -> dict[str, Any]:
    """Return the stable OpenAPI 3.1 contract for `/api/v1` only.

    Legacy `/api/risk` endpoints intentionally remain out of this document:
    they are synthetic demo routes and must not be mistaken for tenant APIs.
    """
    schema_ref = lambda name: {"$ref": f"#/components/schemas/{name}"}
    parameter_ref = lambda name: {"$ref": f"#/components/parameters/{name}"}
    error = {"$ref": "#/components/schemas/Error"}
    pagination_parameters = [parameter_ref("Page"), parameter_ref("Limit")]
    idempotency_parameters = [parameter_ref("IdempotencyKey")]
    paths: dict[str, Any] = {
        "/api/v1/auth/register": {
            "post": _operation("Bootstrap a local organization administrator.", tags=["authentication"], auth=False,
                               request_schema=schema_ref("RegistrationRequest"), success_code="201", success_schema=schema_ref("TokenResponse"),
                               extra_responses={"409": _response("Email or organization slug already exists.", error)}),
        },
        "/api/v1/auth/login": {
            "post": _operation("Obtain a short-lived bearer token.", tags=["authentication"], auth=False,
                               request_schema=schema_ref("LoginRequest"), success_schema=schema_ref("TokenResponse")),
        },
        "/api/v1/auth/me": {"get": _operation("Get the active tenant membership.", tags=["authentication"], success_schema=schema_ref("Principal"))},
        "/api/v1/members": {
            "get": _operation("List active organization memberships.", tags=["members"], success_schema=schema_ref("MemberList")),
            "post": _operation("Grant an existing account a tenant role.", tags=["members"], request_schema=schema_ref("MembershipRequest"), success_code="201", success_schema=schema_ref("Member"), extra_responses={"403": _response("Administrator role is required.", error), "409": _response("Membership already exists.", error)}),
        },
        "/api/v1/members/{user_id}": {
            "patch": _operation("Change a membership role.", tags=["members"], request_schema=schema_ref("RoleUpdateRequest"), success_schema=schema_ref("Member"), extra_responses={"403": _response("Administrator role is required.", error), "404": _response("Membership was not found.", error)}),
            "delete": _operation("Revoke a membership.", tags=["members"], success_code="204", success_schema={}),
        },
        "/api/v1/ingestions/merchant-days": {
            "post": _operation("Atomically ingest validated merchant-day observations.", tags=["ingestion"], request_schema=schema_ref("MerchantDayIngestionRequest"), success_code="201", success_schema=schema_ref("IngestionBatch"), extra_responses={"409": _response("Idempotency conflict.", error), "422": _response("Observation validation failed.", error)}, parameters=idempotency_parameters),
        },
        "/api/v1/ingestions/merchant-days/csv": {
            "post": {
                **_operation("Ingest a UTF-8 merchant-day CSV.", tags=["ingestion"], success_code="201", success_schema=schema_ref("IngestionBatch"), extra_responses={"409": _response("Idempotency conflict.", error), "422": _response("CSV validation failed.", error)}, parameters=idempotency_parameters),
                "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {"type": "object", "required": ["file"], "properties": {"file": {"type": "string", "format": "binary"}}}}}},
            },
        },
        "/api/v1/ingestions/transactions": {
            "post": _operation("Persist a bounded transaction batch for asynchronous aggregation.", tags=["ingestion"], request_schema=schema_ref("TransactionIngestionRequest"), success_code="202", success_schema=schema_ref("IngestionBatch"), extra_responses={"409": _response("Idempotency conflict.", error), "422": _response("Transaction validation failed.", error)}, parameters=idempotency_parameters),
        },
        "/api/v1/ingestions/{batch_id}": {"get": _operation("Get an ingestion batch and job state.", tags=["ingestion"], success_schema=schema_ref("IngestionBatch"), extra_responses={"404": _response("Batch was not found.", error)})},
        "/api/v1/merchants": {"get": _operation("List tenant merchants with pagination.", tags=["merchants"], success_schema=schema_ref("MerchantList"), parameters=pagination_parameters)},
        "/api/v1/merchants/{merchant_id}/observations": {"get": _operation("List stored merchant-day observations for a tenant merchant, newest first.", tags=["merchants"], success_schema=schema_ref("MerchantObservationList"), parameters=[{"name": "merchant_id", "in": "path", "required": True, "schema": {"type": "string"}}] + pagination_parameters, extra_responses={"404": _response("Merchant was not found.", error)})},
        "/api/v1/merchants/{merchant_id}/assessments": {"get": _operation("List a tenant merchant's assessment history, newest first.", tags=["merchants"], success_schema=schema_ref("MerchantAssessmentList"), parameters=[{"name": "merchant_id", "in": "path", "required": True, "schema": {"type": "string"}}] + pagination_parameters, extra_responses={"404": _response("Merchant was not found.", error)})},
        "/api/v1/risk-assessments": {
            "post": _operation("Create or return an idempotent model/policy assessment.", tags=["assessments"], request_schema=schema_ref("AssessmentRequest"), success_code="201", success_schema=schema_ref("RiskAssessment"), extra_responses={"404": _response("Merchant-day observation was not found.", error), "422": _response("Assessment request is invalid.", error)}),
        },
        "/api/v1/risk-assessments/{assessment_id}": {"get": _operation("Get a tenant-scoped risk assessment.", tags=["assessments"], success_schema=schema_ref("RiskAssessment"), extra_responses={"404": _response("Assessment was not found.", error)})},
        "/api/v1/risk-assessments/{assessment_id}/feedback": {
            "get": _operation("List human feedback for an assessment.", tags=["feedback"], success_schema=schema_ref("FeedbackList"), extra_responses={"404": _response("Assessment was not found.", error)}),
            "post": _operation("Append immutable assessment feedback.", tags=["feedback"], request_schema=schema_ref("FeedbackRequest"), success_code="201", success_schema=schema_ref("Feedback"), extra_responses={"403": _response("A case-work role is required.", error), "404": _response("Assessment was not found.", error)}),
        },
        "/api/v1/feedback/{feedback_id}/verify": {"post": _operation("Verify human feedback without retraining the model.", tags=["feedback"], success_schema=schema_ref("Feedback"), extra_responses={"403": _response("Administrator role is required.", error), "404": _response("Feedback was not found.", error)})},
        "/api/v1/cases": {"get": _operation("List tenant investigation cases with pagination.", tags=["cases"], success_schema=schema_ref("CaseList"), parameters=pagination_parameters + [{"name": "status", "in": "query", "schema": {"enum": ["OPEN", "IN_REVIEW", "ESCALATED", "RESOLVED", "FALSE_POSITIVE"]}}])},
        "/api/v1/cases/{case_id}": {"get": _operation("Get a tenant investigation case.", tags=["cases"], success_schema=schema_ref("InvestigationCase"), extra_responses={"404": _response("Case was not found.", error)})},
        "/api/v1/cases/{case_id}/events": {"get": _operation("List immutable investigation case events.", tags=["cases"], success_schema=schema_ref("CaseEventList"), extra_responses={"404": _response("Case was not found.", error)})},
        "/api/v1/cases/{case_id}/comments": {"post": _operation("Append an investigation comment.", tags=["cases"], request_schema=schema_ref("CaseCommentRequest"), success_code="201", success_schema=schema_ref("CaseEvent"), extra_responses={"403": _response("A case-work role is required.", error), "404": _response("Case was not found.", error), "422": _response("Comment is invalid.", error)})},
        "/api/v1/cases/{case_id}/assignment": {"post": _operation("Assign or unassign a case.", tags=["cases"], request_schema=schema_ref("CaseAssignmentRequest"), success_schema=schema_ref("InvestigationCase"), extra_responses={"403": _response("Assignment is not permitted.", error), "404": _response("Case was not found.", error), "409": _response("Case version is stale.", error)})},
        "/api/v1/cases/{case_id}/transitions": {"post": _operation("Transition a case through the constrained workflow.", tags=["cases"], request_schema=schema_ref("CaseTransitionRequest"), success_schema=schema_ref("InvestigationCase"), extra_responses={"403": _response("Transition is not permitted.", error), "404": _response("Case was not found.", error), "409": _response("Transition is not allowed from the current state.", error)})},
        "/api/v1/audit-events": {"get": _operation("List tenant audit events with pagination.", tags=["audit"], success_schema=schema_ref("AuditEventList"), parameters=pagination_parameters)},
        "/api/v1/model-versions": {
            "get": _operation("List registered model releases for the tenant.", tags=["models"], success_schema=schema_ref("ModelVersionList"), parameters=pagination_parameters),
            "post": _operation("Register a candidate model release without serving it.", tags=["models"], request_schema=schema_ref("ModelVersionRegistrationRequest"), success_code="201", success_schema=schema_ref("ModelVersion"), extra_responses={"403": _response("Administrator role is required.", error), "409": _response("Model version is already registered.", error)}),
        },
        "/api/v1/model-versions/{model_id}/monitoring": {
            "get": _operation("List tenant-scoped drift and quality snapshots for a model release.", tags=["models"], success_schema=schema_ref("MonitoringSnapshotList"), parameters=[{"name": "model_id", "in": "path", "required": True, "schema": {"type": "string"}}] + pagination_parameters),
            "post": _operation("Record an immutable drift or quality observation for a model release.", tags=["models"], request_schema=schema_ref("MonitoringSnapshotRequest"), success_code="201", success_schema=schema_ref("MonitoringSnapshot"), extra_responses={"403": _response("Administrator role is required.", error), "404": _response("Model version was not found.", error)}),
        },
        "/api/v1/model-versions/{model_id}/monitoring/summary": {
            "get": _operation("Return the newest observation for each monitored metric.", tags=["models"], success_schema=schema_ref("MonitoringSummary"), parameters=[{"name": "model_id", "in": "path", "required": True, "schema": {"type": "string"}}]),
        },
        "/api/v1/model-versions/{model_id}/monitoring/retention": {
            "post": _operation("Preview or execute tenant-scoped deletion of old monitoring snapshots.", tags=["models"], request_schema=schema_ref("MonitoringRetentionRequest"), success_schema=schema_ref("MonitoringRetentionResult"), extra_responses={"403": _response("Administrator role is required.", error), "404": _response("Model version was not found.", error)}),
        },
        "/api/v1/monitoring-notifications": {
            "get": _operation("List tenant-scoped monitoring notification and delivery state.", tags=["models"], success_schema=schema_ref("MonitoringNotificationList"), parameters=pagination_parameters),
        },
        "/api/v1/monitoring-notifications/summary": {
            "get": _operation("Return tenant-scoped notification delivery counts and the latest failure.", tags=["models"], success_schema=schema_ref("MonitoringNotificationSummary")),
        },
        "/api/v1/model-versions/{model_id}/stage": {
            "post": _operation("Move a model release through controlled lifecycle stages with promotion evidence gates.", tags=["models"], request_schema=schema_ref("ModelStageRequest"), success_schema=schema_ref("ModelVersion"), extra_responses={"403": _response("Administrator role is required.", error), "404": _response("Model version was not found.", error), "409": _response("Model stage transition is not allowed.", error), "422": _response("Promotion evidence did not satisfy the release gates.", error)}),
        },
        "/api/v1/model-versions/{model_id}/evaluation": {
            "post": _operation("Record a reproducible chronological-validation promotion report for a registered release.", tags=["models"], request_schema=schema_ref("ModelEvaluationReport"), success_schema=schema_ref("ModelVersion"), extra_responses={"403": _response("Administrator role is required.", error), "404": _response("Model version was not found.", error), "422": _response("Evaluation report does not match the registered release or promotion gates.", error)}),
        },
        "/api/v1/model-versions/{model_id}/rollback": {
            "post": _operation("Restore an archived model release as production with fresh promotion evidence.", tags=["models"], request_schema=schema_ref("ModelPromotionEvidenceRequest"), success_schema=schema_ref("ModelVersion"), extra_responses={"403": _response("Administrator role is required.", error), "404": _response("Model version was not found.", error), "409": _response("Only an archived model can be rolled back.", error), "422": _response("Promotion evidence did not satisfy the release gates.", error)}),
        },
    }
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "AI Risk Intelligence Platform tenant API",
            "version": API_VERSION,
            "description": "Authenticated, organization-scoped operational API. Legacy synthetic demo routes are intentionally excluded.",
        },
        "servers": [{"url": "/", "description": "Current deployment origin"}],
        "tags": [{"name": name} for name in ("authentication", "members", "ingestion", "merchants", "assessments", "feedback", "cases", "audit", "models")],
        "paths": paths,
        "components": {
            "securitySchemes": {"bearerAuth": {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}},
            "parameters": {
                "Page": {"name": "page", "in": "query", "schema": {"type": "integer", "minimum": 1, "default": 1}},
                "Limit": {"name": "limit", "in": "query", "schema": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50}},
                "IdempotencyKey": {"name": "Idempotency-Key", "in": "header", "required": True, "schema": {"type": "string", "pattern": "^[A-Za-z0-9._:-]{8,128}$"}},
            },
            "responses": {
                "BadRequest": _response("Malformed or invalid request.", error),
                "Unauthorized": _response("Bearer access token is missing, invalid, or expired.", error),
                "RateLimited": _response("Request limit exceeded; observe Retry-After.", error),
                "Unavailable": _response("A required dependency is unavailable.", error),
            },
            "schemas": _schemas(),
        },
    }


def _schemas() -> dict[str, Any]:
    """Schemas shared by the versioned tenant contract."""
    identifier = {"type": "string", "minLength": 1}
    nonempty = {"type": "string", "minLength": 1}
    return {
        "Error": {"type": "object", "required": ["status", "reason", "request_id"], "properties": {"status": {"const": "error"}, "reason": {"type": "string"}, "request_id": {"type": "string"}}},
        "Pagination": {"type": "object", "required": ["page", "limit", "total", "total_pages"], "properties": {"page": {"type": "integer", "minimum": 1}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}, "total": {"type": "integer", "minimum": 0}, "total_pages": {"type": "integer", "minimum": 0}}},
        "Principal": {"type": "object", "required": ["user_id", "organization_id", "role"], "properties": {"user_id": identifier, "organization_id": identifier, "role": {"enum": ["admin", "analyst", "investigator", "viewer"]}}},
        "TokenResponse": {"type": "object", "required": ["access_token", "token_type", "organization", "user"], "properties": {"access_token": {"type": "string"}, "token_type": {"const": "Bearer"}, "organization": {"$ref": "#/components/schemas/Organization"}, "user": {"$ref": "#/components/schemas/User"}}},
        "Organization": {"type": "object", "required": ["id", "slug", "name"], "properties": {"id": identifier, "slug": nonempty, "name": nonempty}},
        "User": {"type": "object", "required": ["id", "email", "role"], "properties": {"id": identifier, "email": {"type": "string", "format": "email"}, "role": {"enum": ["admin", "analyst", "investigator", "viewer"]}}},
        "RegistrationRequest": {"type": "object", "additionalProperties": False, "required": ["email", "password", "organization_name", "organization_slug"], "properties": {"email": {"type": "string", "format": "email"}, "password": {"type": "string", "minLength": 12}, "organization_name": nonempty, "organization_slug": {"type": "string", "pattern": "^[a-z0-9][a-z0-9-]{2,62}$"}}},
        "LoginRequest": {"type": "object", "additionalProperties": False, "required": ["email", "password", "organization_slug"], "properties": {"email": {"type": "string", "format": "email"}, "password": nonempty, "organization_slug": nonempty}},
        "MembershipRequest": {"type": "object", "additionalProperties": False, "required": ["email", "role"], "properties": {"email": {"type": "string", "format": "email"}, "role": {"enum": ["admin", "analyst", "investigator", "viewer"]}}},
        "RoleUpdateRequest": {"type": "object", "additionalProperties": False, "required": ["role"], "properties": {"role": {"enum": ["admin", "analyst", "investigator", "viewer"]}}},
        "Member": {"type": "object", "required": ["user_id", "email", "role", "is_active", "created_at"], "properties": {"user_id": identifier, "email": {"type": "string", "format": "email"}, "role": {"enum": ["admin", "analyst", "investigator", "viewer"]}, "is_active": {"type": "boolean"}, "created_at": {"type": "string", "format": "date-time"}}},
        "MemberList": {"type": "object", "required": ["members"], "properties": {"members": {"type": "array", "items": {"$ref": "#/components/schemas/Member"}}}},
        "MerchantDayObservation": {"type": "object", "additionalProperties": False, "required": ["merchant_id", "date", "n_transactions", "n_failed", "avg_amount", "amount_std", "n_unique_users", "n_new_users", "n_devices", "distinct_regions_seen"], "properties": {"merchant_id": identifier, "date": {"type": "string", "format": "date"}, "n_transactions": {"type": "integer", "minimum": 0}, "n_failed": {"type": "integer", "minimum": 0}, "avg_amount": {"type": "number", "minimum": 0}, "amount_std": {"type": "number", "minimum": 0}, "n_unique_users": {"type": "integer", "minimum": 0}, "n_new_users": {"type": "integer", "minimum": 0}, "n_devices": {"type": "integer", "minimum": 0}, "distinct_regions_seen": {"type": "integer", "minimum": 0}}},
        "MerchantDayIngestionRequest": {"type": "object", "additionalProperties": False, "required": ["observations"], "properties": {"observations": {"type": "array", "minItems": 1, "items": {"$ref": "#/components/schemas/MerchantDayObservation"}}}},
        "TransactionIngestionRequest": {"type": "object", "additionalProperties": False, "required": ["transactions"], "properties": {"transactions": {"type": "array", "minItems": 1, "items": {"type": "object"}}}},
        "IngestionBatch": {"type": "object", "required": ["id", "status", "received_count", "accepted_count", "rejected_count", "error_summary", "created_at", "idempotent_replay"], "properties": {"id": identifier, "status": {"type": "string"}, "received_count": {"type": "integer", "minimum": 0}, "accepted_count": {"type": "integer", "minimum": 0}, "rejected_count": {"type": "integer", "minimum": 0}, "error_summary": {"type": ["object", "null"]}, "created_at": {"type": "string", "format": "date-time"}, "idempotent_replay": {"type": "boolean"}}},
        "Merchant": {"type": "object", "required": ["id", "merchant_id"], "properties": {"id": identifier, "merchant_id": identifier, "display_name": {"type": ["string", "null"]}}},
        "MerchantList": {"type": "object", "required": ["merchants", "pagination"], "properties": {"merchants": {"type": "array", "items": {"$ref": "#/components/schemas/Merchant"}}, "pagination": {"$ref": "#/components/schemas/Pagination"}}},
        "MerchantObservationList": {"type": "object", "required": ["observations", "pagination"], "properties": {"observations": {"type": "array", "items": {"$ref": "#/components/schemas/MerchantDayObservation"}}, "pagination": {"$ref": "#/components/schemas/Pagination"}}},
        "MerchantAssessmentSummary": {"type": "object", "required": ["id", "date", "status", "risk_score", "risk_level", "model_version", "policy_version", "case_id", "created_at"], "properties": {"id": identifier, "date": {"type": "string", "format": "date"}, "status": {"type": "string"}, "risk_score": {"type": ["number", "null"]}, "risk_level": {"type": ["string", "null"]}, "model_version": {"type": "string"}, "policy_version": {"type": "string"}, "case_id": {"type": ["string", "null"]}, "created_at": {"type": "string", "format": "date-time"}}},
        "MerchantAssessmentList": {"type": "object", "required": ["assessments", "pagination"], "properties": {"assessments": {"type": "array", "items": {"$ref": "#/components/schemas/MerchantAssessmentSummary"}}, "pagination": {"$ref": "#/components/schemas/Pagination"}}},
        "AssessmentRequest": {"type": "object", "additionalProperties": False, "required": ["merchant_id", "date"], "properties": {"merchant_id": identifier, "date": {"type": "string", "format": "date"}}},
        "RiskAssessment": {"type": "object", "required": ["id", "merchant_id", "date", "status", "risk_score", "risk_level", "model_version", "policy_version", "evidence", "policy_decision", "case_id", "idempotent_replay", "created_at"], "properties": {"id": identifier, "merchant_id": identifier, "date": {"type": "string", "format": "date"}, "status": {"type": "string"}, "risk_score": {"type": ["number", "null"]}, "risk_level": {"type": ["string", "null"]}, "model_version": {"type": "string"}, "policy_version": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "object"}}, "policy_decision": {"type": "object"}, "case_id": {"type": ["string", "null"]}, "idempotent_replay": {"type": "boolean"}, "created_at": {"type": "string", "format": "date-time"}}},
        "FeedbackRequest": {"type": "object", "additionalProperties": False, "required": ["label", "notes"], "properties": {"label": {"enum": ["CONFIRMED_FRAUD", "FALSE_POSITIVE", "INCONCLUSIVE"]}, "notes": {"type": "string", "minLength": 1, "maxLength": 2000}}},
        "Feedback": {"type": "object", "required": ["id", "risk_assessment_id", "label", "notes", "submitted_by_user_id", "verified", "verified_by_user_id", "verified_at", "created_at"], "properties": {"id": identifier, "risk_assessment_id": identifier, "label": {"type": "string"}, "notes": {"type": "string"}, "submitted_by_user_id": identifier, "verified": {"type": "boolean"}, "verified_by_user_id": {"type": ["string", "null"]}, "verified_at": {"type": ["string", "null"], "format": "date-time"}, "created_at": {"type": "string", "format": "date-time"}}},
        "FeedbackList": {"type": "object", "required": ["feedback"], "properties": {"feedback": {"type": "array", "items": {"$ref": "#/components/schemas/Feedback"}}}},
        "CaseAssignmentRequest": {"type": "object", "additionalProperties": False, "required": ["assigned_user_id"], "properties": {"assigned_user_id": {"type": ["string", "null"]}, "expected_version": {"type": "integer", "minimum": 1}}},
        "CaseTransitionRequest": {"type": "object", "additionalProperties": False, "required": ["status"], "properties": {"status": {"enum": ["OPEN", "IN_REVIEW", "ESCALATED", "RESOLVED", "FALSE_POSITIVE"]}, "note": {"type": ["string", "null"]}, "final_decision": {"type": ["string", "null"]}, "expected_version": {"type": "integer", "minimum": 1}}},
        "InvestigationCase": {"type": "object", "required": ["version"], "properties": {"id": identifier, "version": {"type": "integer", "minimum": 1}, "status": {"type": "string"}, "merchant_id": identifier, "risk_assessment_id": identifier, "assigned_user_id": {"type": ["string", "null"]}}},
        "CaseList": {"type": "object", "required": ["cases", "pagination"], "properties": {"cases": {"type": "array", "items": {"$ref": "#/components/schemas/InvestigationCase"}}, "pagination": {"$ref": "#/components/schemas/Pagination"}}},
        "CaseCommentRequest": {"type": "object", "additionalProperties": False, "required": ["note"], "properties": {"note": {"type": "string", "minLength": 1, "maxLength": 2000}}},
        "CaseEvent": {"type": "object", "required": ["id", "event_type", "actor_user_id", "payload", "created_at"], "properties": {"id": identifier, "event_type": {"type": "string"}, "actor_user_id": {"type": ["string", "null"]}, "payload": {"type": "object"}, "created_at": {"type": "string", "format": "date-time"}}},
        "CaseEventList": {"type": "object", "required": ["events"], "properties": {"events": {"type": "array", "items": {"type": "object"}}}},
        "AuditEvent": {"type": "object", "required": ["id", "actor_user_id", "action", "entity_type", "entity_id", "payload", "created_at"], "properties": {"id": identifier, "actor_user_id": {"type": ["string", "null"]}, "action": {"type": "string"}, "entity_type": {"type": "string"}, "entity_id": {"type": ["string", "null"]}, "payload": {"type": "object"}, "created_at": {"type": "string", "format": "date-time"}}},
        "AuditEventList": {"type": "object", "required": ["events", "pagination"], "properties": {"events": {"type": "array", "items": {"$ref": "#/components/schemas/AuditEvent"}}, "pagination": {"$ref": "#/components/schemas/Pagination"}}},
        "ModelVersionRegistrationRequest": {"type": "object", "additionalProperties": False, "required": ["version"], "properties": {"version": {"type": "string", "minLength": 1, "maxLength": 128}, "artifact_checksum": {"type": ["string", "null"], "pattern": "^[0-9a-fA-F]{64}$"}, "feature_schema_version": {"type": ["string", "null"], "maxLength": 64}}},
        "ModelStageRequest": {"type": "object", "additionalProperties": False, "required": ["stage"], "properties": {"stage": {"enum": ["candidate", "validated", "production", "archived"]}, "metrics": {"type": ["object", "null"], "description": "Required for validated and production stages: validation_pr_auc, high_precision, artifact_verified, and p95_latency_ms for production."}}},
        "ModelPromotionEvidenceRequest": {"type": "object", "additionalProperties": False, "required": ["metrics"], "properties": {"metrics": {"type": "object", "description": "Fresh production evidence: validation_pr_auc, high_precision, artifact_verified, and p95_latency_ms."}}},
        "ModelEvaluationReport": {"type": "object", "additionalProperties": False, "required": ["report_version", "model_version", "feature_schema_version", "artifact_checksum", "artifact_verified", "evaluation_scope", "validation_rows", "validation_pr_auc", "high_precision", "p95_latency_ms"], "properties": {"report_version": {"const": "promotion-evidence-v1"}, "model_version": {"type": "string"}, "feature_schema_version": {"type": ["string", "null"]}, "artifact_checksum": {"type": "string", "pattern": "^[0-9a-fA-F]{64}$"}, "artifact_verified": {"const": True}, "evaluation_scope": {"const": "chronological_validation"}, "validation_rows": {"type": "integer", "minimum": 1}, "validation_pr_auc": {"type": "number", "minimum": 0, "maximum": 1}, "high_precision": {"type": "number", "minimum": 0, "maximum": 1}, "p95_latency_ms": {"type": "number", "minimum": 0}}},
        "ModelVersion": {"type": "object", "required": ["id", "version", "artifact_checksum", "feature_schema_version", "stage", "evaluation_metrics", "created_at"], "properties": {"id": identifier, "version": {"type": "string"}, "artifact_checksum": {"type": ["string", "null"]}, "feature_schema_version": {"type": ["string", "null"]}, "stage": {"enum": ["candidate", "validated", "production", "archived"]}, "evaluation_metrics": {"type": ["object", "null"]}, "created_at": {"type": "string", "format": "date-time"}}},
        "ModelVersionList": {"type": "object", "required": ["model_versions", "pagination"], "properties": {"model_versions": {"type": "array", "items": {"$ref": "#/components/schemas/ModelVersion"}}, "pagination": {"$ref": "#/components/schemas/Pagination"}}},
        "MonitoringSnapshotRequest": {"type": "object", "additionalProperties": False, "required": ["metric_name", "metric_value"], "properties": {"metric_name": {"type": "string", "pattern": "^[a-z][a-z0-9_.-]{0,127}$"}, "metric_value": {"type": "number", "description": "Must be finite."}, "dimensions": {"type": "object"}, "observed_at": {"type": ["string", "null"], "format": "date-time"}}},
        "MonitoringSnapshot": {"type": "object", "required": ["id", "model_version", "metric_name", "metric_value", "dimensions", "observed_at"], "properties": {"id": identifier, "model_version": {"type": "string"}, "metric_name": {"type": "string"}, "metric_value": {"type": "number"}, "dimensions": {"type": "object"}, "observed_at": {"type": "string", "format": "date-time"}}},
        "MonitoringSnapshotList": {"type": "object", "required": ["model_version", "snapshots", "pagination"], "properties": {"model_version": {"type": "string"}, "snapshots": {"type": "array", "items": {"$ref": "#/components/schemas/MonitoringSnapshot"}}, "pagination": {"$ref": "#/components/schemas/Pagination"}}},
        "MonitoringMetric": {"type": "object", "required": ["id", "model_version", "metric_name", "metric_value", "dimensions", "observed_at", "status", "reason", "thresholds"], "properties": {"id": identifier, "model_version": {"type": "string"}, "metric_name": {"type": "string"}, "metric_value": {"type": "number"}, "dimensions": {"type": "object"}, "observed_at": {"type": "string", "format": "date-time"}, "status": {"enum": ["ok", "warning", "critical", "unconfigured"]}, "reason": {"type": "string"}, "thresholds": {"type": ["object", "null"]}}},
        "MonitoringSummary": {"type": "object", "required": ["model_version", "metrics", "alerts"], "properties": {"model_version": {"type": "string"}, "metrics": {"type": "array", "items": {"$ref": "#/components/schemas/MonitoringMetric"}}, "alerts": {"type": "array", "items": {"$ref": "#/components/schemas/MonitoringMetric"}}}},
        "MonitoringRetentionRequest": {"type": "object", "additionalProperties": False, "required": ["before"], "properties": {"before": {"type": "string", "format": "date-time"}, "execute": {"type": "boolean", "default": False, "description": "When false, return a dry-run count; set true to delete matching snapshots."}}},
        "MonitoringRetentionResult": {"type": "object", "required": ["model_version", "before", "dry_run", "matched", "deleted"], "properties": {"model_version": {"type": "string"}, "before": {"type": "string", "format": "date-time"}, "dry_run": {"type": "boolean"}, "matched": {"type": "integer", "minimum": 0}, "deleted": {"type": "integer", "minimum": 0}}},
        "MonitoringNotification": {"type": "object", "required": ["id", "model_version", "metric_name", "severity", "status", "payload", "attempt_count", "last_attempt_at", "delivered_at", "last_error", "created_at"], "properties": {"id": identifier, "model_version": {"type": "string"}, "metric_name": {"type": "string"}, "severity": {"enum": ["warning", "critical"]}, "status": {"enum": ["PENDING", "DELIVERED", "FAILED"]}, "payload": {"type": "object"}, "attempt_count": {"type": "integer", "minimum": 0}, "last_attempt_at": {"type": ["string", "null"], "format": "date-time"}, "delivered_at": {"type": ["string", "null"], "format": "date-time"}, "last_error": {"type": ["string", "null"]}, "created_at": {"type": "string", "format": "date-time"}}},
        "MonitoringNotificationList": {"type": "object", "required": ["notifications", "pagination"], "properties": {"notifications": {"type": "array", "items": {"$ref": "#/components/schemas/MonitoringNotification"}}, "pagination": {"$ref": "#/components/schemas/Pagination"}}},
        "MonitoringNotificationSummary": {"type": "object", "required": ["counts", "latest_failure", "latest_delivery_at"], "properties": {"counts": {"type": "object", "required": ["pending", "delivered", "failed"], "properties": {"pending": {"type": "integer", "minimum": 0}, "delivered": {"type": "integer", "minimum": 0}, "failed": {"type": "integer", "minimum": 0}}}, "latest_failure": {"oneOf": [{"$ref": "#/components/schemas/MonitoringNotification"}, {"type": "null"}]}, "latest_delivery_at": {"type": ["string", "null"], "format": "date-time"}}},
    }
