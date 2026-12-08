import asyncio
import json
import pytest
from ecmc_mcp.backend import Backend
from ecmc_mcp.access_config import resolve
from ecmc_mcp.server import create_server

def test_mixed_policy_blocks_before_io():
    calls=[]
    def read(*args,**kwargs):
        calls.append(("read",args))
        return None
    def diag(*args):
        calls.append(("diagnostic",args))
        return {"ok":True}
    b=Backend(["PROD","SIM"],read,plc_diagnostics=diag,parameter_diagnostics=diag,
              access_policies={"SIM":{"plc","parameter"}})
    for f in (lambda: b.plc_inspect("PROD",0),lambda: b.parameters("PROD")):
        with pytest.raises(RuntimeError,match="disabled by access policy"):
            f()
    assert calls==[]
    assert b.access("PROD")["mode"]=="readonly"
    assert not b.access("PROD")["plc_diagnostics"]
    assert b.access("SIM")["plc_diagnostics"]
    assert b.plc_inspect("SIM",0)=={"ok":True}
    assert calls[0][0]=="diagnostic" and calls[0][1][0]=="SIM"

def test_readonly_overview_and_tools():
    def denied(*a):
        pytest.fail("diagnostic callback must not be invoked")
    b=Backend(["PROD"],lambda *a,**kw:None,plc_diagnostics=denied,parameter_diagnostics=denied,
              access_policies={})
    names={t.name for t in asyncio.run(create_server(b).list_tools())}
    assert "get_system_overview" in names
    assert "get_plc_source" not in names and "list_parameters" not in names
    assert b.system_overview("PROD")["access"]["mode"]=="readonly"

def test_config(tmp_path):
    p=tmp_path/"iocs.json"
    p.write_text(json.dumps({"iocs":[{"prefix":"PROD"},{"prefix":"SIM","access":"diagnostics"}]}))
    prefixes,policies=resolve(p,[],"IGNORED")
    assert prefixes==["PROD","SIM"] and policies=={"PROD":set(),"SIM":{"plc"}}
    with pytest.raises(ValueError):
        resolve(p,[],"",True)
    p.write_text(json.dumps({"iocs":[{"prefix":"PROD","parameter_diagnostics":True}]}))
    with pytest.raises(ValueError):
        resolve(p,[],"")
    p.write_text(json.dumps({"iocs":[{"prefix":"PROD"},{"prefix":"PROD:"}]}))
    with pytest.raises(ValueError):
        resolve(p,[],"")

def test_legacy():
    assert resolve(None,["A","B"],"",True)[1]=={"A":{"plc"},"B":{"plc"}}
    assert resolve(None,["A"],"")[1]=={"A":set()}

def test_policy_is_not_mutable():
    b=Backend(["A"],lambda *a,**kw:None)
    with pytest.raises(TypeError):
        b.access_policies["A"]={"plc"}
