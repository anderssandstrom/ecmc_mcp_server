"""Strict, dependency-free access configuration; explicit policy wins."""
import json
from .backend import valid_name

def resolve(path, cli_iocs, env_iocs, allow_plc=False, allow_parameter=False):
    if path:
        if cli_iocs or allow_plc or allow_parameter:
            raise ValueError("--config cannot be combined with --ioc or global diagnostic flags")
        with open(path, encoding="utf-8") as f:
            data=json.load(f)
        if not isinstance(data,dict) or set(data)!={"iocs"} or not isinstance(data["iocs"],list):
            raise ValueError("Expected JSON object with an iocs list")
        policies={}
        for row in data["iocs"]:
            if not isinstance(row,dict) or "prefix" not in row or set(row)-{"prefix","access","parameter_diagnostics"}:
                raise ValueError("Invalid IOC configuration entry")
            if not isinstance(row["prefix"],str):
                raise ValueError("IOC prefix must be a string")
            prefix=valid_name(row["prefix"].rstrip(":"))
            if prefix in policies:
                raise ValueError("Duplicate IOC prefix")
            mode=row.get("access","readonly")
            experimental=row.get("parameter_diagnostics",False)
            if mode not in ("readonly","diagnostics") or type(experimental) is not bool:
                raise ValueError("Invalid IOC access policy")
            if experimental and mode!="diagnostics":
                raise ValueError("Parameter diagnostics require diagnostic access")
            policies[prefix]=frozenset((["plc"] if mode=="diagnostics" else [])+
                                      (["parameter"] if experimental else []))
    else:
        grants=frozenset((["plc"] if allow_plc else [])+(["parameter"] if allow_parameter else []))
        policies={valid_name(p.strip().rstrip(":")):grants
                  for p in (cli_iocs or env_iocs.split(",")) if p.strip()}
    if not policies:
        raise ValueError("Configure at least one IOC prefix")
    return list(policies),policies
