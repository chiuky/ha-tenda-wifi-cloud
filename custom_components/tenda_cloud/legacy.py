"""Authenticated reboot for the 4G03V4 legacy cloud transport."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from hashlib import md5, sha1
import json
from struct import Struct
import zlib

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .api import AuthError, CloudError, InternetInfo, RestartTarget
from .clients import decode_wifi_clients
from .internet import decode_lte_info, decode_mobile_data, decode_sim_status, decode_system_error, decode_uptime

_HEADER = Struct("!BBBBHHHH4s")
_TLV = Struct("!HH")
_LOCAL_CIPHER = Cipher(algorithms.AES(b"MQTTAESCBC128123"), modes.CBC(b"1234567890abcdef"))
_SEED = b"0CEGwJJ"
_SALT = b"tenda\0\0\0"
_REBOOT_CODE = 0x0103
_OTHER_APP_ONLINE = 18


class ActiveAppSessionError(CloudError):
    """Tenda already has another app session online for the account."""


class RebootUnconfirmedError(CloudError):
    """The reboot was sent but no valid confirmation arrived."""


def _session_material(secret: bytes) -> bytes:
    """Derive the AES key and IV using the legacy app's EVP parameters."""
    digest = b""
    material = b""
    for _ in range(2):
        digest = sha1(digest + secret + _SALT, usedforsecurity=False).digest()
        for _ in range(4):
            digest = sha1(digest, usedforsecurity=False).digest()
        material += digest
    return material[:32]


def _encrypt(cipher: Cipher, payload: bytes) -> bytes:
    context = cipher.encryptor()
    return context.update(payload + b"\0" * (-len(payload) % 16)) + context.finalize()


def _challenge(payload: bytes) -> bytes:
    while len(payload) >= _TLV.size:
        kind, length = _TLV.unpack_from(payload)
        if length > len(payload) - _TLV.size:
            break
        if kind == 4 and length:
            return payload[_TLV.size : _TLV.size + length]
        payload = payload[_TLV.size + length :]
    raise CloudError("Missing challenge from the Tenda device server")


def _json(data: dict[str, str | int]) -> bytes:
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()


