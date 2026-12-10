# OpenDisplay protocol core for the Pimoroni Inky Frame 7.3".
#
# Transport-agnostic: od_ble.py and od_lan.py hand complete request frames to
# Device.handle(), which answers through the async send() they pass in.
# Wire reference: OpenDisplay Firmware include/opendisplay_protocol.h (2.2).
#
# Runs on MicroPython (Pimoroni Inky Frame build) and, for testing, on CPython
# with a stand-in graphics object.

try:
    import asyncio
except ImportError:  # very old MicroPython
    import uasyncio as asyncio

from binascii import unhexlify

try:
    from micropython import const
except ImportError:  # CPython test harness
    def const(x):
        return x


# Opcodes (2 bytes, big-endian on the wire)
CMD_REBOOT = const(0x000F)
CMD_CONFIG_READ = const(0x0040)
CMD_CONFIG_WRITE = const(0x0041)
CMD_CONFIG_CHUNK = const(0x0042)
CMD_FIRMWARE_VERSION = const(0x0043)
CMD_READ_MSD = const(0x0044)
CMD_DEEP_SLEEP = const(0x0053)
CMD_DIRECT_WRITE_START = const(0x0070)
CMD_DIRECT_WRITE_DATA = const(0x0071)
CMD_DIRECT_WRITE_END = const(0x0072)

ACK = const(0x00)
NACK = const(0xFF)
RESP_REFRESH_OK = const(0x73)
RESP_REFRESH_TIMEOUT = const(0x74)

MANUFACTURER_ID = const(0x2446)
MAX_RESPONSE = const(100)  # MAX_RESPONSE_DATA_SIZE: biggest notification we send

# Reported firmware version. GUESS: we claim the 2.x line so hosts use the
# legacy flow (no READ_IDENT / SEC2 handshake, which arrive with 3.0).
FW_MAJOR = const(2)
FW_MINOR = const(0)
FW_PATCH = const(0)
FW_SHA = b"inkyfrm"

# Stored-config blobs, built and round-tripped with py-opendisplay 8.10.2
# (tools/gen_config.py): panel -> (width, height, config hex). One display
# packet each: e-paper, direct write only (transmission_modes 0x08, so hosts
# send uncompressed 4 bpp data), BLE + WiFi.
#   "5.7"         Inky Frame 5.7" (UC8159 ACeP, 600x448, 7 colours). OpenDisplay
#                 has no panel id for it, so panel_ic is 0 (undefined) and hosts
#                 dither to their ideal 7-colour palette.
#   "7.3"         Inky Frame 7.3" ACeP (800x480, 7 colours), panel_ic 34.
#   "7.3-spectra" Inky Frame 7.3" Spectra 6 (800x480, 6 colours), panel_ic 35.
PANEL_CONFIGS = {
    "5.7": (600, 448,
        "000000000100000500ff000000000000000000000000000000ffff000200000000000000"
        "00000000000000000000000000000000040200000000000000ffff000000000000000000"
        "00ffff00000000000000000020000100005802c00173005600000000ffffffffff000708"
        "ffffffffffffffff000000000000000000000000000000ea3d"),
    "7.3": (800, 480,
        "000000000100000500ff000000000000000000000000000000ffff000200000000000000"
        "00000000000000000000000000000000040200000000000000ffff000000000000000000"
        "00ffff00000000000000000020000122002003e001a0006000000000ffffffffff000708"
        "ffffffffffffffff000000000000000000000000000000037c"),
    "7.3-spectra": (800, 480,
        "000000000100000500ff000000000000000000000000000000ffff000200000000000000"
        "00000000000000000000000000000000040200000000000000ffff000000000000000000"
        "00ffff00000000000000000020000123002003e001a0006000000000ffffffffff000408"
        "ffffffffffffffff00000000000000000000000000000033f5"),
}

