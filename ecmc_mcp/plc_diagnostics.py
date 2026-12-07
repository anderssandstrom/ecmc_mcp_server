"""Fixed, opt-in PLC diagnostic transactions; no parser or variable writes."""
import contextlib
import math
import secrets
import sys
import time

MAX_PAYLOAD = 65536

def parse_metadata(raw, token):
    header, length, body = raw.split(b"\n", 2)
    if header != f"ECMCPLC1 {token}".encode():
        raise ValueError("PLC metadata token mismatch")
    size = int(length)
    if not 0 <= size < len(body) or body[size:size+1] != b"\n":
        raise ValueError("Truncated PLC source")
    variables = []
    for line in body[size+1:].splitlines():
        scope, name = line.decode("utf-8").split("\t", 1)
        if scope not in ("L", "G") or not name:
            raise ValueError("Invalid PLC metadata")
        variables.append({"index": len(variables), "scope": "Local" if scope == "L" else "Global", "name": name})
    return {"source": body[:size].decode("utf-8"), "variables": variables}

def parse_values(raw, token, page):
    header, *lines = raw.splitlines()
    magic, received, start, size = header.decode().split()
    size = int(size)
    if magic != "ECMCPLCV1" or int(received) != token or int(start) != page*32 or not 0 < size <= 32 or len(lines) != size:
        raise ValueError("Invalid or replaced PLC snapshot")
    values = []
    for i, line in enumerate(lines):
        value = float(line)
        values.append({"index": page*32+i, "value": value if math.isfinite(value) else None,
                       "status": "ok" if math.isfinite(value) else "nonfinite"})
    return {"page": page, "values": values, "snapshot": "single page"}

def request(prefix, plc, page, deadline, epics_module=None):
    # All names/values below are generated internally. Caller validates prefix,
    # PLC ID and page. The token detects competing clients, not exclusive ownership.
    with contextlib.redirect_stdout(sys.stderr):
        if epics_module is None:
            import epics as epics_module
        base = f"{prefix}:PLC{plc:02d}-"
        def budget():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("PLC diagnostic deadline")
            return min(remaining, .75)
        def put(suffix, value):
            if epics_module.caput(base+suffix, value, wait=True, timeout=budget()) != 1:
                raise RuntimeError("PLC diagnostic request failed; no automatic retry")
        def get(suffix, count=1):
            timeout = budget()
            return epics_module.caget(base+suffix, use_monitor=False, as_string=False,
                                     count=count, timeout=timeout, connection_timeout=timeout)
        token = (secrets.randbelow(2147483647)+1 if page is None else
                 -((secrets.randbelow((1<<25)-1)+1)*64+page))
        put("DiagCmd", token)
        while True:
            put("DiagStat.PROC", 1)
            if get("DiagStat") == token:
                break
            if page is None:
                raise RuntimeError("PLC metadata unavailable or replaced")
            budget()
            time.sleep(.05)
        put("DiagData.PROC", 1)
        payload = get("DiagData", MAX_PAYLOAD+1)
        if payload is None:
            raise RuntimeError("PLC diagnostic waveform unavailable")
        raw = bytes(payload).split(b"\0", 1)[0]
        if not 0 < len(raw) <= MAX_PAYLOAD:
            raise ValueError("Invalid PLC diagnostic payload size")
        return parse_metadata(raw, token) if page is None else parse_values(raw, token, page)
