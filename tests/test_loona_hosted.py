"""Contract tests for the shared router mounted inside a host application."""

import asyncio
from importlib.util import find_spec
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from test_loona_api import FakePilot


@unittest.skipUnless(find_spec("fastapi"), "Potrzebne FastAPI")
class HostedRouterTest(unittest.TestCase):
    def setUp(self):
        from fastapi import FastAPI
        from fastapi.responses import Response

        from loona_robot.http import create_router, create_web_router

        self.controller = FakePilot()
        self.controller.info = Mock(return_value={"configured": False, "host": "private"})
        self.controller.status = Mock(wraps=self.controller.status)
        self.controller.refresh_session = Mock(side_effect=lambda identifier: identifier == "owner")
        self.controller.media["existing"] = SimpleNamespace(phase="connected")
        self.app = FastAPI()
        api = create_router(self.controller, prefix="/api/loona/v1", setup_enabled=False, passive_status=True)
        web = create_web_router(
            self.controller, prefix="/api/loona/pilot", api_prefix="/api/loona/v1",
            passive_status=True, standalone_setup=False,
        )
        self.app.include_router(api)
        self.app.include_router(web)
        self.routes = [*api.routes, *web.routes]
        self.app.add_api_route("/another-module", lambda: Response(status_code=204))

    def endpoint(self, method, path):
        return next(route.endpoint for route in self.routes
                    if route.path == path and method in route.methods)

    def test_status_is_passive_and_configuration_exposes_only_readiness(self):
        from fastapi import Response

        response = Response()
        self.endpoint("GET", "/api/loona/v1/status")(response)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.controller.status.assert_called_once_with(touch=False)
        self.assertEqual(self.endpoint("GET", "/api/loona/v1/configuration")(), {"configured": False})
        self.assertNotIn("/api/loona/v1/setup", self.app.openapi()["paths"])

    def test_status_preserves_independent_battery_age_without_exposing_clock(self):
        from loona_robot.http.schemas import Readings

        fields = dict(battery=82, mode=1000, posture=50000, firmware=None, volume=None,
                      time="2026-12-20T12:00:00Z", age_seconds=0.25)
        self.assertIsNone(Readings(**fields).battery_age_seconds)
        result = Readings(**fields, battery_age_seconds=31.5, battery_sample_at=123).model_dump()
        self.assertEqual(result["battery_age_seconds"], 31.5)
        self.assertEqual(result["age_seconds"], 0.25)
        self.assertNotIn("battery_sample_at", result)

    def test_heartbeat_calls_only_the_current_session_and_paths_stay_namespaced(self):
        from fastapi import HTTPException, Response

        from loona_robot.http.schemas import PilotHeartbeat

        heartbeat = self.endpoint("POST", "/api/loona/v1/pilot/heartbeat")
        with self.assertRaises(HTTPException) as unavailable:
            heartbeat(PilotHeartbeat(operation_id="foreign"))
        self.assertEqual(unavailable.exception.status_code, 409)
        self.assertEqual(heartbeat(PilotHeartbeat(operation_id="owner")).status_code, 204)
        self.assertEqual(self.controller.calls, [])
        response = Response()
        operation = self.endpoint("POST", "/api/loona/v1/pilot")(response)
        self.assertEqual(response.headers["location"], "/api/loona/v1/operations/" + operation["id"])

    def test_view_and_media_use_host_api_prefix_and_relative_assets(self):
        view = self.endpoint("GET", "/api/loona/pilot/")().body
        self.assertIn(b'name="loona-api-prefix" content="/api/loona/v1"', view)
        self.assertIn(b'name="loona-passive-status" content="true"', view)
        self.assertIn(b'name="loona-standalone-setup" content="false"', view)
        self.assertIn(b'src="./panel.js"', view)
        media = self.endpoint("GET", "/api/loona/pilot/media/")("existing")
        self.assertIn(b'name="loona-api-prefix" content="/api/loona/v1"', media.body)
        self.assertEqual(media.headers["x-frame-options"], "SAMEORIGIN")
        docs = self.endpoint("GET", "/api/loona/pilot/docs")(SimpleNamespace(app=self.app))
        self.assertIn("/api/loona/v1/status", docs)
        self.assertNotIn("/another-module", docs)


    def test_setup_disabled_exposes_configuration_with_active_status(self):
        from loona_robot.http import create_router

        router = create_router(self.controller, setup_enabled=False)
        endpoint = next(route.endpoint for route in router.routes if route.path == "/api/v1/configuration")
        self.assertEqual(endpoint(), {"configured": False})

    def test_cross_origin_mutations_are_rejected_before_acting(self):
        from starlette.requests import Request

        path = "/api/loona/v1/pilot"
        for method, headers in (
            ("POST", [(b"origin", b"https://unrelated.example")]),
            ("POST", [(b"sec-fetch-site", b"cross-site")]),
            ("DELETE", [(b"origin", b"https://unrelated.example")]),
        ):
            with self.subTest(method=method, headers=headers):
                route = next(route for route in self.routes if route.path == path and method in route.methods)
                request = Request({"type": "http", "method": method, "path": path, "scheme": "http",
                                   "headers": [(b"host", b"localhost:3300"), *headers]})
                response = asyncio.run(route.get_route_handler()(request))
                self.assertEqual(response.status_code, 403)
        self.assertEqual(self.controller.calls, [])
