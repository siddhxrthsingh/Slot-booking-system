import unittest
from unittest.mock import patch

from app.services import auth_service
from app.services.auth_service import (
    PesuAuthRateLimited,
    get_pesu_auth_endpoint,
    verify_admin_credentials,
    verify_pesu_credentials,
)

EXPECTED = "https://pesuauth.onrender.com/authenticate"


class FakeResponse:
    def __init__(self, status_code=200, body=None):
        self.status_code = status_code
        self._body = body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


def _client_factory(response, calls):
    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, json=None, **kw):
            calls.append((url, json))
            return response

    return lambda **kw: FakeClient()


async def _call(response, calls=None, env="production"):
    calls = calls if calls is not None else []
    with patch.object(auth_service.httpx, "AsyncClient", _client_factory(response, calls)), \
            patch.object(auth_service.settings, "app_env", env):
        return await verify_pesu_credentials("PES1UG22CS001", "pw")


class EndpointUrlTests(unittest.TestCase):
    def _url(self, configured):
        with patch.object(auth_service.settings, "pesu_auth_url", configured):
            return get_pesu_auth_endpoint()

    def test_bare_base_url(self):
        self.assertEqual(self._url("https://pesuauth.onrender.com"), EXPECTED)

    def test_trailing_slash(self):
        self.assertEqual(self._url("https://pesuauth.onrender.com/"), EXPECTED)

    def test_already_full(self):
        self.assertEqual(self._url(EXPECTED), EXPECTED)
        self.assertEqual(self._url(EXPECTED + "/"), EXPECTED)


class VerifyPesuTests(unittest.IsolatedAsyncioTestCase):
    async def test_request_url_and_payload(self):
        calls = []
        body = {"status": True, "profile": {"srn": "S1", "campus": "RR"}}
        with patch.object(auth_service.settings, "pesu_auth_url", "https://pesuauth.onrender.com"):
            profile = await _call(FakeResponse(200, body), calls)
        self.assertEqual(calls[0][0], EXPECTED)
        self.assertEqual(
            calls[0][1], {"username": "PES1UG22CS001", "password": "pw", "profile": True}
        )
        self.assertEqual(profile["srn"], "S1")

    async def test_invalid_credentials_returns_none(self):
        self.assertIsNone(await _call(FakeResponse(401, {"status": False})))

    async def test_status_false_returns_none(self):
        self.assertIsNone(await _call(FakeResponse(200, {"status": False})))

    async def test_429_raises_rate_limited(self):
        with self.assertRaises(PesuAuthRateLimited):
            await _call(FakeResponse(429))

    async def test_405_and_503_raise(self):
        for code in (405, 502, 503):
            with self.assertRaises(auth_service.httpx.RequestError):
                await _call(FakeResponse(code))

    async def test_malformed_body_raises(self):
        with self.assertRaises(ValueError):
            await _call(FakeResponse(200, ["not", "a", "dict"]))
        with self.assertRaises(ValueError):
            await _call(FakeResponse(200, ValueError("bad json")))


class AdminUnaffectedTests(unittest.IsolatedAsyncioTestCase):
    async def test_admin_login_makes_no_http_call(self):
        with patch.object(auth_service.settings, "admin_employee_ids", "EMP001"), \
                patch.object(auth_service.settings, "admin_password", "pw"), \
                patch.object(auth_service.httpx, "AsyncClient", side_effect=AssertionError):
            profile = await verify_admin_credentials("emp001", "pw")
        self.assertEqual(profile["role"], "admin")


if __name__ == "__main__":
    unittest.main()
