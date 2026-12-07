import pytest
from ecmc_mcp.backend import Backend

def make(values):
    calls = []
    def read(pv, timeout):
        calls.append(pv)
        return values.get(pv)
    return Backend(["SIMSLIT"], read), calls

def test_allowlist():
    b, calls = make({})
    with pytest.raises(ValueError):
        b.ioc_status("OTHER")
    assert calls == []

def test_axes():
    b, calls = make({"SIMSLIT:MCU-Cfg-AX-FrstObjId": 2,
                     "SIMSLIT:MCU-Cfg-AX2-Nam": "Gap",
                     "SIMSLIT:MCU-Cfg-AX2-NxtObjId": -1})
    assert b.objects("SIMSLIT", "AX") == {
        "objects": [{"id": 2, "name": {"value": "Gap", "status": "ok"}}],
        "complete": True, "reason": None}

def test_cycle():
    b, _ = make({"SIMSLIT:MCU-Cfg-PLC-FrstObjId": 1,
                 "SIMSLIT:MCU-Cfg-PLC1-NxtObjId": 1})
    assert not b.objects("SIMSLIT", "PLC")["complete"]

def test_axis():
    b, calls = make({"SIMSLIT:MCU-Cfg-AX2-Pfx": "SIMSLIT:",
                     "SIMSLIT:MCU-Cfg-AX2-Nam": "Gap",
                     "SIMSLIT:Gap.RBV": 0.1})
    result = b.axis("SIMSLIT", 2)
    assert result["motor"] == "SIMSLIT:Gap"
    assert result["signals"][".RBV"]["value"] == .1
    assert result["signals"]["-ErrId"]["status"] == "unavailable"
    assert not result["coherent_snapshot"]
    assert not any(p.endswith(".PROC") for p in calls)

def test_rate_limit():
    b, _ = make({})
    b.ioc_status("SIMSLIT")
    with pytest.raises(RuntimeError, match="Rate limited"):
        b.timing("SIMSLIT")

def test_tools():
    from ecmc_mcp.server import create_server
    import asyncio
    b, _ = make({})
    tools = asyncio.run(create_server(b).list_tools())
    assert {t.name for t in tools} == {"list_iocs", "get_ioc_status",
        "get_rt_timing", "list_axes", "list_slaves", "list_plcs",
        "get_axis_status", "get_axis_config", "get_error_description",
        "get_master_status", "get_domain_status", "get_slave_status",
        "diagnose_axis", "get_ioc_capabilities", "get_plc_status", "get_system_overview"}

def test_overview():
    b,calls=make({"SIMSLIT:MCU-Cfg-AX-Cnt":1,"SIMSLIT:MCU-Cfg-PLC-Cnt":0,
        "SIMSLIT:MCU-Cfg-EC-Slv-Cnt":0,"SIMSLIT:MCU-Cfg-AX-FrstObjId":2,
        "SIMSLIT:MCU-Cfg-AX2-NxtObjId":-1,"SIMSLIT:MCU-Cfg-AX2-Nam":"Gap",
        "SIMSLIT:MCU-Cfg-AX2-Pfx":"SIMSLIT:","SIMSLIT:Gap-EncCnt":1,
        "SIMSLIT:Gap-Enc01-CfgLnkPosAct":"ec0.s3.position"})
    data=b.system_overview("SIMSLIT")
    assert all(data[k]["complete"] for k in ("axes","slaves","plcs"))
    assert data["axes"]["objects"][0]["encoder_links"][0]["link"]["value"]=="ec0.s3.position"
    assert not any("ParamDiag" in p or p.endswith(".PROC") for p in calls)
