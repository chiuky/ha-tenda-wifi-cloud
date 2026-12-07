"""Verify the Tenda protocol without contacting a user account or device."""

import unittest
from unittest.mock import Mock, patch

from custom_components.tenda_cloud.api import (
    ACCOUNT_CHECK,
    DEVICE_LIST,
    DISPATCH,
    DISPATCH_SERVER,
    LOGIN,
    TOKEN_REFRESH,
    AuthError,
    CloudDevice,
    CloudError,
    TendaCloudClient,
    _password_digest,
)

EU_SERVER = "https://eu-cloud.tenda.com.cn:443"


class Response:
    """Minimal async HTTP response context used by the cloud client."""

    def __init__(self, data=None, *, code=0, status=200):
        self.payload = {"code": code, "data": data}
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return None

    async def json(self, *, content_type=None):
        return self.payload


class TendaApiTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = Mock()
        self.client = TendaCloudClient(self.session, "terminal-1")

    def test_password_digest_matches_openssl_vector(self):
        self.assertEqual(
            _password_digest("a@example.invalid", "password123"),
            "c020174bfd72aa6935eced8519f16855",
        )

    async def test_login_and_device_inventory(self):
        self.session.request.side_effect = [
            Response({"domain": "eu-cloud.tenda.com.cn", "port": 443}),
            Response({"encrypt_mode": "ENCRYPT_EMAIL", "email": "a@example.invalid"}),
            Response({"uid": "account-1", "access_token": "token-1"}),
            Response(
                {
                    "router_devs": [{"sn": "abc", "state": 1, "product": "4G09"}],
                    "mesh_devs": [{"sn": "def", "state": 0, "mark": "Studio"}],
                    "extender_devs": None,
                    "shared_devs": [{"sn": "ABC", "state": 0, "mark": "Duplicate"}],
                }
            ),
        ]
        with patch("custom_components.tenda_cloud.api.time.time", return_value=1780000000):
            await self.client.async_login("a@example.invalid", "password", "IT", "it", "GMT+01:00")
            devices = await self.client.async_devices()

        calls = self.session.request.call_args_list
        self.assertEqual(
            [call.args for call in calls],
            [
                ("POST", DISPATCH_SERVER + DISPATCH),
                ("POST", EU_SERVER + ACCOUNT_CHECK),
                ("POST", EU_SERVER + LOGIN),
                ("GET", EU_SERVER + DEVICE_LIST),
            ],
        )
        self.assertEqual(
            calls[0].kwargs["json"],
            {"temporary": False, "country_code": "IT", "email": "a@example.invalid"},
        )
        self.assertEqual(
            calls[2].kwargs["json"]["password"], "233bdbdfaf7566511585d734c0463a5b"
        )
        self.assertEqual(calls[2].kwargs["json"]["phone_code"], "+39")
        self.assertEqual(calls[3].kwargs["headers"]["Authorization"], "Bearer token-1")
        self.assertEqual(calls[3].kwargs["params"], {"uuid": "account-1"})
        self.assertTrue(all(call.kwargs["allow_redirects"] is False for call in calls))
        self.assertEqual(
            devices,
            {
                "ABC": CloudDevice("4G09", "4G09", True),
                "DEF": CloudDevice("Studio", None, False),
            },
        )

    async def test_expired_token_refreshes_once(self):
        self.client.server = EU_SERVER
        self.client.uid = "account-1"
        self.client.token = "old-token"
        self.session.request.side_effect = [
            Response(code=100418),
            Response({"access_token": "new-token"}),
            Response({"dev_count": 0}),
        ]
        self.assertEqual(await self.client.async_devices(), {})
        self.assertEqual(self.client.token, "new-token")
        refresh, retry = self.session.request.call_args_list[1:]
        self.assertEqual(refresh.args, ("POST", EU_SERVER + TOKEN_REFRESH))
        self.assertEqual(
            refresh.kwargs["json"],
            {"access_token": "old-token", "terminal": "terminal-1"},
        )
        self.assertNotIn("Authorization", refresh.kwargs["headers"])
        self.assertEqual(retry.kwargs["headers"]["Authorization"], "Bearer new-token")

    async def test_revoked_session_requires_reauthentication(self):
        self.client.server = EU_SERVER
        self.session.request.side_effect = [
            Response(code=100417),
            Response(code=100413),
        ]
        with self.assertRaises(AuthError):
            await self.client.async_devices()
        self.assertEqual(self.session.request.call_count, 2)

    async def test_untrusted_dispatch_host_is_rejected(self):
        self.session.request.return_value = Response(
            {"domain": "eu-cloud.tenda.com.cn.example.invalid", "port": 443}
        )
        with self.assertRaises(CloudError):
            await self.client.async_login("a@example.invalid", "password", "IT", "it", "GMT+01:00")
        self.session.request.assert_called_once()

    async def test_malformed_inventory_does_not_mark_devices_offline(self):
        self.client.server = EU_SERVER
        self.session.request.return_value = Response({"router_devs": {"state": 1}})
        with self.assertRaises(CloudError):
            await self.client.async_devices()
