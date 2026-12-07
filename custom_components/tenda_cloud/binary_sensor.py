"""Connectivity as reported by Tenda Cloud for devices bound to the account."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import TendaConfigEntry, TendaCoordinator
from .const import CONF_UID, DOMAIN


async def async_setup_entry(
    hass: HomeAssistant, entry: TendaConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add a connectivity sensor for each current or newly bound device."""
    coordinator = entry.runtime_data
    seen: set[str] = set()

    @callback
    def add_new_devices() -> None:
        new_serials = coordinator.data.keys() - seen
        seen.update(new_serials)
        if new_serials:
            async_add_entities(
                TendaConnectivitySensor(coordinator, entry.data[CONF_UID], serial)
                for serial in sorted(new_serials)
            )

    add_new_devices()
    entry.async_on_unload(coordinator.async_add_listener(add_new_devices))


class TendaConnectivitySensor(CoordinatorEntity[TendaCoordinator], BinarySensorEntity):
    """Represent the cloud-reported online state of one device."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_has_entity_name = True
    _attr_translation_key = "online"

    def __init__(self, coordinator: TendaCoordinator, uid: str, serial: str) -> None:
        super().__init__(coordinator, context=serial)
        self._serial = serial
        self._attr_unique_id = f"{uid}:{serial}:online"
        device = coordinator.data[serial]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, serial)},
            manufacturer="Tenda",
            model=device.model,
            name=device.name,
            serial_number=serial,
        )

    @property
    def available(self) -> bool:
        return super().available and self._serial in self.coordinator.data

    @property
    def is_on(self) -> bool | None:
        device = self.coordinator.data.get(self._serial)
        return device.online if device is not None else None
