"""ASGI entrypoint for the incremental FastAPI migration.

FastAPI owns documentation delivery and future typed route groups.  The
well-tested Flask application is mounted unchanged for the current API
contract, which preserves compatibility during a deliberate route-by-route
migration instead of creating a second, divergent tenant API.
"""

from __future__ import annotations

import importlib
import json
import time

from a2wsgi import WSGIMiddleware
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.routing import Match
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.auth import AuthenticationError, Principal, authenticate_access_token
from backend.database import get_session
from backend.pagination import parse_pagination
from backend.request_controls import request_id_from_header
from backend.security_headers import SECURITY_HEADERS
from backend.schemas import (
    AuditEventListResponse,
    ErrorResponse,
    GrantMembershipRequest,
    HealthResponse,
    IngestionBatchResponse,
    LoginRequest,
    MemberListResponse,
    MemberResponse,
    MerchantListResponse,
    PrincipalResponse,
    ReadinessChecks,
    ReadinessResponse,
    RegistrationRequest,
    RoleUpdateRequest,
    TokenResponse,
)
from backend.tenant_auth import TenantAuthError, login as tenant_login, register_bootstrap
from backend.tenant_ingestions import get_tenant_batch, serialize_batch
from backend.tenant_merchants import list_tenant_merchants
from backend.tenant_audit import list_tenant_audit_events
from backend.tenant_members import (
    MemberRecord,
    TenantMembershipError,
    change_membership_role,
    grant_membership,
    list_members,
    revoke_membership,
)


legacy_app_module = importlib.import_module("backend.app")
flask_app = legacy_app_module.app
NATIVE_AUTH_PATHS = frozenset({"/api/v1/auth/login", "/api/v1/auth/me", "/api/v1/auth/register"})


