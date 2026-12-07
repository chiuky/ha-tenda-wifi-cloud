"""Internet diagnostics and the last reboot request for supported modems."""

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
_SIGNAL_THRESHOLDS_DBM = (-100, -85, -70)
_SENSORS = (
    SensorEntityDescription(key="sim_status", device_class=SensorDeviceClass.ENUM, options=list(SIM_STATES.values())),
    SensorEntityDescription(
        key="connection_status", device_class=SensorDeviceClass.ENUM,
        options=list(dict.fromkeys(CONNECTION_STATES.values())),
    ),
    SensorEntityDescription(key="carrier"),
    SensorEntityDescription(key="mobile_network"),
    SensorEntityDescription(key="access_band"),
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
    SensorEntityDescription(key="sim_number", entity_registry_enabled_default=False),
    SensorEntityDescription(key="imei", entity_registry_enabled_default=False),
    SensorEntityDescription(key=_UPTIME, icon="mdi:timer-outline"),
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
        return super().available and self.native_value is not None

    @property
    def _reported_value(self) -> str | int | None:
        device = self.coordinator.data.get(self._serial)
        return device.internet.get(self.entity_description.key) if device and device.internet else None

    @property
    def _signal_bars(self) -> int | None:
        dbm = self._reported_value
        if isinstance(dbm, int):
            return 1 + sum(dbm >= threshold for threshold in _SIGNAL_THRESHOLDS_DBM)
        return None

    @property
    def icon(self) -> str | None:
        if self.entity_description.key == _SIGNAL:
            bars = self._signal_bars
            return f"mdi:signal-strength-{bars}" if bars is not None else "mdi:signal-off"
        return self.entity_description.icon

    @property
    def native_value(self) -> str | int | None:
        key = self.entity_description.key
        if key == _RESTART:
            result = self.coordinator.restart_results.get(self._serial)
            return result[0] if result else None
        if key == _SIGNAL:
            bars = self._signal_bars
            return f"{bars}/4" if bars is not None else None
        value = self._reported_value
        if key == _UPTIME and isinstance(value, int):
            hours, remainder = divmod(value, 3600)
            minutes, seconds = divmod(remainder, 60)
            return f"{hours} h {minutes:02d} min {seconds:02d} s"
        return value

    @property
    def extra_state_attributes(self) -> dict[str, str | int] | None:
        key = self.entity_description.key
        if key == _RESTART:
            result = self.coordinator.restart_results.get(self._serial)
            if result:
                return {"requested_at": result[1].isoformat()}
        if key in {_SIGNAL, _UPTIME} and isinstance(value := self._reported_value, int):
            return {"signal_dbm" if key == _SIGNAL else "uptime_seconds": value}
        return None
