# xbox-bt-keepalive

Yes this is a Claude fix. It works for me so hopefully it can work for someone else - Anhaga3D

A small user service that stops **Xbox Wireless Controllers disconnecting over Bluetooth on Linux** when they're used with some Bluetooth adapters, notably **Realtek RTL8761BU** USB dongles such as the TP-Link UB500.

It's a workaround, not a fix: it doesn't touch drivers or firmware and needs no root.

## The problem

- The controller connects fine, but **disconnects about 30–40 seconds after you pick it up again** following a few minutes of not touching it.
- It reconnects within about 3 seconds, so in a game you get a short dropout and "controller disconnected" messages.
- It happens over and over, often every few minutes during normal play with pauses.

### Are you affected?

You're probably hitting this exact bug if all of these apply:

1. Your controller connects over **Bluetooth LE**. `bluetoothctl info <controller-address>` shows `LE.Connected: yes`. Series X|S controllers, and older ones updated to the 5.x firmware, use LE.
2. Your adapter uses a **Realtek** chip. `journalctl -k | grep RTL` shows lines such as `RTL: loading rtl_bt/rtl8761bu_fw.bin`.
3. The disconnect reason is **0x22 (LL Response Timeout)**. To check, run this while playing until the controller drops:

   ```
   sudo btmon | grep -A3 "Disconnect Complete"
   ```

   You should see `Reason: LMP Response Timeout / LL Response Timeout (0x22)`. Without root, `gdbus monitor --system --dest org.bluez` shows the same drop as `org.bluez.Reason.Unknown`.

If the reason is `0x08` (connection timeout) instead, that's a range or interference problem, and this tool won't help.

## What causes it

Captures with `btmon` showed that:

- The PC sends **nothing** to the controller before the drop. No rumble, no ping, no settings change.
- The drop starts while the controller is **idle**. When nothing has gone over the link for a while, a low-level link-layer exchange between the Realtek chip and the controller starts and never completes. The Bluetooth spec allows 40 seconds for a reply, then the link is torn down with reason 0x22.
- If you start playing during that 40-second window, the drop lands mid-game. That's why it seems to happen "about 30 seconds after I pick it up".

These exchanges happen inside the adapter firmware and Linux can't see or change them, so there's no setting to fix this directly. The newest packaged Realtek firmware (`linux-firmware` 20261019) still has the problem.

### Ruled out

These were tested and **did not** help:

| Tried | Result |
|---|---|
| Turning off USB autosuspend (`btusb enable_autosuspend=0`) | Still drops |
| Raising the LE authenticated payload timeout to the maximum (stops LE Ping) | Still drops with 0x22 |
| Updating the Realtek firmware | Already the newest packaged version |

## The workaround

`xbox-bt-keepalive.py` reads the controller's **Battery Level** over Bluetooth every 2 seconds, so the link is never idle long enough for the faulty exchange to start.

- **Auto-detects** any connected Xbox controller (by name, or Microsoft vendor ID plus gamepad type) and handles several at once.
- **Read-only.** It only reads the standard battery value, and sends nothing to the controller that changes its settings or behaviour.
- **No root.** It uses BlueZ over D-Bus (`busctl`) and only needs Python 3's standard library.
- Logs connects and disconnects so you can see whether it's working.

### Tested on

- CachyOS (Arch-based), kernel 7.3, BlueZ 5.88
- TP-Link UB500 (Realtek RTL8761BU)
- Xbox Wireless Controller (Series X|S), firmware 5.23

Before the keep-alive, the controller dropped every few minutes. With it running, it stayed connected through about 30 minutes of idle with no drops, and through several days of normal play.

Reports from other distros, adapters and controller firmware are welcome. Please open an issue.

## Install

Requirements: Linux with systemd, BlueZ, Python 3, and the controller already paired.

```
git clone https://github.com/anhaga3d/xbox-bt-keepalive.git
cd xbox-bt-keepalive
./install.sh
```

This installs the script to `~/.local/bin/` and a **systemd user service**, which then starts at every login.

Check it's working:

```
journalctl --user -u xbox-bt-keepalive -f
```

You should see `controller connected: Xbox Wireless Controller (...)` when the controller is on. A `controller DISCONNECTED` line right after you play shouldn't appear any more, apart from when you turn the controller off.

To uninstall:

```
./uninstall.sh
```

## Battery life and auto power-off

**Extra battery use is negligible.** The controller already keeps the radio link running about 133 times a second, at a 7.5 ms connection interval. One small read every 2 seconds adds well under 1% to that.

**Auto power-off still works, but later.** With the keep-alive running, the controller still turns itself off when left alone. In testing that took **about 25–30 minutes after the last button press**, instead of the usual 15 minutes or so.

### Making the controller turn off sooner

To get closer to the normal power-off time, give the service a second argument: the number of minutes without button or stick input after which the keep-alive pauses. For example, pause after 10 minutes:

```
systemctl --user edit --full xbox-bt-keepalive
```

Change the `ExecStart` line to end in `xbox-bt-keepalive.py 2 10`, save, then:

```
systemctl --user restart xbox-bt-keepalive
```

Any button press or stick movement resumes it straight away.

**Trade-off:** while paused, the link goes idle again, so the original bug can come back. If you pick the controller up after the pause but before it has powered off, you may get **one** drop in the first minute. After that the keep-alive is running again. The default (`0`, never pause) avoids this completely.

> The pause option has had less testing than the default. Pausing and logging work, but how soon the controller powers off once paused hasn't been measured. If you try it, please report what you see.

To detect input, the script reads the controller's `/dev/input/event*` device. Desktop sessions normally give the logged-in user access to game controllers. The script doesn't grab the device, so games and Steam see input as normal. If it can't read the device, it logs a message and the pause option doesn't work. The keep-alive itself still does.

## Configuration

```
xbox-bt-keepalive.py [INTERVAL_SECONDS] [IDLE_MINUTES]
```

| Argument | Default | Meaning |
|---|---|---|
| `INTERVAL_SECONDS` | `2` | How often to read the battery level. |
| `IDLE_MINUTES` | `0` | Pause the keep-alive after this many minutes without input. `0` = never pause. |

You can also run it by hand in a terminal without installing anything:

```
python3 xbox-bt-keepalive.py
```

## Permanent fixes

If you'd rather replace the adapter than run a workaround:

- **Xbox Wireless Adapter** with the [`xone`](https://github.com/dlundqvist/xone) driver. It skips Bluetooth entirely and is the most reliable option on Linux.
- A Bluetooth adapter with an **Intel** chip. Intel doesn't make standalone USB dongles, so the usual route is a PCIe Wi-Fi card with an **Intel AX210 or AX200** chip. Its Bluetooth half needs connecting to an internal **USB 2.0 header**. Avoid the BE200 on AMD systems, and listings that don't name the chip.
- A **USB-C cable**. Wired works with the built-in `xpad` driver and has no drops.

## License

MIT. See [LICENSE](LICENSE).
