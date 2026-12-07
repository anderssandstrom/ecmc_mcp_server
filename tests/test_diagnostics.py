import sys
from types import SimpleNamespace
from ecmc_mcp.backend import Backend, epics_reader
from ecmc_mcp.diagnostics import decode_error, decode_msta

def test_decode():
    assert decode_error(82688)["names"] == ["ERROR_AXIS_OBJECTS_NULL_OR_EC_INIT_FAIL"]
    assert decode_error(0)["names"] == ["NO_ERROR"]
    assert decode_error(None)["status"] == "unavailable"
    assert decode_msta(18690)["Done"]
    assert decode_msta(18690)["Homed"]
    assert decode_msta(None) is None

def test_text_and_stdout(monkeypatch, capsys):
    def caget(pv, **kw):
        print("CA diagnostic")
        assert kw["as_string"]
        assert kw["count"] > 1
        return "No error"
    monkeypatch.setitem(sys.modules, "epics", SimpleNamespace(caget=caget))
    assert epics_reader("SIMIOC:MCU-ErrMsg", .5) == "No error"
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "CA diagnostic" in captured.err

def test_domain_mapping():
    calls = []
    def read(pv, timeout):
        calls.append(pv)
        return 2 if pv.endswith("Cfg-EC-Mst") else None
    result = Backend(["SIMIOC"], read).ethercat("SIMIOC", "domain", 3)
    assert result["pv_base"] == "SIMIOC:m2-Dom3"
    assert "SIMIOC:m2-Dom3-FailCntrTot" in calls
    assert result["signals"]["WC"]["status"] == "unavailable"

def test_timing_units():
    result = Backend(["SIMIOC"], lambda pv, timeout: 1).timing("SIMIOC")
    assert result["MCU-ThdExeAvg"]["unit"] == "ns"
    assert result["MCU-ThdFrqAvg"]["unit"] == "Hz"


def test_default_domain_mapping():
    calls = []
    def read(pv, timeout):
        calls.append(pv)
        return 0 if pv.endswith("Cfg-EC-Mst") else 1
    result = Backend(["SIMIOC"], read).ethercat("SIMIOC", "domain", 0)
    assert result["pv_base"] == "SIMIOC:m0-Dom"
    assert "SIMIOC:m0-Dom-WC" in calls
    assert "SIMIOC:m0-Dom0-WC" not in calls
    assert result["signals"]["WC"]["status"] == "ok"
