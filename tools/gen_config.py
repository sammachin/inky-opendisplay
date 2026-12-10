"""Build the OpenDisplay stored-config blobs for each supported Inky Frame, using py-opendisplay.

Prints a PANEL_CONFIGS dict to paste into od_protocol.py.
"""
import sys
from opendisplay.models.config import *
from opendisplay.protocol.config_serializer import serialize_config
from opendisplay.protocol.config_parser import parse_config_response

# name: (width, height, color_scheme, panel_ic, active_w_mm, active_h_mm)
# color_scheme 7 = OpenDisplay 7-colour, 4 = BWGBRY (Spectra 6).
# panel_ic 0 = "undefined": OpenDisplay has no id for the 5.65" 600x448 ACeP panel,
# so hosts dither to the ideal 7-colour palette.
PANELS = {
    "5.7":         (600, 448, 7, 0, 115, 86),
    "7.3":         (800, 480, 7, 34, 160, 96),
    "7.3-spectra": (800, 480, 4, 35, 160, 96),
}

def build(name):
    w, h, scheme, ic, wmm, hmm = PANELS[name]
    sysc = SystemConfig(ic_type=0, communication_modes=0x01 | 0x04, device_flags=0, pwr_pin=0xFF)
    man = ManufacturerData(manufacturer_id=0, board_type=0, board_revision=0)
    pwr = PowerOption(power_mode=2, battery_capacity_mah=bytes(3), sleep_timeout_ms=0, tx_power=0,
        sleep_flags=0, battery_sense_pin=0xFF, battery_sense_enable_pin=0xFF, battery_sense_flags=0,
        capacity_estimator=0, voltage_scaling_factor=0, deep_sleep_current_ua=0, deep_sleep_time_seconds=0,
        charge_enable_pin=0xFF, charge_state_pin=0xFF, charger_flags=0, min_wake_time_seconds=0,
        screen_timeout_seconds=0)
    disp = DisplayConfig(instance_number=0, display_technology=1, panel_ic_type=ic,
        pixel_width=w, pixel_height=h, active_width_mm=wmm, active_height_mm=hmm, tag_type=0, rotation=0,
        reset_pin=0xFF, busy_pin=0xFF, dc_pin=0xFF, cs_pin=0xFF, data_pin=0xFF,
        partial_update_support=0, color_scheme=scheme, transmission_modes=0x08,  # direct write only
        clk_pin=0xFF, reserved_pins=b"\xff" * 7, full_update_mC=0)
    blob = serialize_config(GlobalConfig(system=sysc, manufacturer=man, power=pwr, displays=[disp]))
    d = parse_config_response(blob).displays[0]
    assert (d.pixel_width, d.pixel_height, d.color_scheme, d.panel_ic_type) == (w, h, scheme, ic)
    print(f"{name}: {len(blob)} bytes, {w}x{h}, scheme {scheme}, panel {ic}", file=sys.stderr)
    return w, h, blob.hex()

print("PANEL_CONFIGS = {")
for name in PANELS:
    w, h, hx = build(name)
    parts = [hx[i:i + 72] for i in range(0, len(hx), 72)]
    body = "\n".join('        "%s"' % p for p in parts)
    print(f'    "{name}": ({w}, {h},\n{body}),')
print("}")