app = FastAPI(
    title="AI Risk Intelligence Platform",
    version="1.0.0",
    description=(
        "Incremental ASGI gateway. The published tenant contract remains at "
        "`/api/v1/openapi.json`; Flask serves legacy-compatible routes while "
        "typed FastAPI route groups are introduced with compatibility tests."
    ),
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


def native_error_response(reason: str, status_code: int, request_id: str) -> JSONResponse:
    """Return the stable error envelope for a route owned by FastAPI."""
    return JSONResponse(
        ErrorResponse(status="error", reason=reason, request_id=request_id).model_dump(),
        status_code=status_code,
    )


def native_route_template(scope: dict) -> str | None:
    """Identify native routes without logging client-controlled path values."""
    for route in app.routes:
        if isinstance(route, APIRoute) and route.matches(scope)[0] == Match.FULL:
            return route.path
    return None


def log_native_completion(*, request_id: str, method: str, path: str, status_code: int, started: float) -> None:
    flask_app.logger.info(json.dumps({
        "event": "http_request_completed", "request_id": request_id,
        "method": method, "path": path, "status_code": status_code,
        "duration_ms": round((time.perf_counter() - started) * 1000, 3),
    }, separators=(",", ":")))


def native_write_scope(path: str, method: str) -> str | None:
    """Return the compatibility limiter scope for native routes."""
    if path in NATIVE_AUTH_PATHS:
        return "auth"
    if method in {"POST", "PATCH", "PUT", "DELETE"} and (
        path == "/api/v1/members" or path.startswith("/api/v1/members/")
    ):
        return "write"
    return None


class NativeBodyLimitMiddleware:
    """Enforce the configured byte limit before native routes parse a body."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        started = time.perf_counter()
        path = scope.get("path", "")
        native_path = path in NATIVE_AUTH_PATHS or path == "/api/v1/members" or path.startswith("/api/v1/members/")
        if scope["type"] != "http" or not native_path:
            await self.app(scope, receive, send)
            return

        limit = flask_app.config["MAX_CONTENT_LENGTH"]
        chunks = []
        size = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                # A disconnected client cannot receive a response.
                return
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > limit:
                headers = dict(scope.get("headers", []))
                request_id = request_id_from_header(headers.get(b"x-request-id", b"").decode("latin-1"))
                response = native_error_response("Request body exceeds the allowed size.", 413, request_id)
                response.headers["X-Request-ID"] = request_id
                route_path = native_route_template(scope)
                if route_path is not None:
                    log_native_completion(request_id=request_id, method=scope["method"], path=route_path,
                                          status_code=413, started=started)
                await response(scope, receive, send)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break

        body = b"".join(chunks)
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


@app.exception_handler(HTTPException)
async def native_http_exception(request: Request, exc: HTTPException) -> JSONResponse:
    reason = exc.detail if isinstance(exc.detail, str) else "Request could not be completed."
    request_id = getattr(request.state, "request_id", request_id_from_header(None))
    return native_error_response(reason, exc.status_code, request_id)


@app.exception_handler(RequestValidationError)
async def native_validation_exception(request: Request, _: RequestValidationError) -> JSONResponse:
    request_id = getattr(request.state, "request_id", request_id_from_header(None))
    return native_error_response("Request validation failed.", status.HTTP_422_UNPROCESSABLE_ENTITY, request_id)


@app.exception_handler(Exception)
async def native_unhandled_exception(request: Request, _: Exception) -> JSONResponse:
    """Return a controlled error without exposing internal exception details."""
    request_id = getattr(request.state, "request_id", request_id_from_header(None))
    response = native_error_response("An unexpected error occurred.", 500, request_id)
    response.headers["X-Request-ID"] = request_id
    return response


@app.middleware("http")
async def attach_request_correlation_id(request: Request, call_next):
    """Provide a safe correlation ID for native FastAPI routes.

    Mounted Flask routes already attach their own response ID.  ``setdefault``
    preserves that compatibility behavior during the incremental migration.
    """
    started = time.perf_counter()
    route_path = native_route_template(request.scope)
    request_id = request_id_from_header(request.headers.get("X-Request-ID"))
    request.state.request_id = request_id

    async def dispatch():
        try:
            return await call_next(request)
        except Exception:
            if route_path is not None:
                log_native_completion(request_id=request_id, method=request.method, path=route_path,
                                      status_code=500, started=started)
            raise

    rate_limit = None
    rate_scope = None if request.method == "OPTIONS" else native_write_scope(request.url.path, request.method)
    if rate_scope is not None:
        limiter = flask_app.extensions["rate_limiter"]
        client = request.client.host if request.client else "unknown"
        rate_limit = limiter.check(
            f"{rate_scope}:{client}",
            limit=flask_app.config[
                "AUTH_RATE_LIMIT_PER_MINUTE" if rate_scope == "auth" else "WRITE_RATE_LIMIT_PER_MINUTE"
            ],
            window_seconds=flask_app.config["RATE_LIMIT_WINDOW_SECONDS"],
        )
        if not rate_limit.allowed:
            response = native_error_response("Rate limit exceeded. Retry later.", 429, request_id)
            response.headers["Retry-After"] = str(rate_limit.retry_after_seconds)
        else:
            response = await dispatch()
    else:
        response = await dispatch()
    response.headers.setdefault("X-Request-ID", request_id)
    if rate_limit is not None:
        response.headers["X-RateLimit-Limit"] = str(rate_limit.limit)
        response.headers["X-RateLimit-Remaining"] = str(rate_limit.remaining)
    if route_path is not None:
        log_native_completion(request_id=request_id, method=request.method, path=route_path,
                              status_code=response.status_code, started=started)
    return response


app.add_middleware(NativeBodyLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(legacy_app_module.ALLOWED_ORIGINS),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization", "Idempotency-Key"],
)


def native_principal_for(*roles: str):
    """FastAPI dependency that preserves the active-membership auth invariant."""
    def dependency(request: Request) -> Principal:
        try:
            return authenticate_access_token(
                request.headers.get("Authorization"),
                configured_secret=flask_app.config.get("JWT_SECRET"),
                roles=roles,
            )
        except AuthenticationError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.reason) from None

    return dependency


def native_principal(request: Request) -> Principal:
    return native_principal_for()(request)


def member_response(member: MemberRecord) -> MemberResponse:
    return MemberResponse.model_validate(member.to_dict())


@app.get("/health", response_model=HealthResponse, responses={503: {"model": HealthResponse}})
def health() -> HealthResponse | JSONResponse:
    """Typed ASGI liveness endpoint with legacy-compatible semantics."""
    engine = legacy_app_module.engine
    if engine is None:
        return JSONResponse(
            HealthResponse(status="degraded").model_dump(exclude_none=True),
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return HealthResponse(status="ok", model_version=engine.model_version)


@app.get("/ready", response_model=ReadinessResponse, responses={503: {"model": ReadinessResponse}})
def ready() -> ReadinessResponse | JSONResponse:
    """Typed ASGI readiness endpoint requiring model and database access."""
    checks = ReadinessChecks(risk_engine=legacy_app_module.engine is not None, database=False)
    try:
        with legacy_app_module.get_engine().connect() as connection:
            connection.execute(text("SELECT 1"))
        checks = checks.model_copy(update={"database": True})
    except SQLAlchemyError:
        pass
    payload = ReadinessResponse(status="ready" if checks.risk_engine and checks.database else "not_ready", checks=checks)
    if payload.status == "ready":
        return payload
    return JSONResponse(payload.model_dump(), status_code=status.HTTP_503_SERVICE_UNAVAILABLE)


def raise_native_auth_error(error: TenantAuthError) -> None:
    """Adapt framework-neutral tenant-auth errors to the native error handler."""
    raise HTTPException(status_code=error.status_code, detail=error.reason)


@app.post(
    "/api/v1/auth/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def register(payload: RegistrationRequest) -> TokenResponse:
    """Create a locally bootstrapped administrator when that escape hatch is enabled."""
    try:
        token = register_bootstrap(
            payload.model_dump(),
            bootstrap_enabled=flask_app.config.get("ALLOW_BOOTSTRAP_REGISTRATION", False),
            configured_secret=flask_app.config.get("JWT_SECRET"),
        )
    except TenantAuthError as exc:
        raise_native_auth_error(exc)
    return TokenResponse.model_validate(token.to_dict())


@app.post(
    "/api/v1/auth/login",
    response_model=TokenResponse,
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def login(payload: LoginRequest) -> TokenResponse:
    """Issue a short-lived token after a non-enumerating local credential check."""
    try:
        token = tenant_login(payload.model_dump(), configured_secret=flask_app.config.get("JWT_SECRET"))
    except TenantAuthError as exc:
        raise_native_auth_error(exc)
    return TokenResponse.model_validate(token.to_dict())


@app.get(
    "/api/v1/auth/me",
    response_model=PrincipalResponse,
    responses={401: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def me(principal: Principal = Depends(native_principal)) -> PrincipalResponse:
    """Return a tenant principal after current membership revalidation."""
    return PrincipalResponse(
        user_id=principal.user_id,
        organization_id=principal.organization_id,
        role=principal.role,
    )


@app.get(
    "/api/v1/members",
    response_model=MemberListResponse,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def members(principal: Principal = Depends(native_principal_for("admin"))) -> MemberListResponse:
    """List only memberships belonging to the authenticated organization."""
    try:
        records = list_members(principal)
    except TenantMembershipError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.reason) from None
    return MemberListResponse(members=[member_response(record) for record in records])


@app.post(
    "/api/v1/members",
    response_model=MemberResponse,
    status_code=status.HTTP_201_CREATED,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def grant_member(
    payload: GrantMembershipRequest,
    principal: Principal = Depends(native_principal_for("admin")),
) -> MemberResponse:
    """Grant an existing active account a role in the caller's organization."""
    try:
        member = grant_membership(payload.model_dump(), principal)
    except TenantMembershipError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.reason) from None
    return member_response(member)


