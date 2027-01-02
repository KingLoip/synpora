"""Regression coverage for fail-closed legacy model-registry routes."""
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend.app.saas_api import _install_market_route_alias, _install_models_route_guard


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

        @app.get("/api/v1/hardware/device-profiles")
        def broken_hardware_profiles():
            raise NameError("name 'list_profiles' is not defined")

        @app.get("/api/v1/hardware/adapters")
        def broken_hardware_adapters():
            raise NameError("name 'list_adapters' is not defined")

        @app.get("/api/v1/market")
        def broken_legacy_market():
            raise RuntimeError("legacy market handler must not run")

        _install_market_route_alias(app, lambda: {"status": "live-handler"})
        _install_models_route_guard(app)
        client = TestClient(app)

        get_response = client.get("/api/v1/models")
        self.assertEqual(get_response.status_code, 503)
        self.assertEqual(get_response.json()["detail"]["code"], "model_registry_unavailable")

        post_response = client.post("/api/v1/models/register", json={"name": "untrusted"})
        self.assertEqual(post_response.status_code, 503)
        self.assertEqual(post_response.json()["detail"]["code"], "model_registry_unavailable")

        profiles_response = client.get("/api/v1/hardware/device-profiles")
        self.assertEqual(profiles_response.status_code, 503)
        self.assertEqual(profiles_response.json()["detail"]["code"], "hardware_catalog_unavailable")

        adapters_response = client.get("/api/v1/hardware/adapters")
        self.assertEqual(adapters_response.status_code, 503)
        self.assertEqual(adapters_response.json()["detail"]["code"], "hardware_catalog_unavailable")

        market_response = client.get("/api/v1/market")
        self.assertEqual(market_response.status_code, 200)
        self.assertEqual(market_response.json(), {"status": "live-handler"})


    def test_hardware_catalog_get_503_precedes_broken_legacy_handlers(self):
        app = FakeApp()
        paths = ("/api/v1/hardware/device-profiles", "/api/v1/hardware/adapters")
        broken = {}
        for path in paths:
            def broken_handler(path=path):
                raise NameError("missing packaged hardware catalogue helper")
            broken[path] = broken_handler
            app.router.routes.append(FakeRoute(path, broken_handler))

        with patch.dict(sys.modules, {"fastapi": SimpleNamespace(HTTPException=FakeHTTPException)}):
            _install_models_route_guard(app)

        for path in paths:
            with self.subTest(path=path):
                path_routes = [r for r in app.router.routes if r.path == path]
                self.assertEqual(len(path_routes), 2)
                self.assertIsNot(path_routes[0].endpoint, broken[path])
                with self.assertRaises(FakeHTTPException) as raised:
                    path_routes[0].endpoint()
                self.assertEqual(raised.exception.status_code, 503)
                self.assertEqual(raised.exception.detail["code"], "hardware_catalog_unavailable")

    def test_market_compatibility_alias_precedes_legacy_route(self):
        app = FakeApp()

        def broken_legacy_market():
            raise RuntimeError("legacy market handler must not run")

        app.router.routes.append(FakeRoute("/api/v1/market", broken_legacy_market))
        _install_market_route_alias(app, lambda: {"status": "live-handler"})

        routes = [r for r in app.router.routes if r.path == "/api/v1/market"]
        self.assertEqual(len(routes), 2)
        self.assertIsNot(routes[0].endpoint, broken_legacy_market)
        self.assertEqual(routes[0].endpoint(), {"status": "live-handler"})



if __name__ == "__main__":
    unittest.main()
