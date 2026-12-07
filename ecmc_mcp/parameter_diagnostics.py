"""Bounded parameter registry access via fixed diagnostic PVs."""
import contextlib
import secrets
import sys
import time
import fnmatch

def parse_page(raw, token, page):
    if not 0 < len(raw) <= 65536:
        raise ValueError("Invalid parameter payload size")
    header, bounds, *lines = raw.decode("ascii").splitlines()
    if header != f"ECMCPARAM1 {token}":
        raise ValueError("Parameter response token mismatch")
    total, start = map(int, bounds.split())
    if not 0 <= total <= 2097152 or start != page*32 or start > total:
        raise ValueError("Invalid parameter page bounds")
    rows = []
    for line in lines:
        fields = line.split("\t")
        if len(fields) not in (7, 10):
            raise ValueError("Invalid parameter row")
        index, port, name, dtype, asyn, bits, array = fields[:7]
        index, bits, array = int(index), int(bits), int(array)
        if not start <= index < min(start+32,total) or array not in (0,1) or bits < 0:
            raise ValueError("Invalid parameter metadata")
        def decode(s):
            return bytes.fromhex(s).decode("utf-8")
        row = dict(index=index, port=decode(port), name=decode(name),
                   data_type=decode(dtype), asyn_type=decode(asyn),
                   bits=bits, array=bool(array), record=None,
                   sample_cycles=None, asyn_group=None)
        if len(fields)==10:
            record, cycles, group = fields[7:]
            row.update(record=decode(record) or None,
                       sample_cycles=int(cycles) if int(cycles)>=0 else None,
                       asyn_group=int(group) if int(group)>=0 else None)
        if not row["name"] or not row["port"]:
            raise ValueError("Missing parameter identity")
        rows.append(row)
    if [r["index"] for r in rows] != list(range(start,min(start+32,total))):
        raise ValueError("Incomplete or duplicated parameter page")
    return dict(page=page,total=total,parameters=rows,
                next_page=page+1 if start+32<total else None)

def request(prefix, page, deadline, epics_module=None):
    if type(page) is not int or not 0<=page<65536:
        raise ValueError("Invalid parameter page")
    with contextlib.redirect_stdout(sys.stderr):
        if epics_module is None:
            import epics as epics_module
        base=prefix+":MCU-ParamDiag"
        token=(secrets.randbelow(32767)+1)*65536+page
        def budget():
            remaining=deadline-time.monotonic()
            if remaining<=0:
                raise RuntimeError("Parameter diagnostic deadline")
            return min(remaining, .75)
        def put(suffix,value):
            if epics_module.caput(base+suffix,value,wait=True,timeout=budget())!=1:
                raise RuntimeError("Parameter request rejected or unavailable; check IOC runtime and retry after one second")
        def get(suffix,count):
            timeout=budget()
            return epics_module.caget(base+suffix,count=count,as_string=False,
                use_monitor=False,timeout=timeout,connection_timeout=timeout)
        put("Cmd",token)
        put("Stat.PROC",1)
        if get("Stat",1)!=token:
            raise RuntimeError("Parameter status token mismatch")
        put("Data.PROC",1)
        raw=get("Data",65536)
        if raw is None:
            raise RuntimeError("Parameter waveform unavailable")
        return parse_page(bytes(raw).split(b"\0",1)[0],token,page)

def filter_page(data, pattern, port=None, data_type=None):
    if not isinstance(pattern,str) or not 1<=len(pattern)<=200:
        raise ValueError("Invalid search pattern")
    return {**data,"parameters":[r for r in data["parameters"]
        if fnmatch.fnmatchcase(r["name"],pattern)
        and (port is None or r["port"]==port)
        and (data_type is None or r["data_type"]==data_type)],
        "search_scope":"one page; continue using next_page even if no matches"}
