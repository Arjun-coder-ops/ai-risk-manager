"""Validate the public API contract of a deployed risk-manager service.

This is dependency-free so it can run from CI or a developer machine without
importing the application or requiring credentials.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


REQUIRED_SECURITY_HEADERS = (
    "X-Content-Type-Options",
    "X-Frame-Options",
    "Referrer-Policy",
    "Permissions-Policy",
    "Cross-Origin-Resource-Policy",
)
MAX_RESPONSE_BYTES = 1_048_576


@dataclass(frozen=True)
class CheckResult:
    label: str
    ok: bool
    detail: str


def fetch(url: str, timeout: float) -> tuple[int, dict[str, str], bytes]:
    request = Request(url, headers={"User-Agent": "ai-risk-manager-deployment-check/1"})
    with urlopen(request, timeout=timeout) as response:
        return response.status, {key.lower(): value for key, value in response.headers.items()}, response.read(MAX_RESPONSE_BYTES)


def check_api(api_url: str, timeout: float) -> list[CheckResult]:
    base = api_url.rstrip("/")
    results: list[CheckResult] = []
    for path, expected_status, expected_payload in (
        ("/health", 200, {"status": "ok"}),
        ("/ready", 200, {"status": "ready"}),
    ):
        try:
            status, headers, body = fetch(f"{base}{path}", timeout)
            payload = json.loads(body)
            payload_ok = all(payload.get(key) == value for key, value in expected_payload.items())
            results.append(CheckResult(path, status == expected_status and payload_ok, f"HTTP {status}, payload status={payload.get('status')!r}"))
            if path == "/health":
                for header in REQUIRED_SECURITY_HEADERS:
                    header_value = headers.get(header.lower())
                    results.append(CheckResult(f"{path} header {header}", bool(header_value), header_value or "missing"))
        except (HTTPError, URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            results.append(CheckResult(path, False, str(exc)))

    try:
        status, _, body = fetch(f"{base}/api/v1/openapi.json", timeout)
        payload = json.loads(body)
        results.append(CheckResult(
            "/api/v1/openapi.json",
            status == 200 and payload.get("openapi") == "3.1.0" and "/api/v1/auth/login" in payload.get("paths", {}),
            f"HTTP {status}, OpenAPI {payload.get('openapi')!r}",
        ))
    except (HTTPError, URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
        results.append(CheckResult("/api/v1/openapi.json", False, str(exc)))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", required=True, help="Public API origin, e.g. https://api.example.com")
    parser.add_argument("--frontend-url", help="Optional public frontend URL to check")
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args()

    results = check_api(args.api_url, args.timeout)
    if args.frontend_url:
        try:
            status, _, _ = fetch(args.frontend_url.rstrip("/"), args.timeout)
            results.append(CheckResult("frontend", status == 200, f"HTTP {status}"))
        except (HTTPError, URLError, TimeoutError) as exc:
            results.append(CheckResult("frontend", False, str(exc)))

    for result in results:
        print(f"{'PASS' if result.ok else 'FAIL'} {result.label}: {result.detail}")
    return 0 if all(result.ok for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