@app.patch(
    "/api/v1/members/{user_id}",
    response_model=MemberResponse,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def update_member_role(
    user_id: str,
    payload: RoleUpdateRequest,
    principal: Principal = Depends(native_principal_for("admin")),
) -> MemberResponse:
    """Change a tenant member's role while preserving the final administrator."""
    try:
        member = change_membership_role(user_id, payload.model_dump(), principal)
    except TenantMembershipError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.reason) from None
    return member_response(member)


@app.delete(
    "/api/v1/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def delete_member(
    user_id: str,
    principal: Principal = Depends(native_principal_for("admin")),
) -> Response:
    """Revoke a tenant membership without deleting the user account."""
    try:
        revoke_membership(user_id, principal)
    except TenantMembershipError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.reason) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get(
    "/api/v1/merchants",
    response_model=MerchantListResponse,
    responses={400: {"model": ErrorResponse}, 401: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def merchants(request: Request, principal: Principal = Depends(native_principal)) -> MerchantListResponse:
    """List only the authenticated tenant's merchants using the legacy pagination contract."""
    try:
        # Flask's MultiDict.get returns the first value for repeated parameters.
        page_values = request.query_params.getlist("page")
        limit_values = request.query_params.getlist("limit")
        page, limit = parse_pagination(page_values[0] if page_values else 1, limit_values[0] if limit_values else 50)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    session = None
    try:
        session = get_session()
        result = list_tenant_merchants(session, principal.organization_id, page=page, limit=limit)
        return MerchantListResponse.model_validate(result)
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Merchant dependency is unavailable.") from None
    finally:
        if session is not None:
            session.close()


@app.get(
    "/api/v1/audit-events",
    response_model=AuditEventListResponse,
    responses={400: {"model": ErrorResponse}, 401: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def audit_events(request: Request, principal: Principal = Depends(native_principal)) -> AuditEventListResponse:
    """List audit events belonging to the current organization."""
    try:
        pages = request.query_params.getlist("page")
        limits = request.query_params.getlist("limit")
        page, limit = parse_pagination(pages[0] if pages else 1, limits[0] if limits else 50)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    session = None
    try:
        session = get_session()
        result = list_tenant_audit_events(session, principal.organization_id, page=page, limit=limit)
        return AuditEventListResponse.model_validate(result)
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Audit dependency is unavailable.") from None
    finally:
        if session is not None:
            session.close()


@app.get(
    "/api/v1/ingestions/{batch_id}",
    response_model=IngestionBatchResponse,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def ingestion_status(batch_id: str, principal: Principal = Depends(native_principal)) -> IngestionBatchResponse:
    """Read the authenticated tenant's current ingestion batch state."""
    session = None
    try:
        session = get_session()
        batch = get_tenant_batch(session, principal.organization_id, batch_id)
        if batch is None:
            raise HTTPException(status_code=404, detail="Ingestion batch was not found.")
        return IngestionBatchResponse.model_validate(serialize_batch(batch))
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Ingestion dependency is unavailable.") from None
    finally:
        if session is not None:
            session.close()


@app.get("/api/v1/docs", include_in_schema=False)
def tenant_api_docs():
    """Serve Swagger UI for the source-controlled tenant OpenAPI contract."""
    return get_swagger_ui_html(
        openapi_url="/api/v1/openapi.json",
        title="AI Risk Intelligence Platform tenant API",
    )


# This catch-all mount must remain after native FastAPI routes so the docs
# endpoint above is served by ASGI while all existing Flask endpoints retain
# their behavior and route precedence.
app.mount("/", WSGIMiddleware(flask_app))
