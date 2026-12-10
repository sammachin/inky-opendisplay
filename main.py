# Inky Frame (5.7" by default) as an OpenDisplay receiver.
# Copy main.py, od_protocol.py, od_ble.py, od_lan.py and od_settings.py to the board.

import asyncio
import gc
import time

import od_settings as S
from od_protocol import Device

if S.PANEL == "5.7":
    from picographics import PicoGraphics, DISPLAY_INKY_FRAME as DISPLAY  # 600x448 UC8159
elif S.PANEL == "7.3":
    from picographics import PicoGraphics, DISPLAY_INKY_FRAME_7 as DISPLAY
elif S.PANEL == "7.3-spectra":
    from picographics import PicoGraphics, DISPLAY_INKY_FRAME_SPECTRA_7 as DISPLAY
else:
    raise ValueError("od_settings.PANEL must be '5.7', '7.3' or '7.3-spectra'")

try:
    import inky_frame
    busy_led = inky_frame.led_busy
    wifi_led = inky_frame.led_wifi
except ImportError:
    busy_led = wifi_led = None


def connect_wifi():
    import network
    if not S.WIFI_SSID:
        return None
    network.hostname(S.HOSTNAME)
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    wlan.config(pm=0xA11140)  # no power saving, so TCP stays responsive
    wlan.connect(S.WIFI_SSID, S.WIFI_PASSWORD)
    for _ in range(30):
        if wlan.isconnected():
            ip = wlan.ifconfig()[0]
            print("wifi: connected,", ip)
            if wifi_led:
                wifi_led.on()
            return ip
        time.sleep(1)
    print("wifi: failed to connect")
    return None


async def main():
    # The 5.7" frame buffer (~100 KB, 3 bits per pixel) lives on the MicroPython
    # heap, so allocate it first, before WiFi and Bluetooth take their share.
    gc.collect()
    graphics = PicoGraphics(DISPLAY)
    device = Device(graphics, panel=S.PANEL, status_led=busy_led)
    tasks = []
    name = S.BLE_NAME or "OD"

    if S.ENABLE_BLE:
        from od_ble import BleServer
        mac_tail = ""
        ble = BleServer(device, "OD")  # temporary name until we know the MAC
        mac_tail = "".join("%02X" % b for b in ble.mac[-3:])
        name = ble.name = S.BLE_NAME or ("OD" + mac_tail)
        ble.ble.config(gap_name=ble.name)
        device.mac = ble.mac
        print("ble: advertising as", ble.name, ble.mac_str())
        tasks.append(asyncio.create_task(ble.run()))

    ip = connect_wifi() if S.ENABLE_LAN else None
    if ip:
        from od_lan import LanServer
        await LanServer(device, S.LAN_PORT).start()
        print("lan: listening on port", S.LAN_PORT)
        if getattr(S, "ENABLE_MDNS", True):
            import network
            from od_mdns import advertise
            if not S.ENABLE_BLE:
                # No Bluetooth address to anchor identity on; use the WiFi one.
                device.mac = network.WLAN(network.STA_IF).config("mac")
                name = S.BLE_NAME or ("OD" + "".join("%02X" % b for b in device.mac[-3:]))
            tasks.append(asyncio.create_task(advertise(name, S.HOSTNAME, ip, S.LAN_PORT, device.mac, device.msd)))

    while True:
        await asyncio.sleep(60)


asyncio.run(main())
