"""Security hardening: fail-closed auth, headers, rate limit, docs switch."""

import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.main import create_app


class SecurityHardeningTests(unittest.TestCase):
    def client(self, env: dict[str, str]) -> TestClient:
        # Auth reads env per request, so keep the patch alive for the test.
        patcher = patch.dict(os.environ, env, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in (
            "LAND_RECORD_API_KEYS",
            "LAND_RECORD_REQUIRE_AUTH",
            "LAND_RECORD_DISABLE_DOCS",
            "LAND_RECORD_RATE_LIMIT_PER_MINUTE",
            "LAND_RECORD_UPLOAD_RATE_LIMIT_PER_MINUTE",
        ):
            if key not in env:
                os.environ.pop(key, None)
        return TestClient(create_app(), raise_server_exceptions=False)

    def test_require_auth_fails_closed_without_keys(self) -> None:
        client = self.client({"LAND_RECORD_REQUIRE_AUTH": "1"})
        response = client.get("/api/v1/stats")
        self.assertEqual(response.status_code, 503)

    def test_demo_mode_still_open_without_require_auth(self) -> None:
        client = self.client({})
        response = client.get("/api/v1/stats")
        self.assertEqual(response.status_code, 200)

    def test_security_headers_present(self) -> None:
        client = self.client({})
        response = client.get("/api/v1/stats")
        self.assertEqual(response.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(response.headers.get("x-frame-options"), "DENY")
        self.assertEqual(response.headers.get("cache-control"), "no-store")

    def test_rate_limit_returns_429(self) -> None:
        client = self.client({"LAND_RECORD_RATE_LIMIT_PER_MINUTE": "3"})
        codes = [client.get("/api/v1/stats").status_code for _ in range(5)]
        self.assertEqual(codes[:3], [200, 200, 200])
        self.assertIn(429, codes[3:])

    def test_docs_can_be_disabled(self) -> None:
        client = self.client({"LAND_RECORD_DISABLE_DOCS": "1"})
        self.assertEqual(client.get("/docs").status_code, 404)
        self.assertEqual(client.get("/openapi.json").status_code, 404)

    def test_docs_available_by_default(self) -> None:
        client = self.client({})
        self.assertEqual(client.get("/docs").status_code, 200)


if __name__ == "__main__":
    unittest.main()
