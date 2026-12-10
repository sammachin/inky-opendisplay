# OpenDisplay LAN transport: framed TCP, [len:2 LE][payload], default port 2446.
# One client at a time; a new connection evicts the previous one; 30 s idle
# timeout, which is paused while the panel is refreshing.

try:
    import asyncio
except ImportError:
    import uasyncio as asyncio

MAX_PAYLOAD = 4094
IDLE_TIMEOUT_S = 30


class LanServer:
    def __init__(self, device, port=2446):
        self.device = device
        self.port = port
        self._current = None

    async def start(self, host="0.0.0.0"):
        return await asyncio.start_server(self._client, host, self.port)

    async def _client(self, reader, writer):
        old = self._current
        self._current = writer
        if old is not None:
            try:
                old.close()
            except Exception:
                pass

        async def send(resp):
            n = len(resp)
            writer.write(bytes((n & 0xFF, n >> 8)) + resp)
            await writer.drain()

        try:
            while self._current is writer:
                try:
                    hdr = await asyncio.wait_for(reader.readexactly(2), IDLE_TIMEOUT_S)
                except asyncio.TimeoutError:
                    # A host waiting for "refresh complete" (0x73) sends nothing
                    # for the whole refresh (~32 s on the 5.7"), so a refresh in
                    # progress is not idleness: keep the connection open.
                    if self.device.refreshing:
                        continue
                    print("lan: idle for %d s, closing" % IDLE_TIMEOUT_S)
                    break
                n = hdr[0] | (hdr[1] << 8)
                if n == 0 or n > MAX_PAYLOAD:
                    break
                frame = await reader.readexactly(n)
                await self.device.handle(frame, send)
        except EOFError:
            print("lan: client disconnected")  # normal: e.g. Home Assistant's reachability check
        except Exception as e:  # idle timeout, reset
            print("lan: client closed:", repr(e))
        finally:
            if self._current is writer:
                self._current = None
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
