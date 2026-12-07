"""Refresh diagnostics and restart supported Tenda Cloud modems."""

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import TendaConfigEntry, TendaCoordinator
from .const import CONF_UID, DOMAIN


async def async_setup_entry(
    hass: HomeAssistant, entry: TendaConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Expose diagnostic and restart buttons for supported devices."""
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
                button(coordinator, entry.data[CONF_UID], serial)
                for serial in sorted(serials)
                for button in (TendaRestartButton, TendaDiagnosticsButton)
            )

    add_new_devices()
    entry.async_on_unload(coordinator.async_add_listener(add_new_devices))


class TendaModemButton(CoordinatorEntity[TendaCoordinator], ButtonEntity):
    """Associate a button with its modem and cloud availability."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: TendaCoordinator, uid: str, serial: str) -> None:
        super().__init__(coordinator, context=serial)
        self._serial = serial
        self._attr_unique_id = f"{uid}:{serial}:{self.translation_key}"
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
        device = self.coordinator.data.get(self._serial)
        return bool(super().available and device and device.online and device.restart_target)


class TendaRestartButton(TendaModemButton):
    """Restart one modem when the user explicitly presses the button."""

    _attr_device_class = ButtonDeviceClass.RESTART
    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "restart"

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return self.coordinator.reboot_status(self._serial)

    async def async_press(self) -> None:
        """Request a reboot through the coordinator."""
        await self.coordinator.async_restart_device(self._serial)


class TendaDiagnosticsButton(TendaModemButton):
    """Request a manual diagnostics refresh."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:refresh"
    _attr_translation_key = "refresh_diagnostics"

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return self.coordinator.diagnostics_status(self._serial)

    async def async_press(self) -> None:
        await self.coordinator.async_request_diagnostics(self._serial)
