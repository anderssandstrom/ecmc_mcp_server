import time
import pytest
from ecmc_mcp.backend import Backend
from ecmc_mcp.plc_diagnostics import parse_metadata, parse_values, request

def test_metadata():
    assert parse_metadata(b"ECMCPLC1 7\n3\na=b\nL\tstatic.a\n", 7)["variables"][0]["name"] == "static.a"
    with pytest.raises(ValueError):
        parse_metadata(b"ECMCPLC1 7\n3\na=b\n", 8)

def test_values():
    assert parse_values(b"ECMCPLCV1 -65 32 2\n1.5\nnan\n", -65, 1)["values"][1]["value"] is None
    with pytest.raises(ValueError):
        parse_values(b"ECMCPLCV1 -65 32 2\n1.5\n", -65, 1)

def test_disabled_and_validation():
    b = Backend(["IOC"], lambda *a, **kw: None)
    with pytest.raises(RuntimeError, match="disabled"):
        b.plc_inspect("IOC", 0)
    with pytest.raises(ValueError):
        b.plc_inspect("OTHER", 0)
    with pytest.raises(ValueError):
        b.plc_inspect("IOC", 0, 64)

def test_fixed_transaction():
    class CA:
        token = None
        writes = []
        def caput(self, pv, value, **kw):
            self.writes.append(pv)
            if pv.endswith("DiagCmd"):
                self.token = value
            return 1
        def caget(self, pv, **kw):
            return self.token if pv.endswith("DiagStat") else f"ECMCPLC1 {self.token}\\n3\\na=b\\nL\\tstatic.a\\n".replace("\\n","\n").replace("\\t","\t").encode()
    ca = CA()
    assert request("IOC", 0, None, time.monotonic()+5, ca)["source"] == "a=b"
    assert ca.writes == ["IOC:PLC00-DiagCmd", "IOC:PLC00-DiagStat.PROC", "IOC:PLC00-DiagData.PROC"]
