"""Verify legacy cloud restart with a simulated device server and no sockets."""

import asyncio
from hashlib import md5
import json
import struct
import unittest
from unittest.mock import AsyncMock, Mock, patch
import zlib

from custom_components.tenda_cloud.api import CloudError, RestartTarget, _parse_devices
from custom_components.tenda_cloud.legacy import (
    ActiveAppSessionError,
    RebootUnconfirmedError,
    _encrypt,
    _LOCAL_CIPHER,
    _session_material,
    async_internet_info,
    async_reboot,
)
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


_HEADER = struct.Struct("!BBBBHHHH4s")
_TARGET = RestartTarget("8.8.8.8", 11822, "TestSerial", None)
_DIGEST = "233bdbdfaf7566511585d734c0463a5b"
_LTE_STATUS = (
    b"\x08\x03\x12\x04+100\x1a\x04Test\x20\x02\x28\x00"
    b"\x32\x0810.0.0.1\x38\x80\x08\x40\x64\x48\x00"
    b"\x52\x06LTE 28\x5a\x03123\x62\x03-59"
)
_WIFI_STATUS = (
    b"\x08\x00\x12\x1a\x0a\x0a\x58\x0a\x62\x03Lab\x90\x01\x01"
    b"\x0a\x05\x58\x00\x90\x01\x01\x0a\x05\x58\x0a\x90\x01\x00"
)


class LegacyRestartTest(unittest.IsolatedAsyncioTestCase):
    async def simulate(
        self, *, other_app_online=False, reject_selection=False,
        drop_confirmation=False, read_status=False,
    ):
        reader = asyncio.StreamReader()
        writer = Mock()
        writer.drain = AsyncMock()
        challenge = b"1234567890123456"
        material = _session_material(b"0CEGwJJ" + challenge + b"test-user" + bytes.fromhex(_DIGEST))
        cipher = Cipher(algorithms.AES(material[:16]), modes.CBC(material[16:]))
        commands = []

        def received(frame):
            encrypted = len(commands) >= 2
            if encrypted:
                context = cipher.decryptor()
                frame = context.update(frame) + context.finalize()
            version, flags, source, seq, command, size, kind, status, _ = _HEADER.unpack_from(frame)
            self.assertEqual((version, source, status, flags), (0x24, 7, 0, 0x11 if encrypted else 0))
            payload = frame[16:16 + size]
            commands.append(kind if read_status and command == 213 else command)
            if command in {14, 16, 265, 211}:
                context = _LOCAL_CIPHER.decryptor()
                payload = (context.update(payload) + context.finalize())
                if encrypted:
                    payload = zlib.decompress(payload)
            status = 0
            if command == 14:
                self.assertEqual(json.loads(payload.rstrip(b"\x00"))["OS"], "android")
                reply, body = 15, bytes.fromhex("00040010") + challenge
            elif command == 16:
                proof = md5(material + b"tenda\0\0\0", usedforsecurity=False).digest()
                self.assertTrue(payload.rstrip(b"\0").endswith(bytes.fromhex("00060010") + proof))
                reply, body = 17, b'{"COMPRESS":1,"ENCRYPT":1}'
            elif command == 265:
                registration = json.loads(payload)
                self.assertEqual(registration["DevID"], "test-terminal")
                self.assertEqual(registration["AutoLogin"], 0)
                if other_app_online:
                    reply, body, status = 1, b"", 18
                else:
                    reply, body = 266, b""
            elif command == 211:
                self.assertEqual(json.loads(payload), {"DEV_SN": "TestSerial"})
                status = 9 if reject_selection else 0
                reply, body = 212, b""
            elif read_status:
                self.assertEqual((command, payload), (213, b""))
                replies = {
                    0x0607: b"\x32" + bytes([len(_LTE_STATUS)]) + _LTE_STATUS,
                    0x0608: b"\x3a\x02\x08\x00",
                    0x0101: b"\x1a\x03\x18\xac\x02",
                    0x0109: b"\x0a\x0734.5 MB\x20\x0f",
                    0x0A00: _WIFI_STATUS,
                }
                reply, body = 213, zlib.compress(replies[kind])
            else:
                self.assertEqual((command, kind, payload), (213, 0x0103, b""))
                if drop_confirmation:
                    reader.feed_eof()
                    return
                reply, body = 213, zlib.compress(b"\x08\x00")
            response = _HEADER.pack(
                0x24, flags, 3, seq, reply, len(body), kind, status, b"\0" * 4
            ) + body
            reader.feed_data(_encrypt(cipher, response) if encrypted else response)

        writer.write.side_effect = received
        with patch("custom_components.tenda_cloud.legacy.asyncio.open_connection",
                   new_callable=AsyncMock, return_value=(reader, writer)) as connect:
            operation = async_internet_info if read_status else async_reboot
            action = operation(_TARGET, "test-user", "test-terminal", _DIGEST, "it-IT", "UTC+1")
            if other_app_online:
                with self.assertRaises(ActiveAppSessionError):
                    await action
            elif drop_confirmation:
                with self.assertRaises(RebootUnconfirmedError):
                    await action
            elif reject_selection:
                with self.assertRaises(CloudError):
                    await action
            elif read_status:
                self.assertEqual(await action, {
                    "sim_status": "ready", "connection_status": "connected",
                    "sim_number": "+100", "imei": "123", "carrier": "Test",
                    "mobile_network": "4G", "access_band": "LTE 28",
                    "signal_quality": "excellent", "signal_strength": -59,
                    "wan_ip": "10.0.0.1", "data_used": round(34.5 * 1024**2), "statistics_start": 15,
                    "upload_speed": 800,
                    "download_speed": 0, "uptime": 300,
                    "wifi_clients": ({
                        "access_type": "2.4 GHz", "access_type_code": 10,
                        "hostname": "Lab", "name": "Lab", "online": 1,
                    },),
                })
            else:
                await action
            connect.assert_awaited_once_with(_TARGET.host, _TARGET.port)
        writer.close.assert_called_once()
        return commands

    async def test_authenticated_reboot_publishes_one_command(self):
        self.assertEqual(await self.simulate(), [14, 16, 265, 211, 213])

    async def test_active_app_session_does_not_send_reboot(self):
        self.assertEqual(await self.simulate(other_app_online=True), [14, 16, 265])

    async def test_refused_device_selection_sends_no_reboot(self):
        self.assertEqual(await self.simulate(reject_selection=True), [14, 16, 265, 211])

    async def test_missing_confirmation_does_not_retry_reboot(self):
        self.assertEqual(await self.simulate(drop_confirmation=True), [14, 16, 265, 211, 213])

    async def test_internet_info_sends_only_read_requests(self):
        self.assertEqual(await self.simulate(read_status=True), [14, 16, 265, 211, 0x607, 0x608, 0x101, 0x109, 0xA00])

    def test_only_supported_owned_devices_get_a_restart_target(self):
        modem = {
            "sn": _TARGET.serial, "product": "4G03V4", "is_old": True, "state": 1,
            "devserver_ip": _TARGET.host, "devserver_port": str(_TARGET.port),
        }
        cases = {
            "router_devs": [modem, {**modem, "sn": "LOCAL", "devserver_ip": "127.0.0.1"}],
            "shared_devs": [{**modem, "sn": "SHARED"}],
        }
        devices = _parse_devices(cases)
        self.assertEqual(devices["TESTSERIAL"].restart_target, _TARGET)
        self.assertIsNone(devices["LOCAL"].restart_target)
        self.assertIsNone(devices["SHARED"].restart_target)