# OpenDisplay pixel code (one nibble) -> Inky Frame pen index.
# ACeP (5.7" and 7.3"): OpenDisplay 7-colour order is black, white, yellow,
#   red, blue, green, orange; Pimoroni's ACeP pens are black 0, white 1,
#   green 2, blue 3, red 4, yellow 5, orange 6.
# Spectra: OpenDisplay scheme 4 codes (black 0, white 1, yellow 2, red 3,
#   blue 5, green 6) equal Pimoroni's Spectra pens; code 4 is unused -> white.
_ACEP_MAP = bytes([0, 1, 5, 4, 3, 2, 6] + [1] * 9)
_PEN_MAPS = {
    "5.7": _ACEP_MAP,
    "7.3": _ACEP_MAP,
    "7.3-spectra": bytes([0, 1, 2, 3, 1, 5, 6] + [1] * 9),
}


def config_blob(panel):
    blob = bytearray(unhexlify(PANEL_CONFIGS[panel][2]))
    # Fill in the container length (the CRC excludes these two bytes).
    blob[0] = len(blob) & 0xFF
    blob[1] = len(blob) >> 8
    return bytes(blob)


def _resp(status, cmd, data=b""):
    return bytes((status, cmd & 0xFF)) + data


class Device:
    """One OpenDisplay receiver. `graphics` is a PicoGraphics instance."""

    def __init__(self, graphics, panel="5.7", status_led=None):
        self.g = graphics
        self.panel = panel
        self.width, self.height = PANEL_CONFIGS[panel][:2]
        self.frame_bytes = self.width * self.height // 2  # 4 bits per pixel
        self.pen_map = _PEN_MAPS[panel]
        self.config = config_blob(panel)
        self.led = status_led
        self.mac = b"\x00" * 6
        self.refreshing = False
        self._receiving = False
        self._received = 0
        self._x = 0
        self._y = 0
        self.lock = asyncio.Lock()  # one command at a time across transports
        try:
            self.g.set_blocking(False)
        except AttributeError:
            pass

    # ---- telemetry -------------------------------------------------------

    def chip_temp_c(self):
        try:
            import machine
            v = machine.ADC(4).read_u16() * 3.3 / 65535
            return 27 - (v - 0.706) / 0.001721
        except Exception:
            return 20

    def msd(self):
        """16-byte manufacturer data record: id, 11 dynamic bytes, temp, battery, status.

        Same layout as the v1 BLE advertisement. Battery is reported as 0 (unknown):
        reading VSYS on a Pico W needs the wireless chip's pin juggling. TODO.
        """
        t = int((self.chip_temp_c() + 40) * 2)
        t = 0 if t < 0 else (255 if t > 255 else t)
        return bytes((MANUFACTURER_ID & 0xFF, MANUFACTURER_ID >> 8)) + bytes(11) + bytes((t, 0, 0))

    # ---- dispatch --------------------------------------------------------

    async def handle(self, frame, send):
        """Handle one request frame; `send` is an async callable taking bytes."""
        if len(frame) < 2:
            return
        cmd = (frame[0] << 8) | frame[1]
        payload = memoryview(frame)[2:]
        async with self.lock:
            await self._dispatch(cmd, payload, send)

    async def _dispatch(self, cmd, payload, send):
        if cmd == CMD_DIRECT_WRITE_DATA:
            await send(self._data(payload))
        elif cmd == CMD_FIRMWARE_VERSION:
            await send(_resp(ACK, cmd, bytes((FW_MAJOR, FW_MINOR, len(FW_SHA))) + FW_SHA + bytes((FW_PATCH,))))
        elif cmd == CMD_CONFIG_READ:
            await self._send_config(send)
        elif cmd == CMD_READ_MSD:
            await send(_resp(ACK, cmd, self.msd()))
        elif cmd == CMD_DIRECT_WRITE_START:
            await send(await self._start(payload))
        elif cmd == CMD_DIRECT_WRITE_END:
            await self._end(payload, send)
        elif cmd == CMD_REBOOT:
            import machine
            machine.reset()
        elif cmd == CMD_DEEP_SLEEP:
            await send(_resp(NACK, cmd, b"\x00"))  # OD_ERR_DEEP_SLEEP unsupported
        else:
            # Config writes, auth, LEDs, partial and pipe writes are not supported yet.
            await send(_resp(NACK, cmd))

    async def _send_config(self, send):
        # [00][40][chunk:2 LE][total:2 LE on chunk 0][data], each frame <= 100 bytes.
        cfg = self.config
        total = len(cfg)
        first = MAX_RESPONSE - 6
        await send(_resp(ACK, CMD_CONFIG_READ, b"\x00\x00" + bytes((total & 0xFF, total >> 8)) + cfg[:first]))
        off = first
        n = 1
        while off < total:
            part = cfg[off:off + MAX_RESPONSE - 4]
            await send(_resp(ACK, CMD_CONFIG_READ, bytes((n & 0xFF, n >> 8)) + part))
            off += len(part)
            n += 1

    # ---- image transfer --------------------------------------------------

    async def _start(self, payload):
        if len(payload):
            # A size field means a compressed upload; our config does not offer one.
            return _resp(NACK, CMD_DIRECT_WRITE_START)
        for _ in range(40):  # let a refresh in progress finish (up to ~4 s)
            if not self.refreshing:
                break
            await asyncio.sleep(0.1)
        if self.refreshing:
            return _resp(NACK, CMD_DIRECT_WRITE_START)
        self._receiving = True
        self._received = 0
        self._x = 0
        self._y = 0
        if self.led:
            self.led.on()
        return _resp(ACK, CMD_DIRECT_WRITE_START)

    def _data(self, payload):
        if not self._receiving or self._received + len(payload) > self.frame_bytes:
            return _resp(NACK, CMD_DIRECT_WRITE_DATA)
        self._blit(payload)
        self._received += len(payload)
        return _resp(ACK, CMD_DIRECT_WRITE_DATA)

    def _blit(self, data):
        # 4 bpp, row-major, high nibble = left pixel. Runs of one colour go
        # out as a single pixel_span to keep the Python loop cheap.
        g = self.g
        pen_map = self.pen_map
        width = self.width
        x = self._x
        y = self._y
        run_pen = -1
        run_x = x
        run_len = 0
        for i in range(len(data)):
            b = data[i]
            for p in (pen_map[b >> 4], pen_map[b & 0x0F]):
                if p != run_pen:
                    if run_len:
                        g.set_pen(run_pen)
                        g.pixel_span(run_x, y, run_len)
                    run_pen = p
                    run_x = x
                    run_len = 0
                run_len += 1
                x += 1
                if x == width:
                    g.set_pen(run_pen)
                    g.pixel_span(run_x, y, run_len)
                    run_pen = -1
                    run_len = 0
                    x = 0
                    y += 1
        if run_len:
            g.set_pen(run_pen)
            g.pixel_span(run_x, y, run_len)
        self._x = x
        self._y = y

    async def _end(self, payload, send):
        if not self._receiving or self._received != self.frame_bytes:
            self._receiving = False
            if self.led:
                self.led.off()
            await send(_resp(NACK, CMD_DIRECT_WRITE_END))
            return
        self._receiving = False
        await send(_resp(ACK, CMD_DIRECT_WRITE_END))
        # refresh mode (payload[0]) is ignored: these panels only do full refreshes.
        # The refresh runs as its own task so the command lock is free meanwhile.
        self.refreshing = True
        asyncio.create_task(self._refresh_and_report(send))

    async def _refresh_and_report(self, send):
        ok = await self._refresh()
        try:
            await send(_resp(ACK, RESP_REFRESH_OK if ok else RESP_REFRESH_TIMEOUT))
        except Exception:
            pass  # the host went away during the refresh

    async def _refresh(self, timeout_s=90):
        self.refreshing = True
        try:
            self.g.update()  # non-blocking: returns once the panel starts refreshing
            await asyncio.sleep(1)
            waited = 1
            while self._busy():
                if waited >= timeout_s:
                    return False
                await asyncio.sleep(0.5)
                waited += 0.5
            return True
        finally:
            self.refreshing = False
            if self.led:
                self.led.off()

    def _busy(self):
        try:
            return self.g.is_busy()
        except AttributeError:
            return False
