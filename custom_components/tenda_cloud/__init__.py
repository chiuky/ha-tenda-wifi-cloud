"""Set up Tenda Cloud and poll the account's device inventory."""

import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
import logging
from time import monotonic

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ACCESS_TOKEN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import AuthError, CloudDevice, CloudError, TendaCloudClient
from .const import (
    CONF_COUNTRY_CODE,
    CONF_RESTART_DIGEST,
    CONF_SERVER,
    CONF_TERMINAL,
    CONF_UID,
    DOMAIN,
)
from .legacy import ActiveAppSessionError, RebootUnconfirmedError, async_internet_info, async_reboot

_LOGGER = logging.getLogger(__name__)
_PLATFORMS = (Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR)
_INTERNET_MIN_INTERVAL = timedelta(minutes=5).total_seconds()
_MANUAL_DIAGNOSTICS_INTERVAL = 30
_REBOOT_CHECK_DELAY = 80
_REBOOT_RETRY_INTERVAL = 30
_REBOOT_RECOVERY_LIMIT = timedelta(minutes=5)
_REBOOT_WINDOW = timedelta(minutes=3)


class TendaCoordinator(DataUpdateCoordinator[dict[str, CloudDevice]]):
    """Keep cloud connectivity and the current session token up to date."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(minutes=2),
            always_update=False,
        )
        self._entry = entry
        self._restart_lock = asyncio.Lock()
        self._device_lock = asyncio.Lock()
        self._last_internet_read: dict[str, float] = {}
        self._manual_diagnostics: dict[str, Callable[[], None]] = {}
        self._reboot_checks: dict[str, float] = {}
        self._reboot_wait_until: dict[str, float] = {}
        self._cancel_reboot_refresh: Callable[[], None] | None = None
        self._closing = False
        self.restart_results: dict[str, tuple[str, datetime]] = {}
        self.last_diagnostics: dict[str, datetime] = {}
        self.last_boot: dict[str, datetime] = {}
        self._client = TendaCloudClient(
            async_get_clientsession(hass),
            entry.data[CONF_TERMINAL],
            server=entry.data[CONF_SERVER],
            uid=entry.data[CONF_UID],
            token=entry.data[CONF_ACCESS_TOKEN],
        )

    async def _async_update_data(self) -> dict[str, CloudDevice]:
        try:
            devices = await self._client.async_devices()
        except AuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except CloudError as err:
            raise UpdateFailed(str(err)) from err
        finally:
            token = self._client.token
            if token != self._entry.data[CONF_ACCESS_TOKEN]:
                self.hass.config_entries.async_update_entry(
                    self._entry, data={**self._entry.data, CONF_ACCESS_TOKEN: token}
                )
        if digest := self._entry.data.get(CONF_RESTART_DIGEST):
            await self._async_update_internet(devices, digest)
        return devices

    async def _async_update_internet(self, devices: dict[str, CloudDevice], digest: str) -> None:
        """Reuse recent diagnostics without opening a new session each inventory poll."""
        self._last_internet_read = {
            serial: last for serial, last in self._last_internet_read.items() if serial in devices
        }
        due_devices = []
        previous = self.data or {}
        now = monotonic()
        for serial, device in devices.items():
            if not device.online or not device.restart_target:
                continue
            check_due = self._reboot_checks.get(serial)
            if check_due is not None and now < check_due:
                continue
            old = previous.get(serial)
            if old and old.restart_target == device.restart_target:
                devices[serial] = replace(device, internet=old.internet)
            interval = (
                _MANUAL_DIAGNOSTICS_INTERVAL if serial in self._manual_diagnostics
                else _INTERNET_MIN_INTERVAL
            )
            last_read = self._last_internet_read.get(serial)
            if (
                (last_read is None or now >= last_read + interval or check_due is not None)
                and not self._restart_lock.locked()
            ):
                due_devices.append((serial, device))
        if due_devices:
            async with self._device_lock:
                for serial, device in due_devices:
                    if self._restart_lock.locked():
                        break
                    if serial in self._reboot_checks:
                        self._reboot_checks[serial] = monotonic() + _REBOOT_RETRY_INTERVAL
                    self._last_internet_read[serial] = monotonic()
                    self.async_update_listeners()
                    try:
                        internet = await async_internet_info(
                            device.restart_target, *self._device_credentials(digest)
                        )
                    except CloudError as err:
                        _LOGGER.debug("Could not read Tenda Internet info: %s", err)
                        devices[serial] = device
                    else:
                        devices[serial] = replace(device, internet=internet)
                        observed_at = dt_util.utcnow()
                        self.last_diagnostics[serial] = observed_at
                        if isinstance(uptime := internet.get("uptime"), int):
                            booted_at = observed_at - timedelta(seconds=uptime)
                            self.last_boot[serial] = booted_at
                            self._record_reboot_observation(serial, booted_at)
                        if "uptime" in internet and "connection_status" in internet:
                            self._reboot_checks.pop(serial, None)
                            self._reboot_wait_until.pop(serial, None)
            # A fresh timestamp matters even if all reported modem values stayed the same.
            self.hass.loop.call_soon(self.async_update_listeners)

    def _schedule_reboot_refresh(self) -> None:
        if self._cancel_reboot_refresh is not None:
            self._cancel_reboot_refresh()
            self._cancel_reboot_refresh = None
        if self._reboot_checks and not self._closing:
            delay = max(0, min(self._reboot_checks.values()) - monotonic())
            self._cancel_reboot_refresh = async_call_later(self.hass, delay, self._async_reboot_refresh)

    async def _async_reboot_refresh(self, _now: datetime) -> None:
        """Recover sensors without reloading the entry or resending the reboot."""
        self._cancel_reboot_refresh = None
        if self._closing:
            return
        now = dt_util.utcnow()
        for serial in tuple(self._reboot_checks):
            if now - self.restart_results[serial][1] > _REBOOT_RECOVERY_LIMIT:
                self._reboot_checks.pop(serial)
                self._reboot_wait_until.pop(serial, None)
        if self._reboot_checks:
            await self.async_refresh()
        retry_at = monotonic() + _REBOOT_RETRY_INTERVAL
        for serial, due in self._reboot_checks.items():
            if due <= monotonic():
                self._reboot_checks[serial] = retry_at
        self._schedule_reboot_refresh()
        self.async_update_listeners()

    async def async_shutdown(self) -> None:
        self._closing = True
        for cancel_refresh in self._manual_diagnostics.values():
            cancel_refresh()
        self._manual_diagnostics.clear()
        self._reboot_checks.clear()
        self._reboot_wait_until.clear()
        self._schedule_reboot_refresh()
        await super().async_shutdown()

    def _record_reboot_observation(self, serial: str, booted_at: datetime) -> None:
        """Confirm a recent reboot only when a fresh modem uptime proves it."""
        result = self.restart_results.get(serial)
        if result is None or result[0] not in {"acknowledged", "unconfirmed"}:
            return
        requested_at = result[1]
        if requested_at <= booted_at <= requested_at + _REBOOT_WINDOW:
            self.restart_results[serial] = "verified", requested_at
            self.async_update_listeners()

    def _device_credentials(self, digest: str) -> tuple[str, str, str, str, str]:
        zone = dt_util.now().strftime("%z")
        hour_offset = int(zone[:3])
        timezone = f"UTC{hour_offset:+d}" if hour_offset else "UTC"
        language = f"{self.hass.config.language}-{self._entry.data[CONF_COUNTRY_CODE]}"
        return self._client.uid, self._client.terminal, digest, language, timezone

    @staticmethod
    def _deadline_iso(due: float | None) -> str | None:
        if due is not None:
            return (dt_util.utcnow() + timedelta(seconds=due - monotonic())).isoformat()
        return None

    def reboot_status(self, serial: str) -> dict[str, object]:
        return {
            "ready_at": self._deadline_iso(self._reboot_wait_until.get(serial)),
            "reboot_in_progress": self._restart_lock.locked() or serial in self._reboot_checks,
        }

    def diagnostics_status(self, serial: str) -> dict[str, object]:
        """Expose the cooldown and pending work without polling the modem."""
        return {
            **self.reboot_status(serial),
            "ready_at": self._deadline_iso(self._diagnostics_due(serial)),
            "refresh_pending": serial in self._manual_diagnostics,
        }

    def _diagnostics_due(self, serial: str) -> float | None:
        last_read = self._last_internet_read.get(serial)
        return None if last_read is None else last_read + _MANUAL_DIAGNOSTICS_INTERVAL

    async def async_request_diagnostics(self, serial: str) -> None:
        """Queue one manual reading per modem, separate from the automatic interval."""
        if (
            self._closing
            or self._restart_lock.locked()
            or serial in self._reboot_checks
            or serial in self._manual_diagnostics
        ):
            return
        due = self._diagnostics_due(serial)
        delay = 0 if due is None else max(0, due - monotonic())

        async def refresh(_now: datetime) -> None:
            try:
                if not self._closing and self._diagnostics_due(serial) == due:
                    await self.async_refresh()
            finally:
                self._manual_diagnostics.pop(serial, None)
                if not self._closing:
                    self.async_update_listeners()

        self._manual_diagnostics[serial] = async_call_later(self.hass, delay, refresh)
        self.async_update_listeners()

    async def async_restart_device(self, serial: str) -> None:
        """Send a single command for a currently online, supported device."""
        device = self.data.get(serial)
        digest = self._entry.data.get(CONF_RESTART_DIGEST)
        if (
            not self.last_update_success
            or device is None
            or not device.online
            or device.restart_target is None
        ):
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="restart_unavailable")
        if not digest:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="restart_setup")
        if self._restart_lock.locked() or serial in self._reboot_checks:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="restart_busy")

        async with self._restart_lock:
            self.async_update_listeners()
            requested_at = dt_util.utcnow()
            result = "failed"
            self._reboot_checks.pop(serial, None)
            try:
                async with self._device_lock:
                    await async_reboot(device.restart_target, *self._device_credentials(digest))
                result = "acknowledged"
            except ActiveAppSessionError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="restart_other_app_online",
                ) from err
            except RebootUnconfirmedError as err:
                result = "unconfirmed"
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="restart_unconfirmed",
                ) from err
            except CloudError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="restart_failed",
                    translation_placeholders={"reason": str(err)},
                ) from err
            finally:
                self.restart_results[serial] = result, requested_at
                if result in {"acknowledged", "unconfirmed"}:
                    due = monotonic() + _REBOOT_CHECK_DELAY
                    self._reboot_checks[serial] = due
                    self._reboot_wait_until[serial] = due
                self._schedule_reboot_refresh()
                self.hass.loop.call_soon(self.async_update_listeners)


type TendaConfigEntry = ConfigEntry[TendaCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: TendaConfigEntry) -> bool:
    """Load cloud devices and forward them to the connectivity platform."""
    coordinator = TendaCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TendaConfigEntry) -> bool:
    """Unload cloud entities and their polling listeners."""
    return await hass.config_entries.async_unload_platforms(entry, _PLATFORMS)
