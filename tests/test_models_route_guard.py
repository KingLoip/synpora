"""Regression coverage for fail-closed legacy model-registry routes."""
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend.app.saas_api import _install_models_route_guard


class FakeHTTPException(Exception):
    def __init__(self, status_code, detail):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class FakeRoute:
    def __init__(self, path, endpoint):
        self.path = path
        self.endpoint = endpoint


class FakeApp:
    def __init__(self):
        self.router = SimpleNamespace(routes=[])

    def _register(self, path):
        def register(endpoint):
            self.router.routes.append(FakeRoute(path, endpoint))
            return endpoint
        return register

    def get(self, path):
        return self._register(path)

    def post(self, path):
        return self._register(path)


class ModelsRouteGuardTests(unittest.TestCase):
    def test_controlled_get_503_precedes_broken_legacy_handler(self):
        app = FakeApp()

        def broken_legacy_handler():
            raise NameError("name 'list_models' is not defined")

        app.router.routes.append(FakeRoute("/api/v1/models", broken_legacy_handler))

        with patch.dict(sys.modules, {"fastapi": SimpleNamespace(HTTPException=FakeHTTPException)}):
            _install_models_route_guard(app)

        get_routes = [r for r in app.router.routes if r.path == "/api/v1/models"]
        self.assertEqual(len(get_routes), 2)
        self.assertIsNot(get_routes[0].endpoint, broken_legacy_handler)

        with self.assertRaises(FakeHTTPException) as raised:
            get_routes[0].endpoint()

        self.assertEqual(raised.exception.status_code, 503)
        self.assertEqual(raised.exception.detail["code"], "model_registry_unavailable")

    def test_registration_post_503_precedes_unauthenticated_legacy_handler(self):
        app = FakeApp()

        def broken_legacy_register(body):
            raise NameError("name 'register_model' is not defined")

        app.router.routes.append(FakeRoute("/api/v1/models/register", broken_legacy_register))

        with patch.dict(sys.modules, {"fastapi": SimpleNamespace(HTTPException=FakeHTTPException)}):
            _install_models_route_guard(app)

        post_routes = [r for r in app.router.routes if r.path == "/api/v1/models/register"]
        self.assertEqual(len(post_routes), 2)
        self.assertIsNot(post_routes[0].endpoint, broken_legacy_register)

        with self.assertRaises(FakeHTTPException) as raised:
            post_routes[0].endpoint()

        self.assertEqual(raised.exception.status_code, 503)
        self.assertEqual(raised.exception.detail["code"], "model_registry_unavailable")

    def test_fastapi_client_gets_controlled_503_for_both_routes(self):
        try:
            from fastapi import FastAPI
            from fastapi.testclient import TestClient
        except ImportError:
            self.skipTest("FastAPI test dependencies are installed in the integration CI phase")

        app = FastAPI()

        @app.get("/api/v1/models")
        def broken_legacy_handler():
            raise NameError("name 'list_models' is not defined")

        @app.post("/api/v1/models/register")
        def broken_legacy_register(body: dict):
            raise NameError("name 'register_model' is not defined")

        _install_models_route_guard(app)
        client = TestClient(app)

        get_response = client.get("/api/v1/models")
        self.assertEqual(get_response.status_code, 503)
        self.assertEqual(get_response.json()["detail"]["code"], "model_registry_unavailable")

        post_response = client.post("/api/v1/models/register", json={"name": "untrusted"})
        self.assertEqual(post_response.status_code, 503)
        self.assertEqual(post_response.json()["detail"]["code"], "model_registry_unavailable")


if __name__ == "__main__":
    unittest.main()
