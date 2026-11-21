"""Windows WinRT BLE HID over GATT (HOGP) peripheral server with multi-device selection."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import uuid
from typing import Callable

import winrt.windows.devices.bluetooth as bt
import winrt.windows.devices.bluetooth.genericattributeprofile as gatt
import winrt.windows.storage.streams as streams

from bt_kvm.hid_descriptor import (
    HID_REPORT_MAP,
    REPORT_ID_KEYBOARD,
    REPORT_ID_MOUSE,
    build_keyboard_report,
    build_mouse_report,
)

log = logging.getLogger(__name__)


def ble_uuid(short_id: int) -> uuid.UUID:
    """Convert a 16-bit Bluetooth SIG UUID to a full 128-bit UUID."""
    return uuid.UUID(f"0000{short_id:04x}-0000-1000-8000-00805f9b34fb")


UUID_HID_SERVICE = ble_uuid(0x1812)
UUID_BATTERY_SERVICE = ble_uuid(0x180F)

UUID_HID_INFORMATION = ble_uuid(0x2A4A)
UUID_REPORT_MAP = ble_uuid(0x2A4B)
UUID_HID_CONTROL_POINT = ble_uuid(0x2A4C)
UUID_REPORT = ble_uuid(0x2A4D)
UUID_PROTOCOL_MODE = ble_uuid(0x2A4E)
UUID_BATTERY_LEVEL = ble_uuid(0x2A19)

UUID_REPORT_REFERENCE = ble_uuid(0x2908)


def _to_ibuffer(data: bytes) -> streams.IBuffer:
    writer = streams.DataWriter()
    writer.write_bytes(data)
    return writer.detach_buffer()


def _fallback_name(device_id: str) -> str:
    if "-" in device_id:
        return f"蓝牙设备 ({device_id.rsplit('-', 1)[-1]})"
    return f"蓝牙设备 ({device_id[-12:]})"


@dataclass
class ConnectedDevice:
    device_id: str
    name: str
    kbd_client: gatt.GattSubscribedClient | None = None
    mouse_client: gatt.GattSubscribedClient | None = None


class BleHidServer:
    """Exposes a composite BLE HID Keyboard + Mouse peripheral via WinRT."""

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        on_devices_change: Callable[[list[tuple[str, str, bool]]], None] | None = None,
    ) -> None:
        self._loop = loop
        self._on_devices_change = on_devices_change

        self._hid_provider: gatt.GattServiceProvider | None = None
        self._bat_provider: gatt.GattServiceProvider | None = None

        self._kbd_input_char: gatt.GattLocalCharacteristic | None = None
        self._mouse_input_char: gatt.GattLocalCharacteristic | None = None
        self._protocol_mode = bytearray([0x01])

        self._last_kbd_report = build_keyboard_report(0, [])
        self._last_mouse_report = build_mouse_report(0, 0, 0, 0)

        self._devices: dict[str, ConnectedDevice] = {}
        self._active_device_id: str | None = None

    @property
    def has_subscribers(self) -> bool:
        return len(self._devices) > 0

    def get_devices(self) -> list[tuple[str, str, bool]]:
        """Return [(device_id, name, is_active), ...] for all subscribed devices."""
        return [
            (dev.device_id, dev.name, dev.device_id == self._active_device_id)
            for dev in self._devices.values()
        ]

    async def set_active_device(self, device_id: str) -> None:
        """Switch the active target device, releasing held inputs on the previous one."""
        if device_id not in self._devices or device_id == self._active_device_id:
            return
        await self.release_all()
        self._active_device_id = device_id
        log.info("已切换目标控制设备: %s (%s)", self._devices[device_id].name, device_id)
        self._notify_devices_change()

    async def cycle_active_device(self) -> str | None:
        """Cycle to the next connected device and return its name."""
        ids = list(self._devices.keys())
        if len(ids) <= 1:
            return self._devices[ids[0]].name if ids else None
        if self._active_device_id in ids:
            idx = (ids.index(self._active_device_id) + 1) % len(ids)
        else:
            idx = 0
        await self.set_active_device(ids[idx])
        return self._devices[ids[idx]].name

    async def start(self) -> None:
        """Initialize GATT services and start BLE advertising."""
        adapter = await bt.BluetoothAdapter.get_default_async()
        if adapter is None:
            raise RuntimeError("未检测到蓝牙适配器，请确认电脑蓝牙已开启。")
        if not adapter.is_low_energy_supported:
            raise RuntimeError("当前蓝牙适配器不支持低功耗蓝牙 (BLE)。")
        if not adapter.is_peripheral_role_supported:
            raise RuntimeError("当前蓝牙适配器不支持 BLE 外设广播角色 (Peripheral Role)。")

        result = await gatt.GattServiceProvider.create_async(UUID_HID_SERVICE)
        if result.error != bt.BluetoothError.SUCCESS:
            raise RuntimeError(f"创建 BLE HID 服务 (0x1812) 失败: {result.error}")

        self._hid_provider = result.service_provider
        service = self._hid_provider.service

        # 1. HID Information (0x2A4A)
        info_params = gatt.GattLocalCharacteristicParameters()
        info_params.characteristic_properties = gatt.GattCharacteristicProperties.READ
        info_params.read_protection_level = gatt.GattProtectionLevel.PLAIN
        info_params.static_value = _to_ibuffer(b"\x11\x01\x00\x03")
        await service.create_characteristic_async(UUID_HID_INFORMATION, info_params)

        # 2. Report Map (0x2A4B)
        map_params = gatt.GattLocalCharacteristicParameters()
        map_params.characteristic_properties = gatt.GattCharacteristicProperties.READ
        map_params.read_protection_level = gatt.GattProtectionLevel.PLAIN
        map_params.static_value = _to_ibuffer(HID_REPORT_MAP)
        await service.create_characteristic_async(UUID_REPORT_MAP, map_params)

        # 3. Protocol Mode (0x2A4E)
        proto_params = gatt.GattLocalCharacteristicParameters()
        proto_params.characteristic_properties = (
            gatt.GattCharacteristicProperties.READ
            | gatt.GattCharacteristicProperties.WRITE_WITHOUT_RESPONSE
        )
        proto_params.read_protection_level = gatt.GattProtectionLevel.PLAIN
        proto_params.write_protection_level = gatt.GattProtectionLevel.PLAIN
        proto_res = await service.create_characteristic_async(UUID_PROTOCOL_MODE, proto_params)
        proto_res.characteristic.add_read_requested(self._on_protocol_read)
        proto_res.characteristic.add_write_requested(self._on_protocol_write)

        # 4. HID Control Point (0x2A4C)
        ctrl_params = gatt.GattLocalCharacteristicParameters()
        ctrl_params.characteristic_properties = gatt.GattCharacteristicProperties.WRITE_WITHOUT_RESPONSE
        ctrl_params.write_protection_level = gatt.GattProtectionLevel.PLAIN
        ctrl_res = await service.create_characteristic_async(UUID_HID_CONTROL_POINT, ctrl_params)
        ctrl_res.characteristic.add_write_requested(self._on_control_write)

        # 5. Keyboard Input Report (Report ID 1, Input = 0x01)
        kbd_in_params = gatt.GattLocalCharacteristicParameters()
        kbd_in_params.characteristic_properties = (
            gatt.GattCharacteristicProperties.READ | gatt.GattCharacteristicProperties.NOTIFY
        )
        kbd_in_params.read_protection_level = gatt.GattProtectionLevel.ENCRYPTION_REQUIRED
        kbd_in_res = await service.create_characteristic_async(UUID_REPORT, kbd_in_params)
        self._kbd_input_char = kbd_in_res.characteristic
        await self._add_report_reference(self._kbd_input_char, REPORT_ID_KEYBOARD, 0x01)
        self._kbd_input_char.add_read_requested(self._on_kbd_read)
        self._kbd_input_char.add_subscribed_clients_changed(self._on_subscribers_changed)

        # 6. Keyboard Output Report (Report ID 1, Output = 0x02, LEDs)
        kbd_out_params = gatt.GattLocalCharacteristicParameters()
        kbd_out_params.characteristic_properties = (
            gatt.GattCharacteristicProperties.READ
            | gatt.GattCharacteristicProperties.WRITE
            | gatt.GattCharacteristicProperties.WRITE_WITHOUT_RESPONSE
        )
        kbd_out_params.read_protection_level = gatt.GattProtectionLevel.ENCRYPTION_REQUIRED
        kbd_out_params.write_protection_level = gatt.GattProtectionLevel.ENCRYPTION_REQUIRED
        kbd_out_res = await service.create_characteristic_async(UUID_REPORT, kbd_out_params)
        await self._add_report_reference(kbd_out_res.characteristic, REPORT_ID_KEYBOARD, 0x02)
        kbd_out_res.characteristic.add_write_requested(self._on_noop_write)

        # 7. Mouse Input Report (Report ID 2, Input = 0x01)
        mouse_in_params = gatt.GattLocalCharacteristicParameters()
        mouse_in_params.characteristic_properties = (
            gatt.GattCharacteristicProperties.READ | gatt.GattCharacteristicProperties.NOTIFY
        )
        mouse_in_params.read_protection_level = gatt.GattProtectionLevel.ENCRYPTION_REQUIRED
        mouse_in_res = await service.create_characteristic_async(UUID_REPORT, mouse_in_params)
        self._mouse_input_char = mouse_in_res.characteristic
        await self._add_report_reference(self._mouse_input_char, REPORT_ID_MOUSE, 0x01)
        self._mouse_input_char.add_read_requested(self._on_mouse_read)
        self._mouse_input_char.add_subscribed_clients_changed(self._on_subscribers_changed)

        await self._try_start_battery_service()

        adv_params = gatt.GattServiceProviderAdvertisingParameters()
        adv_params.is_discoverable = True
        adv_params.is_connectable = True
        self._hid_provider.add_advertisement_status_changed(self._on_adv_status_changed)
        self._hid_provider.start_advertising_with_parameters(adv_params)

    async def _try_start_battery_service(self) -> None:
        try:
            bat_res = await gatt.GattServiceProvider.create_async(UUID_BATTERY_SERVICE)
            if bat_res.error != bt.BluetoothError.SUCCESS:
                return
            self._bat_provider = bat_res.service_provider
            bat_params = gatt.GattLocalCharacteristicParameters()
            bat_params.characteristic_properties = gatt.GattCharacteristicProperties.READ
            bat_params.read_protection_level = gatt.GattProtectionLevel.PLAIN
            bat_params.static_value = _to_ibuffer(b"\x64")
            await self._bat_provider.service.create_characteristic_async(
                UUID_BATTERY_LEVEL, bat_params
            )
            adv = gatt.GattServiceProviderAdvertisingParameters()
            adv.is_discoverable = False
            adv.is_connectable = True
            self._bat_provider.start_advertising_with_parameters(adv)
        except Exception as exc:
            log.debug("Battery service skipped: %s", exc)

    async def _add_report_reference(
        self,
        characteristic: gatt.GattLocalCharacteristic,
        report_id: int,
        report_type: int,
    ) -> None:
        desc_params = gatt.GattLocalDescriptorParameters()
        desc_params.read_protection_level = gatt.GattProtectionLevel.PLAIN
        desc_params.static_value = _to_ibuffer(bytes([report_id, report_type]))
        await characteristic.create_descriptor_async(UUID_REPORT_REFERENCE, desc_params)

    def stop(self) -> None:
        """Stop advertising BLE services."""
        for provider in (self._hid_provider, self._bat_provider):
            if provider is not None:
                try:
                    provider.stop_advertising()
                except Exception:
                    pass
        self._hid_provider = None
        self._bat_provider = None

    def restart_advertising(self) -> None:
        """Restart BLE HID advertising to help nearby phones re-discover 0x1812."""
        if self._hid_provider is None:
            return
        try:
            self._hid_provider.stop_advertising()
        except Exception:
            pass
        adv_params = gatt.GattServiceProviderAdvertisingParameters()
        adv_params.is_discoverable = True
        adv_params.is_connectable = True
        self._hid_provider.start_advertising_with_parameters(adv_params)
        log.info("已重新发起 BLE HID 广播 (0x1812)")

    async def send_keyboard_report(self, report: bytes) -> None:
        self._last_kbd_report = report
        if self._kbd_input_char is None or not self._active_device_id:
            return
        dev = self._devices.get(self._active_device_id)
        if dev is None or dev.kbd_client is None:
            return
        await self._kbd_input_char.notify_value_for_subscribed_client_async(
            _to_ibuffer(report), dev.kbd_client
        )

    async def send_mouse_report(self, report: bytes) -> None:
        self._last_mouse_report = report
        if self._mouse_input_char is None or not self._active_device_id:
            return
        dev = self._devices.get(self._active_device_id)
        if dev is None or dev.mouse_client is None:
            return
        await self._mouse_input_char.notify_value_for_subscribed_client_async(
            _to_ibuffer(report), dev.mouse_client
        )

    async def release_all(self) -> None:
        """Send all-zero keyboard and mouse reports to the active device."""
        await self.send_keyboard_report(build_keyboard_report(0, []))
        await self.send_mouse_report(build_mouse_report(0, 0, 0, 0))

    # ---------------- Device Tracking & WinRT Callbacks ----------------

    def _notify_devices_change(self) -> None:
        if self._on_devices_change is not None:
            self._on_devices_change(self.get_devices())

    async def _sync_subscribed_devices(self) -> None:
        kbd_clients: dict[str, gatt.GattSubscribedClient] = {}
        mouse_clients: dict[str, gatt.GattSubscribedClient] = {}

        if self._kbd_input_char is not None:
            for c in self._kbd_input_char.subscribed_clients:
                kbd_clients[c.session.device_id.id] = c
        if self._mouse_input_char is not None:
            for c in self._mouse_input_char.subscribed_clients:
                mouse_clients[c.session.device_id.id] = c

        all_ids = set(kbd_clients.keys()) | set(mouse_clients.keys())
        new_devices: dict[str, ConnectedDevice] = {}

        for dev_id in sorted(all_ids):
            existing = self._devices.get(dev_id)
            if existing is not None:
                name = existing.name
            else:
                name = await self._resolve_device_name(dev_id)
            new_devices[dev_id] = ConnectedDevice(
                device_id=dev_id,
                name=name,
                kbd_client=kbd_clients.get(dev_id),
                mouse_client=mouse_clients.get(dev_id),
            )

        self._devices = new_devices
        if self._active_device_id not in self._devices:
            self._active_device_id = next(iter(self._devices), None)
            if self._active_device_id:
                log.info(
                    "自动选定控制设备: %s (%s)",
                    self._devices[self._active_device_id].name,
                    self._active_device_id,
                )

        self._notify_devices_change()

    async def _resolve_device_name(self, device_id: str) -> str:
        try:
            le_dev = await bt.BluetoothLEDevice.from_id_async(device_id)
            if le_dev is not None and le_dev.name:
                return le_dev.name
        except Exception as exc:
            log.debug("解析设备名称失败 (%s): %s", device_id, exc)
        return _fallback_name(device_id)

    def _on_adv_status_changed(
        self,
        sender: gatt.GattServiceProvider,
        args: gatt.GattServiceProviderAdvertisementStatusChangedEventArgs,
    ) -> None:
        log.info("BLE 广播状态变更: %s (error=%s)", args.status, args.error)

    def _on_subscribers_changed(
        self,
        sender: gatt.GattLocalCharacteristic,
        args: object,
    ) -> None:
        asyncio.run_coroutine_threadsafe(self._sync_subscribed_devices(), self._loop)

    def _on_kbd_read(
        self,
        sender: gatt.GattLocalCharacteristic,
        args: gatt.GattReadRequestedEventArgs,
    ) -> None:
        self._respond_read(args, self._last_kbd_report)

    def _on_mouse_read(
        self,
        sender: gatt.GattLocalCharacteristic,
        args: gatt.GattReadRequestedEventArgs,
    ) -> None:
        self._respond_read(args, self._last_mouse_report)

    def _on_protocol_read(
        self,
        sender: gatt.GattLocalCharacteristic,
        args: gatt.GattReadRequestedEventArgs,
    ) -> None:
        self._respond_read(args, bytes(self._protocol_mode))

    def _respond_read(self, args: gatt.GattReadRequestedEventArgs, data: bytes) -> None:
        async def _handle() -> None:
            deferral = args.get_deferral()
            try:
                req = await args.get_request_async()
                if req is not None:
                    req.respond_with_value(_to_ibuffer(data))
            finally:
                deferral.complete()

        asyncio.run_coroutine_threadsafe(_handle(), self._loop)

    def _on_protocol_write(
        self,
        sender: gatt.GattLocalCharacteristic,
        args: gatt.GattWriteRequestedEventArgs,
    ) -> None:
        async def _handle() -> None:
            deferral = args.get_deferral()
            try:
                req = await args.get_request_async()
                if req is not None:
                    reader = streams.DataReader.from_buffer(req.value)
                    if reader.unconsumed_buffer_length > 0:
                        self._protocol_mode[0] = reader.read_byte()
                        log.info("对端设备设置 Protocol Mode = %d", self._protocol_mode[0])
                    if req.option == gatt.GattWriteOption.WRITE_WITH_RESPONSE:
                        req.respond()
            finally:
                deferral.complete()

        asyncio.run_coroutine_threadsafe(_handle(), self._loop)

    def _on_control_write(
        self,
        sender: gatt.GattLocalCharacteristic,
        args: gatt.GattWriteRequestedEventArgs,
    ) -> None:
        self._on_noop_write(sender, args)

    def _on_noop_write(
        self,
        sender: gatt.GattLocalCharacteristic,
        args: gatt.GattWriteRequestedEventArgs,
    ) -> None:
        async def _handle() -> None:
            deferral = args.get_deferral()
            try:
                req = await args.get_request_async()
                if req is not None and req.option == gatt.GattWriteOption.WRITE_WITH_RESPONSE:
                    req.respond()
            finally:
                deferral.complete()

        asyncio.run_coroutine_threadsafe(_handle(), self._loop)
