# OpenDisplay BLE transport for the Pico W / Pico 2 W (MicroPython `bluetooth`).
#
# One GATT service 0x2446 with one characteristic 0x2446: the host writes
# command frames, the device answers with notifications. Advertises the
# OpenDisplay manufacturer id 0x2446 (9286), which is what Home Assistant's
# OpenDisplay integration matches on.

import bluetooth
from micropython import const

try:
    import asyncio
except ImportError:
    import uasyncio as asyncio

_IRQ_CENTRAL_CONNECT = const(1)
_IRQ_CENTRAL_DISCONNECT = const(2)
_IRQ_GATTS_WRITE = const(3)
_IRQ_MTU_EXCHANGED = const(21)

_FLAG_READ = const(0x0002)
_FLAG_WRITE_NO_RESPONSE = const(0x0004)
_FLAG_WRITE = const(0x0008)
_FLAG_NOTIFY = const(0x0010)

_UUID = bluetooth.UUID(0x2446)
_CHAR = (_UUID, _FLAG_READ | _FLAG_WRITE | _FLAG_WRITE_NO_RESPONSE | _FLAG_NOTIFY)
_SERVICE = (_UUID, (_CHAR,))

_MTU = const(256)  # OD_BLE_MAX_FRAME: 230-byte data chunks + opcode fit with room to spare


def _adv_field(kind, data):
    return bytes((len(data) + 1, kind)) + data


class BleServer:
    def __init__(self, device, name):
        self.device = device
        self.name = name
        self.ble = bluetooth.BLE()
        self.ble.active(True)
        self.ble.config(gap_name=name, mtu=_MTU)
        ((self.handle,),) = self.ble.gatts_register_services((_SERVICE,))
        self.ble.gatts_set_buffer(self.handle, _MTU)
        self.ble.irq(self._irq)
        self.conn = None
        self.mtu = 23
        self._queue = []
        self._flag = asyncio.ThreadSafeFlag()
        self.mac = bytes(self.ble.config("mac")[1])

    def mac_str(self):
        return ":".join("%02x" % b for b in self.mac)

    def advertise(self):
        flags = _adv_field(0x01, b"\x06")
        # Manufacturer data: company id 0x2446 + v1 payload (dynamic[11], temp, battery, status)
        msd = _adv_field(0xFF, self.device.msd())
        resp = _adv_field(0x09, self.name.encode()) + _adv_field(0x03, b"\x46\x24")
        self.ble.gap_advertise(200_000, adv_data=flags + msd, resp_data=resp, connectable=True)

    def _irq(self, event, data):
        # Runs in scheduler context: keep it short and hand frames to run().
        if event == _IRQ_CENTRAL_CONNECT:
            self.conn = data[0]
            self.mtu = 23
            print("ble: connected")
        elif event == _IRQ_CENTRAL_DISCONNECT:
            self.conn = None
            self._queue = []
            print("ble: disconnected")
            self.advertise()
        elif event == _IRQ_GATTS_WRITE:
            conn, handle = data[0], data[1]
            if handle == self.handle:
                self._queue.append((conn, bytes(self.ble.gatts_read(handle))))
                self._flag.set()
        elif event == _IRQ_MTU_EXCHANGED:
            self.mtu = data[1]
            print("ble: mtu", self.mtu)

    async def run(self):
        self.advertise()
        while True:
            await self._flag.wait()
            while self._queue:
                conn, frame = self._queue.pop(0)

                async def send(resp, conn=conn):
                    if self.conn == conn:
                        self.ble.gatts_notify(conn, self.handle, resp)

                try:
                    await self.device.handle(frame, send)
                except Exception as e:
                    print("ble: error handling frame:", repr(e))
