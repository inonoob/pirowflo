"""Bluetooth names of rowers that speak FTMS but may not say so in their advertisement.

A rower should announce the Fitness Machine Service (0x1826). Some leave it out, so the search
and the scan on the web page also go by these names. A name is only a hint: after connecting,
the rower must have the FTMS Rower Data characteristic, or it is let go again.

The names are in adapters/known_rowers.json, with what is known about each rower. They are compared in upper case.
"""

from adapters.known_rowers import STARTS, WHOLE


def is_known_rower(name):
    """True if this is the Bluetooth name of a rower known to speak FTMS."""
    name = str(name or "").upper()
    return name.startswith(STARTS) or bool(WHOLE.fullmatch(name.strip()))


def is_pulley_name(name):
    """True if this is the Bluetooth name of a SmartRow pulley: "SmartRow", some show a number
    after it. The SmartRow handle ("SmartRowFTMS 01") is an FTMS rower, not a pulley."""
    return str(name or "").startswith("SmartRow") and not is_known_rower(name)
