# Runs od_protocol + od_lan under real MicroPython (unix port) with a fake display.
import sys, time
sys.path.insert(0, sys.argv[1])
import asyncio
from od_protocol import Device
from od_lan import LanServer

class FakeGraphics:
    def __init__(self): self.pen = 0; self.busy_until = 0
    def set_blocking(self, b): pass
    def set_pen(self, p): self.pen = p
    def pixel_span(self, x, y, n):
        w = self.dev.width
        assert 0 <= x and x + n <= w and 0 <= y < self.dev.height
        for i in range(y*w+x, y*w+x+n): self.buf[i] = self.pen
    def update(self):
        self.busy_until = time.ticks_add(time.ticks_ms(), int(sys.argv[4]) * 1000 if len(sys.argv) > 4 else 2000)
        with open(sys.argv[3], "wb") as f: f.write(self.buf)
        print("SIM: panel updated")
    def is_busy(self): return time.ticks_diff(self.busy_until, time.ticks_ms()) > 0

async def main():
    g = FakeGraphics()
    dev = Device(g, panel=sys.argv[2]); g.dev = dev; g.buf = bytearray(dev.width * dev.height)
    await LanServer(dev, 24460).start("127.0.0.1")
    print("SIM: listening", dev.width, dev.height)
    await asyncio.sleep(3600)

asyncio.run(main())
