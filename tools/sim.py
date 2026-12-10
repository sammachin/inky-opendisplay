"""Run the app's protocol core + LAN server on desktop Python with a fake Inky display.

Usage: python tools/sim.py [5.7|7.3|7.3-spectra] [out.png]
Then: opendisplay upload --host 127.0.0.1 --port 24460 image.png
"""
import asyncio, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from od_protocol import Device
from od_lan import LanServer
from PIL import Image

ACEP = [(0,0,0),(255,255,255),(0,255,0),(0,0,255),(255,0,0),(255,255,0),(255,128,0),(255,255,255)]
SPECTRA = [(0,0,0),(255,255,255),(255,255,0),(255,0,0),(255,255,255),(0,0,255),(0,255,0),(255,255,255)]

class FakeGraphics:
    def __init__(self, panel, out):
        self.dev = None; self.pen = 0; self.busy_until = 0; self.out = out
        self.pal = SPECTRA if panel == "7.3-spectra" else ACEP
    def set_blocking(self, b): pass
    def set_pen(self, p): self.pen = p
    def pixel_span(self, x, y, n):
        w, h = self.dev.width, self.dev.height
        assert 0 <= x and x + n <= w and 0 <= y < h, (x, y, n)
        self.buf[y*w+x : y*w+x+n] = bytes([self.pen]) * n
    def update(self):
        self.busy_until = asyncio.get_event_loop().time() + 2
        img = Image.new("RGB", (self.dev.width, self.dev.height))
        img.putdata([self.pal[p] for p in self.buf])
        img.save(self.out); print("SIM: panel updated ->", self.out, flush=True)
    def is_busy(self): return asyncio.get_event_loop().time() < self.busy_until

async def main(panel, out):
    g = FakeGraphics(panel, out)
    dev = Device(g, panel=panel); g.dev = dev; g.buf = bytearray(dev.width * dev.height)
    await LanServer(dev, 24460).start("127.0.0.1")
    print("SIM: listening", panel, dev.width, "x", dev.height, flush=True)
    await asyncio.sleep(3600)

asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "5.7", sys.argv[2] if len(sys.argv) > 2 else "sim_out.png"))