class _DeviceConnection:
    """Read and write frames on one authenticated device-server connection."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader = reader
        self.writer = writer
        self.cipher: Cipher | None = None
        self.compress = False
        self.sequence = 0

    async def exchange(
        self,
        command: int,
        reply: int,
        payload: bytes = b"",
        *,
        request_type: int = 0xFFFF,
    ) -> bytes:
        self.sequence += 1
        flags = int(self.cipher is not None) | (int(self.compress) << 4)
        if payload and self.compress:
            payload = zlib.compress(payload)
        if payload and command in {14, 16, 211, 265, 299}:
            payload = _encrypt(_LOCAL_CIPHER, payload)
        frame = _HEADER.pack(
            0x24, flags, 7, self.sequence, command, len(payload), request_type, 0,
            b"\x01\0\0\0",
        ) + payload
        self.writer.write(_encrypt(self.cipher, frame) if self.cipher else frame)
        await self.writer.drain()

        while True:
            header = await self.reader.readexactly(_HEADER.size)
            decryptor = self.cipher.decryptor() if self.cipher else None
            if decryptor:
                header = decryptor.update(header)
            version, flags, _, seq, code, size, kind, status, _ = _HEADER.unpack(header)
            if (version & 0x0F) != 4:
                raise CloudError("Malformed Tenda device-server frame")
            body = await self.reader.readexactly(size + (-size % 16 if decryptor else 0))
            if decryptor:
                body = (decryptor.update(body) + decryptor.finalize())[:size]
            if seq != self.sequence:
                continue
            if status == _OTHER_APP_ONLINE:
                raise ActiveAppSessionError("Another Tenda WiFi app session is online (18)")
            if code == 1 or status:
                error = AuthError if command in {14, 16, 265} else CloudError
                raise error(f"Tenda device server rejected request ({status})")
            if code != reply or (request_type != 0xFFFF and kind != request_type):
                raise CloudError("Unexpected response from the Tenda device server")
            if body and flags & 0xF0:
                stream = zlib.decompressobj()
                body = stream.decompress(body, 65536)
                if not stream.eof:
                    raise CloudError("Invalid compressed Tenda response")
            return body


@asynccontextmanager
async def _device_session(
    target: RestartTarget,
    uid: str,
    terminal: str,
    password_digest: str,
    language: str,
    timezone: str,
) -> AsyncIterator[_DeviceConnection]:
    """Open one authenticated session for a selected owned modem."""
    writer = None
    try:
        async with asyncio.timeout(10):
            reader, writer = await asyncio.open_connection(target.host, target.port)
            connection = _DeviceConnection(reader, writer)
            # Authenticate to the device server before selecting a modem.
            challenge = _challenge(
                await connection.exchange(14, 15, _json({"VERSION": "4.6.3", "OS": "android"}))
            )
            account = uid.encode()
            material = _session_material(
                _SEED + challenge + account + bytes.fromhex(password_digest)
            )
            legacy = _session_material(_SEED)
            account_cipher = Cipher(algorithms.AES(legacy[:16]), modes.CBC(legacy[16:]))
            encrypted_account = _encrypt(account_cipher, account)
            proof = md5(material + _SALT, usedforsecurity=False).digest()
            settings = json.loads(await connection.exchange(
                16, 17,
                _TLV.pack(5, len(encrypted_account)) + encrypted_account
                + _TLV.pack(6, len(proof)) + proof,
            ))
            if not isinstance(settings, dict) or settings.get("ENCRYPT") != 1:
                raise CloudError("Tenda did not enable encryption for the device session")
            connection.cipher = Cipher(algorithms.AES(material[:16]), modes.CBC(material[16:]))
            connection.compress = settings.get("COMPRESS") == 1
            await connection.exchange(
                265, 266, _json({
                    "UserID": uid, "DevID": terminal, "DevToken": "", "OS": "Android",
                    "LANGUAGE": language, "AutoLogin": 0, "TimeZone": timezone, "PushOs": "ali",
                }),
            )
            route = {"DEV_SN": target.serial}
            bind = 211
            if target.mesh_id:
                route["DEV_MESH"] = target.mesh_id
                bind = 299
            await connection.exchange(bind, bind + 1, _json(route))
        yield connection
    except (OSError, EOFError, ValueError, zlib.error):
        raise CloudError("Could not complete the Tenda device session") from None
    finally:
        if writer is not None:
            writer.close()


async def async_reboot(
    target: RestartTarget, uid: str, terminal: str, password_digest: str,
    language: str, timezone: str,
) -> None:
    """Issue a single reboot request without retrying an ambiguous outcome."""
    async with _device_session(target, uid, terminal, password_digest, language, timezone) as connection:
        try:
            async with asyncio.timeout(10):
                body = await connection.exchange(213, 213, request_type=_REBOOT_CODE)
        except (OSError, EOFError, zlib.error):
            body = b""
        result = decode_system_error(body)
        if result is None:
            raise RebootUnconfirmedError(
                "Tenda did not confirm the reboot. Check the modem uptime before trying again."
            )
        if result != 0:
            raise CloudError("The modem rejected the reboot request")


async def async_internet_info(
    target: RestartTarget, uid: str, terminal: str, password_digest: str,
    language: str, timezone: str,
) -> InternetInfo:
    """Read the modem's LTE and SIM status without changing its settings."""
    async with _device_session(target, uid, terminal, password_digest, language, timezone) as connection:
        data: InternetInfo = {}
        for key, command, decode in (
            (None, 0x0607, decode_lte_info),
            ("sim_status", 0x0608, decode_sim_status),
            ("uptime", 0x0101, decode_uptime),
            (None, 0x0109, decode_mobile_data),
            ("wifi_clients", 0x0A00, decode_wifi_clients),
        ):
            try:
                async with asyncio.timeout(5):
                    value = decode(await connection.exchange(213, 213, request_type=command))
            except (OSError, EOFError, zlib.error):
                # A partially read frame can no longer be decoded on this stream.
                if not data:
                    raise CloudError("Tenda did not return the modem's Internet info") from None
                break
            except CloudError:
                continue
            if isinstance(value, dict):
                data.update(value)
            elif key is not None and value is not None:
                data[key] = value
        if not data:
            raise CloudError("Tenda did not return any Internet or system status")
        return data
