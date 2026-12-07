#!/usr/bin/env python3
"""Keep-alive for Xbox controllers on flaky Bluetooth LE adapters.

Some adapters (e.g. Realtek RTL8761BU) drop the controller's LE link with
reason 0x22 (LL Response Timeout) after the link has been idle. Reading the
controller's Battery Level every few seconds keeps the link busy and stops
the drops.

The controller's own auto power-off (~25-30 min without input) still works
with the keep-alive running. Optionally, IDLE_MINUTES pauses the keep-alive
after that long without button/stick input (0 = never pause, the default).

Read-only, no root needed (reads /dev/input via the logged-in user's ACL).
Controllers are auto-detected (Microsoft vendor 045E gamepad, or "Xbox" in
the name).

Usage: xbox-bt-keepalive.py [INTERVAL_SECONDS] [IDLE_MINUTES]   (default 2 0)
"""

import glob
import os
import re
import select
import subprocess
import sys
import time

INTERVAL = float(sys.argv[1]) if len(sys.argv) > 1 else 2.0
IDLE_LIMIT = float(sys.argv[2]) * 60 if len(sys.argv) > 2 else 0.0
if IDLE_LIMIT <= 0:
    IDLE_LIMIT = float("inf")  # never pause
BATTERY_UUID = "00002a19-0000-1000-8000-00805f9b34fb"
SETTLE = 5.0           # ignore input events this long after (re)connect
SHORT_DROP = 60.0      # a reconnect within this long is the adapter bug, not a power cycle

DEV_RE = re.compile(r"^/org/bluez/hci\d+/dev_[0-9A-F_]+$")


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def busctl(*args):
    try:
        return subprocess.run(["busctl", *args], capture_output=True, text=True, timeout=5).stdout
    except (subprocess.SubprocessError, OSError):
        return ""


def prop(path, iface, name):
    out = busctl("get-property", "org.bluez", path, iface, name).strip()
    if " " not in out:
        return ""
    return out.split(" ", 1)[1].strip('"')


def is_xbox(dev):
    name = prop(dev, "org.bluez.Device1", "Name")
    if "Xbox" in name:
        return True
    modalias = prop(dev, "org.bluez.Device1", "Modalias").lower()
    return modalias.startswith("usb:v045e") and prop(dev, "org.bluez.Device1", "Appearance") == "964"


def find_battery_char(dev, tree):
    char_re = re.compile("^" + re.escape(dev) + r"/service[0-9a-f]+/char[0-9a-f]+$")
    for path in tree:
        if char_re.match(path) and prop(path, "org.bluez.GattCharacteristic1", "UUID") == BATTERY_UUID:
            return path
    return None


def find_evdev(mac):
    for sysdir in glob.glob("/sys/class/input/event*"):
        try:
            with open(os.path.join(sysdir, "device/uniq")) as f:
                if f.read().strip().lower() == mac.lower():
                    return "/dev/input/" + os.path.basename(sysdir)
        except OSError:
            pass
    return None


class Controller:
    def __init__(self, mac):
        self.mac = mac
        self.name = ""
        self.connected = False
        self.connected_at = 0.0
        self.disconnected_at = 0.0
        self.last_input = time.monotonic()
        self.paused = False
        self.battery = None
        self.fd = None

    def close_evdev(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None


controllers = {}  # mac -> Controller


def refresh(now):
    tree = busctl("tree", "org.bluez", "--list").split()
    present = set()
    for dev in tree:
        if not DEV_RE.match(dev) or prop(dev, "org.bluez.Device1", "Connected") != "true" or not is_xbox(dev):
            continue
        mac = dev.rsplit("dev_", 1)[1].replace("_", ":")
        present.add(mac)
        c = controllers.setdefault(mac, Controller(mac))
        if not c.connected:
            c.connected = True
            c.connected_at = now
            c.name = prop(dev, "org.bluez.Device1", "Name")
            if now - c.disconnected_at > SHORT_DROP:
                # Freshly powered on: count that as activity.
                c.last_input = now
                c.paused = False
            log(f"controller connected: {c.name} ({mac})")
        if c.battery is None:
            c.battery = find_battery_char(dev, tree)
        if c.fd is None:
            path = find_evdev(mac)
            if path:
                try:
                    c.fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                except OSError as e:
                    log(f"cannot read {path} ({e}); idle detection disabled for {mac}")
    for mac, c in controllers.items():
        if c.connected and mac not in present:
            c.connected = False
            c.disconnected_at = now
            c.battery = None
            c.close_evdev()
            log(f"controller DISCONNECTED: {mac}")


def keepalive(now):
    for c in controllers.values():
        if not c.connected:
            continue
        idle = now - c.last_input
        if idle >= IDLE_LIMIT:
            if not c.paused:
                c.paused = True
                log(f"{c.mac} idle for {idle / 60:.0f} min, pausing keep-alive so it can power off")
            continue
        if c.paused:
            c.paused = False
            log(f"{c.mac} input detected, resuming keep-alive")
        if c.battery:
            out = busctl("call", "org.bluez", c.battery, "org.bluez.GattCharacteristic1",
                         "ReadValue", "a{sv}", "0")
            if not out:
                c.battery = None  # path may have changed; rediscover next tick


def drain_input(timeout):
    fds = {c.fd: c for c in controllers.values() if c.fd is not None}
    if not fds:
        time.sleep(max(0.0, timeout))
        return
    try:
        ready, _, _ = select.select(list(fds), [], [], max(0.0, timeout))
    except (OSError, ValueError):
        return
    now = time.monotonic()
    for fd in ready:
        c = fds[fd]
        try:
            data = os.read(fd, 4096)
        except BlockingIOError:
            continue
        except OSError:
            c.close_evdev()  # device went away
            continue
        if data and now - c.connected_at > SETTLE:
            c.last_input = now


def main():
    pause = "never pauses" if IDLE_LIMIT == float("inf") else f"pauses after {IDLE_LIMIT / 60:g} min without input"
    log(f"keep-alive started (every {INTERVAL:g}s, {pause})")
    next_tick = time.monotonic()
    while True:
        now = time.monotonic()
        if now >= next_tick:
            refresh(now)
            keepalive(now)
            next_tick = now + INTERVAL
        drain_input(next_tick - time.monotonic())


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
