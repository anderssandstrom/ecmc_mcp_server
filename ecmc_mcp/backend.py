"""Bounded, explicitly configured, read-only Channel Access diagnostics."""
import math
import re
import threading
import time

IOC_FIELDS = ("MCU-Cfg-Info", "MCU-Cfg-Mode", "MCU-Cfg-Rate",
              "MCU-Cfg-EC-Mst", "MCU-Cfg-AX-Cnt", "MCU-Cfg-PLC-Cnt",
              "MCU-Cfg-EC-Slv-Cnt", "MCU-ErrId", "MCU-ErrMsg")
TIMING_FIELDS = tuple("MCU-Thd" + s for s in (
    "PrdMin", "PrdMax", "LatMin", "LatMax", "ExeMin", "ExeMax",
    "ExeAvg", "SndMin", "SndMax", "FrqAvg", "RTPrioOK", "MemLocked"))
NATIVE_FIELDS = ("-PosAct", "-PosSet", "-TgtPosCmd", "-PosErr", "-VelAct",
                 "-EnaAct", "-Busy", "-Moving", "-Homed", "-AtTarget",
                 "-Blocked", "-SumIlockFwd", "-SumIlockBwd", "-IlockTxt",
                 "-ErrId", "-WrnId", "-MsgTxt", "-SeqState", "-TrjSrcTyp-RB")
MOTOR_FIELDS = (".VAL", ".RBV", ".DMOV", ".MSTA", ".CNEN", ".HLS", ".LLS", ".LVIO")
CONFIG_FIELDS = ("-Type", "-Ctrl-Kp", "-Ctrl-Ki", "-Ctrl-Kd", "-CfgDLLM",
                 "-CfgDHLM", "-EncSrcTyp-RB", "-TrjSrcTyp-RB", "-DrvType")
NAME = re.compile(r"[A-Za-z0-9_:+-]{1,200}")

def valid_name(value):
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise ValueError("Invalid PV identity")
    return value

def scalar(value):
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise ValueError("Expected scalar")

def object_id(value):
    try:
        n = int(value)
        if float(value) == n and -1 <= n <= 100000:
            return n
    except (ValueError, TypeError, OverflowError):
        pass
    return None

class Backend:
    def __init__(self, prefixes, reader, timeout=.5, max_objects=64):
        self.prefixes = tuple(dict.fromkeys(valid_name(p.rstrip(":")) for p in prefixes))
        if not self.prefixes:
            raise ValueError("Configure at least one IOC prefix")
        if not 0 < timeout <= 2 or not 1 <= max_objects <= 128:
            raise ValueError("Invalid read bounds")
        self.reader = reader
        self.timeout = timeout
        self.max_objects = max_objects
        self.lock = threading.Lock()
        self.next_call = 0

    def _prefix(self, prefix):
        if prefix not in self.prefixes:
            raise ValueError("IOC is not configured")
        return prefix + ":"

    def _read(self, pv, deadline):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return {"value": None, "status": "deadline"}
        try:
            value = scalar(self.reader(pv, timeout=min(self.timeout, remaining)))
            return {"value": value, "status": "ok" if value is not None else "unavailable"}
        except Exception:
            return {"value": None, "status": "unavailable"}

    def _run(self, fn):
        if not self.lock.acquire(blocking=False):
            raise RuntimeError("Another diagnostic request is active")
        try:
            now = time.monotonic()
            if now < self.next_call:
                raise RuntimeError("Rate limited; retry after one second")
            self.next_call = now + 1
            return fn(now + 8)
        finally:
            self.lock.release()

    def _group(self, base, fields, deadline):
        return {f: self._read(base + f, deadline) for f in fields}

    def ioc_status(self, prefix):
        base = self._prefix(prefix)
        return self._run(lambda d: self._group(base, IOC_FIELDS, d))

    def timing(self, prefix):
        base = self._prefix(prefix)
        return self._run(lambda d: self._group(base, TIMING_FIELDS, d))

    def _motor(self, base, axis, deadline):
        if not isinstance(axis, int) or not 0 <= axis <= 100000:
            raise ValueError("Invalid axis ID")
        stem = base + f"MCU-Cfg-AX{axis}-"
        p = self._read(stem + "Pfx", deadline)["value"]
        n = self._read(stem + "Nam", deadline)["value"]
        if not isinstance(p, str) or not isinstance(n, str) or not p or not n:
            raise RuntimeError("Axis identity unavailable")
        p, n = valid_name(p), valid_name(n)
        return valid_name(n if n.startswith(p) or ":" in n else p.rstrip(":") + ":" + n)

    def axis(self, prefix, axis, config=False):
        base = self._prefix(prefix)
        def run(d):
            motor = self._motor(base, axis, d)
            return {"motor": motor, "coherent_snapshot": False,
                    "signals": self._group(motor, CONFIG_FIELDS if config else
                                           NATIVE_FIELDS + MOTOR_FIELDS, d)}
        return self._run(run)

    def objects(self, prefix, kind):
        base = self._prefix(prefix)
        if kind not in ("AX", "PLC", "EC"):
            raise ValueError("Unknown object type")
        def run(d):
            master = None
            if kind == "EC":
                master = object_id(self._read(base + "MCU-Cfg-EC-Mst", d)["value"])
                if master is None or master < 0:
                    return {"objects": [], "complete": False, "reason": "master unavailable"}
            current = object_id(self._read(base + f"MCU-Cfg-{kind}-FrstObjId", d)["value"])
            result, seen = [], set()
            while current is not None and current >= 0 and current not in seen and len(result) < self.max_objects:
                if time.monotonic() >= d:
                    break
                seen.add(current)
                if kind == "AX":
                    stem = base + f"MCU-Cfg-AX{current}-"
                    label = stem + "Nam"
                elif kind == "PLC":
                    stem = base + f"MCU-Cfg-PLC{current}-"
                    label = base + f"PLC{current:02d}-Desc"
                else:
                    stem = base + f"m{master}s{current:03d}-"
                    label = stem + "HWType"
                result.append({"id": current, "name": self._read(label, d)})
                current = object_id(self._read(stem + "NxtObjId", d)["value"])
            return {"objects": result, "complete": current == -1,
                    "reason": None if current == -1 else "unavailable, cycle or read limit"}
        return self._run(run)

def epics_reader(pv, timeout):
    import epics
    return epics.caget(pv, timeout=timeout, connection_timeout=timeout,
                       use_monitor=False, count=1)
