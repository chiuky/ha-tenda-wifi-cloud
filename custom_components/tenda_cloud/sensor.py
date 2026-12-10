"""Internet diagnostics and the last reboot request for supported modems."""

from datetime import datetime
import re

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfDataRate,
    UnitOfInformation,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import TendaConfigEntry, TendaCoordinator
from .const import CONF_UID, DOMAIN
from .internet import CONNECTION_STATES, SIGNAL_STATES, SIM_STATES

_RESTART = "restart_result"
_SIGNAL = "signal_strength"
_UPTIME = "uptime"
_LAST_BOOT = "last_boot"
_LAST_DIAGNOSTICS = "last_diagnostics"
_STATISTICS_START = "statistics_start"
_ACCESS_BAND = "access_band"
_WIFI_CLIENTS = "wifi_clients"
_SIGNAL_BARS = {"no_signal": 0, "fair": 1, "good": 2, "excellent": 3}
_SENSORS = (
    SensorEntityDescription(key="sim_status", device_class=SensorDeviceClass.ENUM, options=list(SIM_STATES.values())),
    SensorEntityDescription(
        key="connection_status", device_class=SensorDeviceClass.ENUM,
        options=list(dict.fromkeys(CONNECTION_STATES.values())),
    ),
    SensorEntityDescription(key="carrier"),
    SensorEntityDescription(key="mobile_network"),
    SensorEntityDescription(key=_ACCESS_BAND),
    SensorEntityDescription(
        key="signal_quality", device_class=SensorDeviceClass.ENUM, options=list(SIGNAL_STATES.values())
    ),
    SensorEntityDescription(key=_SIGNAL),
    SensorEntityDescription(key="wan_ip"),
    SensorEntityDescription(
        key="data_used", device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.MEGABYTES,
    ),
    *(
        SensorEntityDescription(
            key=key, device_class=SensorDeviceClass.DATA_RATE,
            native_unit_of_measurement=UnitOfDataRate.BITS_PER_SECOND,
            suggested_unit_of_measurement=UnitOfDataRate.KILOBITS_PER_SECOND,
            state_class=SensorStateClass.MEASUREMENT,
        )
        for key in ("upload_speed", "download_speed")
    ),
    SensorEntityDescription(key="sim_number"),
    SensorEntityDescription(key="imei", entity_registry_enabled_default=False),
    SensorEntityDescription(key=_UPTIME, icon="mdi:timer-outline"),
    SensorEntityDescription(key=_LAST_BOOT, device_class=SensorDeviceClass.TIMESTAMP, icon="mdi:restart"),
    SensorEntityDescription(key=_LAST_DIAGNOSTICS, device_class=SensorDeviceClass.TIMESTAMP, icon="mdi:update"),
    SensorEntityDescription(
        key=_STATISTICS_START, icon="mdi:calendar-month"
    ),
    SensorEntityDescription(key=_WIFI_CLIENTS, icon="mdi:devices"),
    SensorEntityDescription(
        key=_RESTART, device_class=SensorDeviceClass.ENUM,
        options=["acknowledged", "verified", "unconfirmed", "failed"],
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: TendaConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create Internet sensors for each supported modem as it appears."""
    coordinator = entry.runtime_data
    seen: set[str] = set()

    @callback
    def add_new_devices() -> None:
        serials = {
            serial for serial, device in coordinator.data.items() if device.restart_target
        } - seen
        if serials:
            seen.update(serials)
            async_add_entities(
                TendaDiagnosticSensor(coordinator, entry.data[CONF_UID], serial, description)
                for serial in sorted(serials)
                for description in _SENSORS
            )

    add_new_devices()
    entry.async_on_unload(coordinator.async_add_listener(add_new_devices))


class TendaDiagnosticSensor(CoordinatorEntity[TendaCoordinator], SensorEntity):
    """Expose one reported modem metric or one reboot outcome."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self, coordinator: TendaCoordinator, uid: str, serial: str,
        description: SensorEntityDescription,
    ) -> None:
        super().__init__(coordinator, context=serial)
        self.entity_description = description
        self._serial = serial
        self._attr_translation_key = description.key
        self._attr_unique_id = f"{uid}:{serial}:{description.key}"
        device = coordinator.data[serial]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, serial)}, manufacturer="Tenda",
            model=device.model, name=device.name, serial_number=serial,
        )

    @property
    def available(self) -> bool:
        if self.entity_description.key == _RESTART:
            return self._serial in self.coordinator.data
        if self.entity_description.key in {_LAST_BOOT, _LAST_DIAGNOSTICS}:
            return self.native_value is not None
        return super().available and self.native_value is not None

    @property
    def _internet(self):
        device = self.coordinator.data.get(self._serial)
        return (device.internet or {}) if device else {}

    @property
    def _reported_value(self):
        return self._internet.get(self.entity_description.key)

    @property
    def _signal_bars(self) -> int | None:
        return _SIGNAL_BARS.get(self._internet.get("signal_quality"))

    @property
    def icon(self) -> str | None:
        if self.entity_description.key == _SIGNAL:
            bars = self._signal_bars
            return f"mdi:signal-cellular-{bars}" if bars else "mdi:signal-off"
        return self.entity_description.icon

    @property
    def native_value(self) -> str | int | float | datetime | None:
        key = self.entity_description.key
        if key == _RESTART:
            result = self.coordinator.restart_results.get(self._serial)
            return result[0] if result else None
        if key == _LAST_BOOT:
            return self.coordinator.last_boot.get(self._serial)
        if key == _LAST_DIAGNOSTICS:
            return self.coordinator.last_diagnostics.get(self._serial)
        if key == _STATISTICS_START:
            return self._reported_value if isinstance(self._reported_value, int) else None
        if key == _ACCESS_BAND:
            internet = self._internet
            network = str(internet.get("mobile_network", "")).split(maxsplit=1)
            if network == ["unregistered"]:
                return None
            if network and network[0] in {"2G", "3G", "4G", "5G"}:
                return network[0]
            band = internet.get(_ACCESS_BAND)
            if isinstance(band, str) and (match := re.match(r"(NR|LTE|WCDMA|UMTS|GSM)\b", band, re.I)):
                return {"NR": "5G", "LTE": "4G", "WCDMA": "3G", "UMTS": "3G", "GSM": "2G"}[match[1].upper()]
            return None
        if key == _SIGNAL:
            bars = self._signal_bars
            return f"{bars}/3" if bars is not None else None
        value = self._reported_value
        if key == _WIFI_CLIENTS and isinstance(value, tuple):
            return len(value)
        if key == _UPTIME and isinstance(value, int):
            hours, remainder = divmod(value, 3600)
            minutes, seconds = divmod(remainder, 60)
            return f"{hours} h {minutes:02d} min {seconds:02d} s"
        if key == "data_used" and isinstance(value, int):
            divisor = 1024**3 if value >= 1024**3 else 1024**2
            return round(value / divisor, 2)
        return value if isinstance(value, (str, int)) else None

    @property
    def native_unit_of_measurement(self) -> str | None:
        if self.entity_description.key == "data_used":
            value = self._reported_value
            if isinstance(value, int) and value >= 1024**3:
                return UnitOfInformation.GIGABYTES
            return UnitOfInformation.MEGABYTES
        return super().native_unit_of_measurement

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        key = self.entity_description.key
        if key == _WIFI_CLIENTS and isinstance(clients := self._reported_value, tuple):
            return {"devices": list(clients)}
        if key == _ACCESS_BAND and isinstance(band := self._reported_value, str):
            return {"raw_band": band}
        if key == "data_used" and isinstance(value := self._reported_value, int):
            return {"raw_data_used_bytes": value}
        if key == _RESTART:
            result = self.coordinator.restart_results.get(self._serial)
            if result:
                return {"requested_at": result[1].isoformat()}
        if key in {_SIGNAL, _UPTIME} and isinstance(value := self._reported_value, int):
            return {"signal_dbm" if key == _SIGNAL else "uptime_seconds": value}
        return None
