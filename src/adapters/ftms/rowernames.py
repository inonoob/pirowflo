"""Bluetooth names of rowers that speak FTMS but may not say so in their advertisement.

A rower should announce the Fitness Machine Service (0x1826). Some leave it out, so the search
and the scan on the web page also go by these names. A name is only a hint: after connecting,
the rower must have the FTMS Rower Data characteristic, or it is let go again.

The names come from qdomyos-zwift (https://github.com/cagnulein/qdomyos-zwift) and Oarlink
(https://github.com/oarlink/oarlink), both GPL-3.0; "SmartRowFTMS" is the SmartRow handle. They are compared in upper case.
"""

import re

# Beginnings of names. A space or dash at the end belongs to the name.
_STARTS = (
    "CR 00", "KAYAKPRO", "WHIPR", "H-181-", "YOSUDA-RM", "FEIER-RM", "NICEDAY-RM", "YSD-RM",
    "S4 COMMS", "KS-WLT", "KS-HT-", "KS-WM10", "KS-ZJ-WM10PRO", "KS-MK-WM10PRO", "KS-JD-BRW01",
    "KS-JD-KRW01", "KS-MST-RW01", "I-ROWER", "FIT-RW-", "YS_R1PLUS", "YS_R1_", "MRK-CRYDN-",
    "MRK-R06-", "MRK-R15-", "MRK-R11S-", "YOROTO-RW-", "SF-RW", "SMARTROWER", "SMARTROWFTMS", "NORDLYS", "ROWER ",
    "COACH 2", "ROGUE CONSOLE ", "DFIT-L-R", "AIRBORNE-", "XEBEX",
)

# Whole names: Sole, Spirit and Xterra (all made by Dyaco), alone or as "SR500 - 1A2B";
# and the Concept2 PM5 on a RowErg ("PM5 430000000 Row").
_WHOLE = re.compile(r"(SR500|SR550|CSC880|CSC900|CSC980|CVC800)( *- *[0-9A-F]{4})?|PM5.*ROW")


def is_known_rower(name):
    """True if this is the Bluetooth name of a rower known to speak FTMS."""
    name = str(name or "").upper()
    return name.startswith(_STARTS) or bool(_WHOLE.fullmatch(name.strip()))


def is_pulley_name(name):
    """True if this is the Bluetooth name of a SmartRow pulley: "SmartRow", some show a number
    after it. The SmartRow handle ("SmartRowFTMS 01") is an FTMS rower, not a pulley."""
    return str(name or "").startswith("SmartRow") and not is_known_rower(name)
