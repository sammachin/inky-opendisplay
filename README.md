# Inky Frame OpenDisplay receiver

A MicroPython app that makes a Pimoroni Inky Frame 5.7" (the default) or 7.3" behave as an
[OpenDisplay](https://opendisplay.org) display. It runs on Pimoroni's stock Inky Frame
MicroPython firmware. You don't need to build any firmware.

## Status

**Verified on hardware: Inky Frame 5.7" (December 2026),** with Bluetooth and WiFi
both enabled:

- **Bluetooth:** discovery and image uploads work, with an MTU of 256.
- **WiFi:** image uploads work, and the frame reports "refresh complete" (0x73) when the
  panel finishes redrawing.
- **mDNS:** Home Assistant's OpenDisplay integration finds the frame and sends to it over WiFi.

The two 7.3" panel options are untested on hardware. They have only run against the
simulators described under "Testing".

## Features

- **Bluetooth (BLE)**: GATT service and characteristic `0x2446`, advertising with
  manufacturer id `0x2446` (9286). That id is what Home Assistant's OpenDisplay
  integration and the opendisplay.org web tools look for.
- **WiFi/LAN**: framed TCP on port 2446. Use it with the `opendisplay` CLI and `--host <ip>`.
  Idle connections close after 30 s, but not while the panel is refreshing.
  A sender waits silently for "refresh complete", and the 5.7" takes about 32 s to redraw.
- **mDNS** (`od_mdns.py`): announces `OD……._opendisplay._tcp.local` with the port and a
  `mac` TXT record, so Home Assistant and `opendisplay scan --lan` find the frame over WiFi.
  An `msd` TXT record changes with every announcement, as on the reference firmware. Home
  Assistant only uses WiFi for a display it has seen on mDNS within the last 10 minutes,
  and only an added or changed record counts as seen.
  The Pico's firmware already runs its own mDNS responder on UDP 5353, so the app can't
  answer queries. Instead it sends announcements, a few at start-up and then one every
  60 s, with records that last 120 s. python-zeroconf (used by Home Assistant and
  py-opendisplay) accepts these. Strict clients that ignore answers not sent from port
  5353 may not see them, possibly including macOS `dns-sd`. Turn it off with `ENABLE_MDNS`.
- **Commands**: firmware version (0x43), config read (0x40), MSD (0x44), and full-frame
  direct write (0x70 / 0x71 / 0x72 → 0x73 refresh done). Everything else gets a NACK:
  config write, encryption, partial, pipe/compressed uploads, LEDs and sleep.
- **Panels** (`PANEL` in `od_settings.py`):
  - `5.7` (default): Inky Frame 5.7", 600x448, 7-colour ACeP (UC8159), using Pimoroni's
    `DISPLAY_INKY_FRAME`. It advertises OpenDisplay's 7-colour scheme, and the app
    remaps the colours to Pimoroni's ACeP pen order.
  - `7.3`: Inky Frame 7.3" with the 7-colour ACeP panel (`DISPLAY_INKY_FRAME_7`), same remap.
  - `7.3-spectra`: Inky Frame 7.3" Spectra 6 (`DISPLAY_INKY_FRAME_SPECTRA_7`). Its pixel
    codes match Pimoroni's pens, so no remap is needed.

## Install

1. Flash Pimoroni's latest Inky Frame MicroPython build (github.com/pimoroni/inky-frame
   releases): `pico2_w_inky` for a Pico 2 W, `pico_w_inky` for a Pico W.
2. Edit `od_settings.py`: check `PANEL` (default `5.7`), and add your WiFi details if you want LAN.
3. Copy `main.py`, `od_protocol.py`, `od_ble.py`, `od_lan.py`, `od_mdns.py` and `od_settings.py` to
   the board, for example with Thonny or `mpremote cp *.py :`.
4. Reset the board. The REPL prints the BLE name (`OD` + 6 hex digits) and the IP address.

Try it:

```
pip install "py-opendisplay[wifi]" rich
opendisplay info   --host <ip>
opendisplay upload --host <ip> photo.jpg
opendisplay scan                         # BLE
opendisplay upload --device OD123ABC photo.jpg
```

## Design notes

- **Reported firmware version 2.0.0.** This keeps hosts on the legacy 2.x flow, so they skip
  the READ_IDENT and SEC2 handshakes that come with 3.x firmware.
- **Panel ids.** OpenDisplay has no id for the 5.7" (600x448) panel, so it reports 0
  ("undefined"), and hosts dither to their ideal 7-colour palette. The 7.3" panels report
  35 (Spectra 6) and 34 (7-colour). Hosts use the id only to choose a dithering palette.
- **5.7" memory.** Pimoroni's driver keeps the 5.7" frame buffer (about 100 KB) on the
  MicroPython heap, so the app allocates the display before starting WiFi and Bluetooth.
- **5.7" refresh timing.** The 5.7" has no busy line the driver reads, so "refresh done" is
  reported after Pimoroni's fixed 32-second estimate.
- **Non-blocking refresh.** `set_blocking(False)` with `is_busy()` polling keeps Bluetooth and
  WiFi responsive during the refresh. With this mode the driver skips its power-off
  command after the refresh.
- **Upload speed.** Uploads are uncompressed: 134,400 bytes on the 5.7" and 192,000 on
  the 7.3". Over Bluetooth that is roughly 585 or 835 acknowledged chunks, so it takes
  tens of seconds. WiFi is much faster.

## Testing

- `tools/mp_sim.py` runs the protocol core and WiFi server under MicroPython's desktop
  build, with a fake display. For example, `micropython tools/mp_sim.py . 5.7 out.raw 33`
  simulates a 33-second refresh. The official `opendisplay` CLI (py-opendisplay 8.10.2)
  can then run `info` and `upload` against it with `--host 127.0.0.1 --port 24460`.
- `tools/sim.py` is the same idea on desktop CPython, and it writes the received frame to a PNG.
- `tools/gen_config.py` rebuilds the stored-config blobs in `od_protocol.py` with py-opendisplay.

## Possible next steps

- zlib uploads (`deflate.DeflateIO`), to make Bluetooth uploads much faster.
- Battery voltage in the advertisement, buttons, and deep sleep between updates.
