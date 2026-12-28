#!/usr/bin/env python3
"""Fast, retrying BlueZ D-Bus connector for jestin.bluetooth."""

import subprocess
import sys
import time
from gi.repository import Gio, GLib

BLUEZ_BUS = "org.bluez"
OM_IFACE = "org.freedesktop.DBus.ObjectManager"
PROPS_IFACE = "org.freedesktop.DBus.Properties"
ADAPTER_IFACE = "org.bluez.Adapter1"
DEVICE_IFACE = "org.bluez.Device1"

RETRYABLE_ERRORS = (
    "br-connection-page-timeout",
    "host is down",
    "inprogress",
    "already in progress",
    "resource temporarily unavailable",
    "br-connection-canceled",
    "software caused connection abort",
    "connectionattemptfailed",
)


def get_bus() -> Gio.DBusConnection:
    return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)


def get_managed_objects(bus: Gio.DBusConnection) -> dict:
    res = bus.call_sync(
        BLUEZ_BUS,
        "/",
        OM_IFACE,
        "GetManagedObjects",
        None,
        GLib.VariantType("(a{oa{sa{sv}}})"),
        Gio.DBusCallFlags.NONE,
        5000,
        None,
    )
    return res.unpack()[0]


def set_prop(bus: Gio.DBusConnection, path: str, iface: str, prop: str, val: GLib.Variant) -> None:
    bus.call_sync(
        BLUEZ_BUS,
        path,
        PROPS_IFACE,
        "Set",
        GLib.Variant("(ssv)", (iface, prop, val)),
        None,
        Gio.DBusCallFlags.NONE,
        5000,
        None,
    )


def get_prop(bus: Gio.DBusConnection, path: str, iface: str, prop: str):
    res = bus.call_sync(
        BLUEZ_BUS,
        path,
        PROPS_IFACE,
        "Get",
        GLib.Variant("(ss)", (iface, prop)),
        GLib.VariantType("(v)"),
        Gio.DBusCallFlags.NONE,
        5000,
        None,
    )
    return res.unpack()[0]


def ensure_adapters_connectable(bus: Gio.DBusConnection) -> None:
    objs = get_managed_objects(bus)
    for path, ifaces in objs.items():
        adapter = ifaces.get(ADAPTER_IFACE)
        if not adapter:
            continue
        if not adapter.get("Powered", False):
            subprocess.run(["omarchy-bluetooth-power", "on"], check=False, timeout=10)
            time.sleep(0.3)
        try:
            if not get_prop(bus, path, ADAPTER_IFACE, "Connectable"):
                set_prop(bus, path, ADAPTER_IFACE, "Connectable", GLib.Variant("b", True))
        except Exception:
            pass


def find_device(bus: Gio.DBusConnection, address: str) -> tuple[str | None, str | None, dict]:
    target = address.strip().upper().replace("-", ":")
    objs = get_managed_objects(bus)
    for path, ifaces in objs.items():
        dev = ifaces.get(DEVICE_IFACE)
        if dev and str(dev.get("Address", "")).upper() == target:
            adapter_path = str(dev.get("Adapter", "")) or None
            return path, adapter_path, dev
    return None, None, {}


def stop_discovery_and_wait(bus: Gio.DBusConnection, adapter_path: str | None) -> None:
    if not adapter_path:
        return
    try:
        if get_prop(bus, adapter_path, ADAPTER_IFACE, "Discovering"):
            bus.call_sync(
                BLUEZ_BUS,
                adapter_path,
                ADAPTER_IFACE,
                "StopDiscovery",
                None,
                None,
                Gio.DBusCallFlags.NONE,
                3000,
                None,
            )
            deadline = time.monotonic() + 1.2
            while time.monotonic() < deadline:
                if not get_prop(bus, adapter_path, ADAPTER_IFACE, "Discovering"):
                    break
                time.sleep(0.05)
    except Exception:
        pass


def main() -> int:
    if len(sys.argv) < 2:
        return 2

    if sys.argv[1] == "--ensure-connectable":
        ensure_adapters_connectable(get_bus())
        return 0

    if len(sys.argv) < 3:
        return 2

    action = sys.argv[1]
    address = sys.argv[2]
    bus = get_bus()

    ensure_adapters_connectable(bus)
    dev_path, adapter_path, dev_props = find_device(bus, address)
    if not dev_path:
        return 1

    stop_discovery_and_wait(bus, adapter_path)

    if dev_props.get("Blocked", False):
        set_prop(bus, dev_path, DEVICE_IFACE, "Blocked", GLib.Variant("b", False))

    if action == "pair" and not dev_props.get("Paired", False):
        bus.call_sync(
            BLUEZ_BUS,
            dev_path,
            DEVICE_IFACE,
            "Pair",
            None,
            None,
            Gio.DBusCallFlags.NONE,
            25000,
            None,
        )
        set_prop(bus, dev_path, DEVICE_IFACE, "Trusted", GLib.Variant("b", True))
    elif dev_props.get("Paired", False) and not dev_props.get("Trusted", False):
        set_prop(bus, dev_path, DEVICE_IFACE, "Trusted", GLib.Variant("b", True))

    for attempt in range(3):
        try:
            if get_prop(bus, dev_path, DEVICE_IFACE, "Connected"):
                return 0
        except Exception:
            pass

        stop_discovery_and_wait(bus, adapter_path)

        try:
            bus.call_sync(
                BLUEZ_BUS,
                dev_path,
                DEVICE_IFACE,
                "Connect",
                None,
                None,
                Gio.DBusCallFlags.NONE,
                30000,
                None,
            )
            return 0
        except GLib.Error as err:
            msg = err.message.lower()
            if "already connected" in msg:
                return 0
            if attempt < 2 and any(tok in msg for tok in RETRYABLE_ERRORS):
                time.sleep(0.8)
                continue
            sys.stderr.write(f"bt-connect: {err.message}\n")
            return 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
