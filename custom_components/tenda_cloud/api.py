"""Async client for the authenticated Tenda WiFi cloud device inventory."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import md5, sha1
from ipaddress import ip_address
import re
import time
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

from .calling_codes import CALLING_CODES

APP_VERSION = "4.7.8"
DISPATCH_SERVER = "https://app-cloud.tenda.com.cn:4433"
DISPATCH = "/td/td-app-disp/app_access/get/v1"
ACCOUNT_CHECK = "/td/td-user-api/internal/index/check/v1"
LOGIN = "/td/td-user-api/internal/login/password/v1"
TOKEN_REFRESH = "/td/td-user-api/internal/index/refresh/v1"
DEVICE_LIST = "/td/td-device-api/device-list/get/v1"

_SIGNATURE_SUFFIX = "501c0d9f-58fb-11ed-ba08-525400481a47"
_SESSION_ERRORS = {100410, 100413, 100416, 100417, 100418}
_ACCOUNT_ERRORS = {100421, 100422}
_REGIONAL_HOST = re.compile(r"[a-z0-9][a-z0-9-]*-cloud\.tenda\.com\.cn")
_DEVICE_GROUPS = ("router_devs", "mesh_devs", "extender_devs", "shared_devs")


class CloudError(Exception):
    """Transport, protocol, or cloud response error."""


class AuthError(CloudError):
    """The account or session could not be authenticated."""

type ClientInfo = dict[str, str | int | float]
type InternetInfo = dict[str, str | int | tuple[ClientInfo, ...]]


@dataclass(frozen=True)
class CloudDevice:
    """Device metadata and connectivity reported by Tenda Cloud."""

    name: str
    model: str | None
    online: bool | None
    restart_target: RestartTarget | None = None
    internet: InternetInfo | None = None


@dataclass(frozen=True)
class RestartTarget:
    """Cloud device-server address and device selection returned by Tenda."""

    host: str
    port: int
    serial: str
    mesh_id: str | None


def _restart_target(item: dict[str, Any], serial: str) -> RestartTarget | None:
    if item.get("is_old") is not True or str(item.get("product", "")).casefold() != "4g03v4":
        return None
    host = item.get("devserver_ip") or item.get("devserver_ipv6")
    port = item.get("devserver_port")
    if not isinstance(host, str) or type(port) not in (str, int):
        return None
    try:
        address = ip_address(host)
        port = int(port)
    except ValueError:
        return None
    if not address.is_global or address.is_multicast or not 1 <= port <= 65535:
        return None
    mesh_id = item.get("mesh_id")
    if not isinstance(mesh_id, str) or mesh_id.strip() in {"", "meshId"}:
        mesh_id = None
    return RestartTarget(str(address), port, serial, mesh_id)


def _password_digest(account: str, password: str) -> str:
    password_bytes = password.encode()
    value = password_bytes + b"\0" * (-len(password_bytes) % 4)
    value += sha1(account.encode(), usedforsecurity=False).digest()
    for _ in range(5):
        value = md5(value, usedforsecurity=False).digest()
    return value.hex()


def _regional_server(domain: Any, port: Any) -> str:
    if not isinstance(domain, str) or not _REGIONAL_HOST.fullmatch(domain):
        raise CloudError("Unexpected Tenda regional host")
    if type(port) not in (str, int) or str(port) not in {"443", "4433"}:
        raise CloudError("Unexpected Tenda regional port")
    return f"https://{domain}:{port}"


def _required_string(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise CloudError(f"Missing field in Tenda response: {key}")
    return value


def _parse_devices(data: dict[str, Any]) -> dict[str, CloudDevice]:
    if not any(group in data for group in _DEVICE_GROUPS) and data.get("dev_count") != 0:
        raise CloudError("Missing device inventory in Tenda response")
    devices: dict[str, CloudDevice] = {}
    for group in _DEVICE_GROUPS:
        items = data.get(group)
        if items is None:
            continue
        if not isinstance(items, list):
            raise CloudError("Malformed device inventory in Tenda response")
        for item in items:
            if not isinstance(item, dict):
                raise CloudError("Malformed device in Tenda response")
            serial = _required_string(item, "sn").strip()
            labels = (item.get(key) for key in ("mark", "ssid", "product"))
            name = next(
                (label.strip() for label in labels if isinstance(label, str) and label.strip()),
                f"Tenda {serial.upper()}",
            )
            model = item.get("product")
            state = item.get("state")
            devices.setdefault(
                serial.upper(),
                CloudDevice(
                    name,
                    model if isinstance(model, str) and model.strip() else None,
                    state == 1 if type(state) is int else None,
                    _restart_target(item, serial) if group == "router_devs" else None,
                ),
            )
    return devices


class TendaCloudClient:
    """Authenticate and read device status through the Tenda cloud API."""

    def __init__(
        self,
        session: ClientSession,
        terminal: str,
        *,
        server: str = "",
        uid: str = "",
        token: str = "",
    ) -> None:
        self._session = session
        self.terminal = terminal
        self.server = server
        self.uid = uid
        self.token = token

    async def _request(
        self,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        stamp = str(int(time.time()))
        dispatch = path == DISPATCH
        suffix = "Xs23" if dispatch else _SIGNATURE_SUFFIX
        headers = {
            "Content-Type": "application/json",
            "Terminal": self.terminal,
            "Platform": "android",
            "Version": APP_VERSION,
            "Timestamp": stamp,
            "Sig": md5(
                f"{self.terminal}{stamp}{suffix}".encode(), usedforsecurity=False
            ).hexdigest(),
        }
        if path == DEVICE_LIST:
            headers["Authorization"] = f"Bearer {self.token}"
        server = DISPATCH_SERVER if dispatch else self.server
        try:
            async with self._session.request(
                "POST" if body is not None else "GET",
                f"{server}{path}",
                json=body,
                params=params,
                headers=headers,
                allow_redirects=False,
                timeout=ClientTimeout(total=15),
            ) as response:
                if response.status == 401:
                    raise AuthError("Tenda authentication rejected")
                if response.status != 200:
                    raise CloudError(f"Tenda returned HTTP {response.status}")
                payload = await response.json(content_type=None)
        except (ClientError, TimeoutError, ValueError):
            raise CloudError("Could not read the Tenda HTTPS response") from None

        if not isinstance(payload, dict) or type(code := payload.get("code")) is not int:
            raise CloudError("Malformed Tenda response")
        if code in _SESSION_ERRORS or (
            path in {ACCOUNT_CHECK, LOGIN} and code in _ACCOUNT_ERRORS
        ):
            raise AuthError(f"Tenda authentication rejected ({code})")
        if code != 0:
            raise CloudError(f"Tenda cloud error ({code})")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise CloudError("Malformed data in Tenda response")
        return data

    async def async_login(
        self, email: str, password: str, country: str, language: str, timezone: str
    ) -> str:
        region = await self._request(
            DISPATCH, body={"temporary": False, "country_code": country, "email": email}
        )
        self.server = _regional_server(region.get("domain"), region.get("port"))
        account = await self._request(ACCOUNT_CHECK, body={"email": email})
        mode = _required_string(account, "encrypt_mode")
        field = "phone" if mode == "ENCRYPT_PHONE" else "email"
        digest = _password_digest(_required_string(account, field), password)
        data = await self._request(
            LOGIN,
            body={
                "email": email,
                "password": digest,
                "country_code": country,
                "phone_code": CALLING_CODES[country],
                "terminal": self.terminal,
                "language": language,
                "timezone": timezone,
                "push_token": "",
                "push_OS": "ali",
                "terminal_os": "Android",
                "source": "TENDA-WIFI",
                "app_version": APP_VERSION,
            },
        )
        uid = _required_string(data, "uid")
        self.token = _required_string(data, "access_token")
        self.uid = uid
        return digest

    async def async_devices(self) -> dict[str, CloudDevice]:
        params = {"uuid": self.uid}
        try:
            data = await self._request(DEVICE_LIST, params=params)
        except AuthError:
            data = await self._request(
                TOKEN_REFRESH,
                body={"access_token": self.token, "terminal": self.terminal},
            )
            self.token = _required_string(data, "access_token")
            data = await self._request(DEVICE_LIST, params=params)
        return _parse_devices(data)
