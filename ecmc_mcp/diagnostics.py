"""Read-only mappings derived from ecmc_cfg_tool diagnostic panels."""
import json
from pathlib import Path

MASTER = ("Stat-OK", "Dom-WC-Complete", "Dom-WC-Incomplete", "Dom-WC-Zero",
          "Dom-FailCntrTot", "SlvCntr", "EntryCntr", "MemmapCntr", "Dom-RedunActive")
DOMAIN = ("WC", "WC-Complete", "WC-Incomplete", "WC-Zero", "FailCntrTot", "RedunActive")
SLAVE = ("HWType", "PnlTyp", "Online", "Operational", "Alstate-Init",
         "Alstate-Preop", "Alstate-Safeop", "Alstate-Op")
MSTA_BITS = ("Direction", "Done", "Plus limit", "Home switch", "Slip enabled",
             "Position maintenance", "Slip/stall", "Encoder home", "Encoder present",
             "Problem", "Moving", "Gain support", "Communication error", "Minus limit", "Homed")
CATALOG = json.loads(Path(__file__).with_name("error_codes.json").read_text())
ERRORS = {}
for row in CATALOG["errors"]:
    ERRORS.setdefault(row["code_dec"], []).append(row["name"])

def integer(value):
    try:
        word = int(value, 0) if isinstance(value, str) else int(value)
        if not isinstance(value, str) and float(value) != word:
            return None
        return word if 0 <= word <= 0xffffffff else None
    except (TypeError, ValueError, OverflowError):
        return None

def decode_error(value):
    word = integer(value)
    if word is None:
        return {"status": "unavailable"}
    names = ERRORS.get(word, [])
    return {"code": word, "hex": hex(word),
            "names": ["NO_ERROR"] if word == 0 else names,
            "status": "known" if word == 0 or names else "unknown",
            "catalog_source": CATALOG["source"]}

def decode_msta(value):
    word = integer(value)
    if word is None:
        return None
    return {name: bool(word & (1 << bit)) for bit, name in enumerate(MSTA_BITS)}
