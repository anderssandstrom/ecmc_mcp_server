"""Bounded, explicitly configured, read-only Channel Access diagnostics."""
import math
import contextlib
import sys
from .diagnostics import decode_error, decode_msta, MASTER, DOMAIN, SLAVE
import re
import threading
import time

IOC_FIELDS = ("MCU-Cfg-Info", "MCU-Cfg-Mode", "MCU-Cfg-Rate",
              "MCU-Cfg-EC-Mst", "MCU-Cfg-AX-Cnt", "MCU-Cfg-PLC-Cnt",
              "MCU-Cfg-EC-Slv-Cnt", "MCU-Cfg-EC-Dom-Cnt", "MCU-ErrId", "MCU-ErrMsg")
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
    def __init__(self, prefixes, reader, timeout=.5, max_objects=64, plc_diagnostics=None, parameter_diagnostics=None, access_policies=None):
        self.prefixes = tuple(dict.fromkeys(valid_name(p.rstrip(":")) for p in prefixes))
        if not self.prefixes:
            raise ValueError("Configure at least one IOC prefix")
        if not 0 < timeout <= 2 or not 1 <= max_objects <= 128:
            raise ValueError("Invalid read bounds")
        self.reader = reader
        self.plc_diagnostics = plc_diagnostics
        self.parameter_diagnostics = parameter_diagnostics
        # Legacy explicit diagnostic callbacks grant access only when no policy map
        # is supplied. Explicit maps are authoritative and default missing IOCs to read-only.
        from types import MappingProxyType
        allowed = frozenset(k for k, callback in (
            ("plc", plc_diagnostics), ("parameter", parameter_diagnostics)) if callback is not None)
        if access_policies is None:
            access_policies = {p: allowed for p in self.prefixes}
        if set(access_policies) - set(self.prefixes):
            raise ValueError("Access policy for unconfigured IOC")
        policies = {}
        for p in self.prefixes:
            grants = frozenset(access_policies.get(p, ()))
            if not grants <= allowed:
                raise ValueError("Unsupported diagnostic permission")
            policies[p] = grants
        self.access_policies = MappingProxyType(policies)
        self.timeout = timeout
        self.max_objects = max_objects
        self.lock = threading.Lock()
        self.next_call = 0

    def _prefix(self, prefix):
        if prefix not in self.prefixes:
            raise ValueError("IOC is not configured")
        return prefix + ":"

    def access(self, prefix):
        self._prefix(prefix)
        grants = self.access_policies[prefix]
        return {"mode": "diagnostics" if grants else "readonly",
                "plc_diagnostics": "plc" in grants,
                "parameter_diagnostics": "parameter" in grants,
                "arbitrary_writes": False, "motion_commands": False,
                "sampler_writes": False,
                "note": "Local permission ceiling, not confirmation of IOC CA access."}

    def any_allowed(self, feature):
        return any(feature in grants for grants in self.access_policies.values())

    def _require(self, prefix, feature):
        self._prefix(prefix)
        if feature not in self.access_policies[prefix]:
            raise RuntimeError(f"{feature} diagnostic requests disabled by access policy for {prefix}")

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
        def run(d):
            rows = self._group(base, IOC_FIELDS, d)
            rows["MCU-ErrId"]["decoded"] = decode_error(rows["MCU-ErrId"]["value"])
            return rows
        return self._run(run)

    def timing(self, prefix):
        base = self._prefix(prefix)
        def run(d):
            rows = self._group(base, TIMING_FIELDS, d)
            for key, row in rows.items():
                if key.endswith("FrqAvg"):
                    row["unit"] = "Hz"
                elif not key.endswith(("RTPrioOK", "MemLocked")):
                    row["unit"] = "ns"
            return rows
        return self._run(run)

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

    def axis(self, prefix, axis, config=False, extended=False):
        base = self._prefix(prefix)
        def run(d):
            motor = self._motor(base, axis, d)
            fields = CONFIG_FIELDS if config else NATIVE_FIELDS + MOTOR_FIELDS
            if extended:
                fields = tuple(dict.fromkeys(NATIVE_FIELDS + MOTOR_FIELDS + CONFIG_FIELDS +
                    ("-EnaCmd-RB", "-InRT", "-LimFwd", "-LimBwd", "-HomeSwitch",
                     "-SftLimFwdEna-RB", "-SftLimBwdEna-RB", "-SftLimFwdIlock",
                     "-SftLimBwdIlock", "-EncCnt", "-SetEncIdCmd-RB",
                     "-EncMode-RB", "-DrvMode", "-TgtPosCmd.EGU", ".EGU")))
            rows = self._group(motor, fields, d)
            if ".MSTA" in rows:
                rows[".MSTA"]["decoded"] = decode_msta(rows[".MSTA"]["value"])
            for key in ("-ErrId", "-WrnId"):
                if key in rows:
                    rows[key]["decoded"] = decode_error(rows[key]["value"])
            for key in ("-LimFwd", "-LimBwd"):
                if key in rows:
                    raw = rows[key]["value"]
                    rows[key]["active"] = not bool(raw) if raw in (0, 1) else None
            return {"motor": motor, "coherent_snapshot": False, "signals": rows}
        return self._run(run)

    def ethercat(self, prefix, kind, index=0):
        base = self._prefix(prefix)
        if kind not in ("master", "domain", "slave"):
            raise ValueError("Invalid EtherCAT diagnostic type")
        if type(index) is not int or not 0 <= index <= 100000:
            raise ValueError("Invalid EtherCAT ID")
        def run(d):
            master = object_id(self._read(base + "MCU-Cfg-EC-Mst", d)["value"])
            if master is None or master < 0:
                return {"master": master, "signals": {}, "reason": "master unavailable"}
            stem = base + f"m{master}"
            if kind == "domain":
                stem += "-Dom" if index == 0 else f"-Dom{index}"
            elif kind == "slave":
                stem += f"s{index:03d}"
            fields = {"master": MASTER, "domain": DOMAIN, "slave": SLAVE}[kind]
            return {"master": master, "pv_base": stem, "coherent_snapshot": False,
                    "signals": self._group(stem + "-", fields, d)}
        return self._run(run)

    def capabilities(self, prefix):
        base = self._prefix(prefix)
        def run(d):
            rows = self._group(base, ("MCU-Cfg-Info", "MCU-Cfg-AX-Cnt",
                "MCU-Cfg-PLC-Cnt", "MCU-Cfg-EC-Mst", "MCU-Cfg-EC-Dom-Cnt",
                "MCU-Sampler-State", "MCU-PlcWriteEna-RB", "MCU-ParamDiagStat"), d)
            return {"probes": rows, "read_only": not bool(self.access_policies[prefix]),
                    "access": self.access(prefix),
                    "note": "Missing probes mean unavailable, not necessarily unsupported"}
        return self._run(run)

    def plc_status(self, prefix, plc):
        base = self._prefix(prefix)
        self._plc_index(plc)
        return self._run(lambda d: self._group(base + f"PLC{plc:02d}-",
            ("Desc", "EnaCmd", "ScanTime", "Err", "DbgCmd"), d))

    @staticmethod
    def _plc_index(plc):
        if type(plc) is not int or not 0 <= plc <= 100000:
            raise ValueError("Invalid PLC ID")

    def plc_inspect(self, prefix, plc, page=None):
        self._prefix(prefix)
        self._plc_index(plc)
        if page is not None and (type(page) is not int or not 0 <= page < 64):
            raise ValueError("Invalid PLC page")
        self._require(prefix, "plc")
        return self._run(lambda d: self.plc_diagnostics(prefix, plc, page, d))

    def parameters(self, prefix, page=0, pattern=None, port=None, data_type=None, indices=None):
        from .parameter_diagnostics import filter_page
        self._prefix(prefix)
        self._require(prefix, "parameter")
        if type(page) is not int or not 0 <= page < 65536:
            raise ValueError("Invalid parameter page")
        if indices is not None and (not isinstance(indices,list) or not 1<=len(indices)<=16
                or any(type(i) is not int or not page*32<=i<page*32+32 for i in indices)):
            raise ValueError("Select 1 to 16 indices on the requested page")
        def run(d):
            data=self.parameter_diagnostics(prefix,page,d)
            if pattern is not None:
                return filter_page(data,pattern,port,data_type)
            if indices is None:
                return data
            rows=[]
            for i in dict.fromkeys(indices):
                row=next((r for r in data["parameters"] if r["index"]==i),None)
                if row is None:
                    rows.append({"index":i,"status":"not_found","value":None})
                    continue
                record=row.get("record")
                if row["array"] or not record or not NAME.fullmatch(record) or not record.startswith(prefix+":"):
                    value={"value":None,"status":"no_supported_scalar_record"}
                else:
                    value=self._read(record,d)
                rows.append({**row,**value,"value_source":"last linked EPICS record"})
            return {"page":page,"parameters":rows,"coherent_snapshot":False,
                    "note":"Record values may be converted or command setpoints, not raw internal values."}
        return self._run(run)

    def objects(self, prefix, kind):
        base = self._prefix(prefix)
        if kind not in ("AX", "PLC", "EC"):
            raise ValueError("Unknown object type")
        return self._run(lambda d: self._objects(base,kind,d))

    def _objects(self,base,kind,d):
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
    def system_overview(self, prefix):
        base=self._prefix(prefix)
        def run(d):
            ioc=self._group(base,IOC_FIELDS,d)
            ioc["MCU-ErrId"]["decoded"]=decode_error(ioc["MCU-ErrId"]["value"])
            def count(key):
                n=object_id(ioc[key]["value"])
                return n if n is not None and n>=0 else None
            result={"prefix":prefix,"ioc":ioc,"coherent_snapshot":False,"access":self.access(prefix)}
            for n,(key,kind,field) in enumerate((
                    ("axes","AX","MCU-Cfg-AX-Cnt"),
                    ("slaves","EC","MCU-Cfg-EC-Slv-Cnt"),
                    ("plcs","PLC","MCU-Cfg-PLC-Cnt"))):
                expected=count(field)
                now=time.monotonic()
                sub=now+max(0,d-now)/(4-n)
                data={"objects":[],"complete":True,"reason":None} if expected==0 else self._objects(base,kind,sub)
                if expected is not None and expected!=len(data["objects"]):
                    data.update(complete=False,reason="configuration count mismatch or incomplete inventory")
                result[key]=data
            master=count("MCU-Cfg-EC-Mst")
            result["ethercat"]={"master":master,"domain_count":count("MCU-Cfg-EC-Dom-Cnt"),
                "signals":self._group(base+f"m{master}-",MASTER,d) if master is not None else {}}
            result["capabilities"]=self._group(base,("MCU-Sampler-State","MCU-PlcWriteEna-RB"),d)
            for obj in result["axes"]["objects"]:
                if time.monotonic()>=d: break
                try:
                    motor=self._motor(base,obj["id"],d)
                except (RuntimeError,ValueError):
                    continue
                obj["motor"]=motor
                obj["signals"]=self._group(motor,("-Type","-DrvType","-EncCnt","-EncMode-RB",".EGU","-ErrId"),d)
                obj["drive_link"]=self._read(motor+"-CfgLnkDrvPosSet",d)
                enc=object_id(obj["signals"]["-EncCnt"]["value"])
                obj["encoder_links"]=[{"id":i,"link":self._read(motor+f"-Enc{i:02d}-CfgLnkPosAct",d)}
                    for i in range(1,min(enc or 0,8)+1) if time.monotonic()<d]
            for obj in result["plcs"]["objects"]:
                if time.monotonic()>=d: break
                obj["signals"]=self._group(base+f'PLC{obj["id"]:02d}-',("EnaCmd","ScanTime","Err"),d)
            result["deadline_reached"]=time.monotonic()>=d
            result["note"]="Inventory completeness refers to IDs, not optional details. Missing fields are unknown. No diagnostic writes."
            return result
        return self._run(run)


def epics_reader(pv, timeout):
    # stdout is reserved for MCP JSON-RPC. PyEpics can print failures.
    # The backend serializes reads; redirect only the synchronous CA call.
    with contextlib.redirect_stdout(sys.stderr):
        import epics
        text = pv.endswith(("ErrMsg", "MsgTxt", "IlockTxt", "-Desc", "-Nam",
                            "-Pfx", "-HWType", "-PnlTyp", ".EGU", "Cfg-Info", "Cfg-Mode", "CfgLnkDrvPosSet", "CfgLnkPosAct"))
        if text:
            return epics.caget(pv, timeout=timeout, connection_timeout=timeout,
                              use_monitor=False, as_string=True, count=4096)
        return epics.caget(pv, timeout=timeout, connection_timeout=timeout,
                           use_monitor=False, count=1)
