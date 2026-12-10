# Minimal mDNS / DNS-SD advertiser for OpenDisplay over WiFi.
#
# Announces `<name>._opendisplay._tcp.local.` with SRV (port), TXT (mac, tls,
# fw, cm, pv, msd) and A records, which is what Home Assistant's OpenDisplay
# integration discovers (it needs the `mac` TXT key = the BLE address).
#
# The Pico W firmware already runs lwIP's own mDNS responder on UDP 5353 (it
# answers for the hostname), so this module cannot bind 5353 and cannot answer
# queries. Instead it multicasts unsolicited announcements: a burst at start,
# then one every REANNOUNCE_S, with records that live for TTL_S. python-zeroconf
# (used by Home Assistant and py-opendisplay) accepts these. Strict RFC 6762
# clients that ignore responses not sent from port 5353 will not see them.

import socket
import struct

try:
    import asyncio
except ImportError:
    import uasyncio as asyncio

MDNS_ADDR = "224.0.0.251"
MDNS_PORT = 5353
TTL_S = 120
REANNOUNCE_S = 60

_TYPE_A = 1
_TYPE_PTR = 12
_TYPE_TXT = 16
_TYPE_SRV = 33
_CLASS_IN = 1
_CACHE_FLUSH = 0x8000


def _name(*labels):
    out = b""
    for label in labels:
        if isinstance(label, str):
            label = label.encode()
        out += bytes((len(label),)) + label
    return out + b"\x00"


def _rr(name, rtype, flush, rdata):
    cls = _CLASS_IN | (_CACHE_FLUSH if flush else 0)
    return name + struct.pack(">HHIH", rtype, cls, TTL_S, len(rdata)) + rdata


def _txt(pairs):
    out = b""
    for k, v in pairs:
        item = ("%s=%s" % (k, v)).encode()
        out += bytes((len(item),)) + item
    return out


def build_announcement(instance, hostname, ip, port, txt_pairs):
    """One DNS response packet carrying PTR, SRV, TXT and A answers."""
    service = _name("_opendisplay", "_tcp", "local")
    inst = _name(instance, "_opendisplay", "_tcp", "local")
    host = _name(hostname, "local")
    a, b, c, d = (int(p) for p in ip.split("."))
    answers = (
        _rr(service, _TYPE_PTR, False, inst)
        + _rr(inst, _TYPE_SRV, True, struct.pack(">HHH", 0, 0, port) + host)
        + _rr(inst, _TYPE_TXT, True, _txt(txt_pairs))
        + _rr(host, _TYPE_A, True, bytes((a, b, c, d)))
    )
    # id 0, flags: response + authoritative, 0 questions, 4 answers
    return struct.pack(">HHHHHH", 0, 0x8400, 0, 4, 0, 0) + answers


async def advertise(instance, hostname, ip, port, mac, msd=None, fw="2.0", cm=0x05):
    """Announce forever. `mac` is the BLE address as bytes (6).

    `msd`, if given, returns the 16-byte manufacturer data record. It is sent as
    the `msd` TXT key (28 hex digits, without the company id), with a loop
    counter in the status byte, so every announcement carries a changed TXT
    record. Home Assistant only counts a display as "seen on WiFi" when
    zeroconf reports the service as added or updated. A display it hasn't
    seen for 10 minutes gets its updates over Bluetooth instead. The
    reference firmware publishes `msd` the same way.
    """
    fixed = (
        ("mac", ":".join("%02x" % b for b in mac)),
        ("tls", "0"),
        ("fw", fw),
        ("cm", "%02x" % cm),
        ("pv", "2.2"),
    )
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dest = socket.getaddrinfo(MDNS_ADDR, MDNS_PORT)[0][-1]
    print("mdns: announcing %s._opendisplay._tcp.local on %s:%d" % (instance, ip, port))
    delays = (1, 2, 4, 8)  # start-up burst, then steady re-announcements
    n = 0
    while True:
        txt = fixed
        if msd is not None:
            rec = bytearray(msd()[2:])  # 14 bytes: dynamic[11], temp, battery, status
            rec[13] = (rec[13] & 0x0F) | ((n & 0x0F) << 4)  # loop counter, bits 4-7
            txt = fixed + (("msd", "".join("%02x" % b for b in rec)),)
        packet = build_announcement(instance, hostname, ip, port, txt)
        try:
            sock.sendto(packet, dest)
        except OSError as e:
            print("mdns: send failed:", e)
        packet = None
        await asyncio.sleep(delays[n] if n < len(delays) else REANNOUNCE_S)
        n += 1
