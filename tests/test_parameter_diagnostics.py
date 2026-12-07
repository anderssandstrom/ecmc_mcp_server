import time
import pytest
from ecmc_mcp.parameter_diagnostics import parse_page, filter_page, request
from ecmc_mcp.backend import Backend

def payload(token):
    fields=["0","ecmc".encode().hex(),"ax1.enc.actpos".encode().hex(),
            "F64".encode().hex(),"asynFloat64".encode().hex(),"64","0",
            "IOC:M1-PosAct".encode().hex(),"10","2"]
    return (f"ECMCPARAM1 {token}\n1 0\n"+"\t".join(fields)+"\n").encode()

def test_parse():
    data=parse_page(payload(7),7,0)
    assert data["parameters"][0]["asyn_group"]==2
    assert filter_page(data,"ax1.*")["parameters"]==data["parameters"]
    assert filter_page(data,"ec*")["parameters"]==[]
    assert data["next_page"] is None

def test_invalid():
    with pytest.raises(ValueError):
        parse_page(payload(7),8,0)
    with pytest.raises(ValueError):
        parse_page(b"ECMCPARAM1 7\n1 0\n",7,0)

def test_read():
    b=Backend(["IOC"],lambda pv,timeout: 1.5,
              parameter_diagnostics=lambda p,page,d:parse_page(payload(7),7,page))
    assert b.parameters("IOC",indices=[0])["parameters"][0]["value"]==1.5

def test_outside_prefix():
    data=parse_page(payload(7),7,0)
    data["parameters"][0]["record"]="OTHER:M1"
    def read(*a,**kw):
        pytest.fail("must not read external record")
    b=Backend(["IOC"],read,parameter_diagnostics=lambda *a:data)
    assert b.parameters("IOC",indices=[0])["parameters"][0]["status"]=="no_supported_scalar_record"

def test_transaction():
    class CA:
        writes=[]
        def caput(self,pv,value,**kw):
            self.writes.append(pv)
            if pv.endswith("Cmd"):
                self.token=value
            return 1
        def caget(self,pv,**kw):
            return self.token if pv.endswith("Stat") else payload(self.token)
    ca=CA()
    assert request("IOC",0,time.monotonic()+5,ca)["total"]==1
    assert ca.writes==["IOC:MCU-ParamDiagCmd","IOC:MCU-ParamDiagStat.PROC","IOC:MCU-ParamDiagData.PROC"]
