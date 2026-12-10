# Settings for the Inky Frame OpenDisplay app. Edit before copying to the board.

# Which Inky Frame you have:
#   "5.7"         - Inky Frame 5.7" (600x448, 7-colour ACeP)
#   "7.3"         - Inky Frame 7.3" with the original 7-colour ACeP panel
#   "7.3-spectra" - Inky Frame 7.3" with the Spectra 6 panel (sold from 2025)
PANEL = "5.7"

# Bluetooth: needed for Home Assistant discovery and the opendisplay.org web tools.
ENABLE_BLE = True
BLE_NAME = ""  # empty = "OD" + last 3 bytes of the Bluetooth address

# WiFi/LAN: faster uploads from the `opendisplay` CLI with --host <ip>.
ENABLE_LAN = True
WIFI_SSID = ""
WIFI_PASSWORD = ""
HOSTNAME = "inkyframe"
LAN_PORT = 2446
# Announce the frame on the network (mDNS) so Home Assistant finds it over WiFi.
ENABLE_MDNS = True
