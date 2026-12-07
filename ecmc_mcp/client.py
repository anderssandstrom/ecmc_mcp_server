"""Python-only MCP smoke client using a real stdio subprocess."""
import argparse
import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

EXPECTED = {"list_iocs", "get_ioc_status", "get_rt_timing", "list_axes",
            "list_slaves", "list_plcs", "get_axis_status", "get_axis_config",
            "get_error_description", "get_master_status", "get_domain_status",
            "get_slave_status", "diagnose_axis", "get_ioc_capabilities", "get_plc_status", "get_system_overview"}

def unpack(result):
    if result.isError:
        raise RuntimeError("MCP tool error: " + " ".join(
            getattr(c, "text", "") for c in result.content))
    data = getattr(result, "structuredContent", None)
    if data is not None:
        if isinstance(data, dict) and set(data) == {"result"}:
            return data["result"]
        return data
    chunks = [c.text for c in result.content if getattr(c, "type", None) == "text"]
    if not chunks:
        raise RuntimeError("No tool response")
    values = []
    for chunk in chunks:
        try:
            values.append(json.loads(chunk))
        except json.JSONDecodeError:
            values.append(chunk)
    return values[0] if len(values) == 1 else values

def available(data):
    return isinstance(data, dict) and any(
        isinstance(v, dict) and v.get("status") == "ok" for v in data.values())

async def execute(args):
    prefix = args.ioc.rstrip(":")
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "ecmc_mcp.server", "--ioc", prefix] +
             (["--allow-plc-diagnostics"] if args.allow_plc_diagnostics else []) +
             (["--allow-parameter-diagnostics"] if args.allow_parameter_diagnostics else []),
        env=dict(os.environ))
    failures = []
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await asyncio.wait_for(session.initialize(), 20)
            listing = await asyncio.wait_for(session.list_tools(), 20)
            names = {tool.name for tool in listing.tools}
            if args.list_tools or args.test_all:
                print(json.dumps({"tools": sorted(names)}, indent=2))
            if args.test_all and not EXPECTED <= names:
                failures.append("Missing expected tools: " + str(EXPECTED - names))

            async def call(name, arguments=None):
                try:
                    result = await asyncio.wait_for(
                        session.call_tool(name, arguments or {}), 30)
                    data = unpack(result)
                    print(json.dumps({"tool": name, "data": data}, indent=2))
                    return data
                except Exception as exc:
                    failures.append(f"{name}: {exc}")
                    return None
                finally:
                    # Backend admits at most one diagnostic request per second.
                    await asyncio.sleep(1.05)

            def check(condition, message):
                if not condition:
                    failures.append(message)

            if args.list_iocs or args.test_all:
                data = await call("list_iocs")
                # Older SDKs can encode a one-element list as a single text item.
                check(data == prefix or (isinstance(data, list) and prefix in data),
                      "Configured IOC missing")
            if args.system_overview or args.test_all:
                data=await call("get_system_overview",{"prefix":prefix})
                check(isinstance(data,dict) and available(data.get("ioc")), "Overview unavailable")
            if args.status or args.test_all:
                data = await call("get_ioc_status", {"prefix": prefix})
                check(available(data), "No IOC status PVs available")
            if args.timing or args.test_all:
                data = await call("get_rt_timing", {"prefix": prefix})
                check(available(data), "No RT timing PVs available")
            axes = []
            slaves = []
            plcs = []
            for flag, name in ((args.list_axes, "list_axes"),
                               (args.list_slaves, "list_slaves"),
                               (args.list_plcs, "list_plcs")):
                if flag or args.test_all:
                    data = await call(name, {"prefix": prefix})
                    check(isinstance(data, dict) and data.get("complete") is True,
                          name + ": inventory incomplete")
                    if name == "list_axes" and isinstance(data, dict):
                        axes = [obj["id"] for obj in data.get("objects", [])]
                    if name == "list_slaves" and isinstance(data, dict):
                        slaves = [obj["id"] for obj in data.get("objects", [])]
                    if name == "list_plcs" and isinstance(data, dict):
                        plcs = [obj["id"] for obj in data.get("objects", [])]
            if args.test_all and plcs:
                plc = plcs[0]
                data = await call("get_plc_status", {"prefix": prefix, "plc": plc})
                check(available(data), "No PLC status PVs available")
                if args.allow_plc_diagnostics:
                    meta = await call("get_plc_source", {"prefix": prefix, "plc": plc})
                    await call("list_plc_variables", {"prefix": prefix, "plc": plc})
                    if isinstance(meta, dict) and meta.get("variables"):
                        await call("read_plc_variables", {"prefix": prefix, "plc": plc, "page": 0})
            if args.test_all:
                await call("get_ioc_capabilities", {"prefix": prefix})
                await call("get_error_description", {"error_id": 82688})
                await call("get_master_status", {"prefix": prefix})
                await call("get_domain_status", {"prefix": prefix, "domain": 0})
                if slaves:
                    await call("get_slave_status", {"prefix": prefix, "slave": slaves[0]})
            if args.test_all and args.allow_parameter_diagnostics:
                data=await call("list_parameters",{"prefix":prefix,"page":0})
                check(isinstance(data,dict) and bool(data.get("parameters")),"Parameter catalogue empty")
                await call("search_parameters",{"prefix":prefix,"pattern":"*","page":0})
                if isinstance(data,dict) and data.get("parameters"):
                    rows=data["parameters"]
                    linked=[r["index"] for r in rows if r.get("record") and not r["array"]]
                    await call("read_parameters",{"prefix":prefix,"page":0,
                               "indices":linked[:4] or [rows[0]["index"]]})
                    if data.get("next_page") is not None:
                        await call("list_parameters",{"prefix":prefix,"page":data["next_page"]})
            selected = [args.axis] if args.axis is not None else axes[:1]
            if args.test_all:
                check(bool(selected), "No axis discovered; axis tests cannot run")
            for axis in selected:
                for name in ("get_axis_status", "get_axis_config", "diagnose_axis") if args.test_all else ("get_axis_status", "get_axis_config"):
                    data = await call(name, {"prefix": prefix, "axis": axis})
                    check(isinstance(data, dict) and available(data.get("signals")),
                          name + ": no axis signals available")
    if failures:
        for failure in failures:
            print("FAIL: " + failure, file=sys.stderr)
        return 1
    print("PASS: requested MCP checks completed", file=sys.stderr)
    return 0

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ioc", required=True)
    for flag in ("list-tools", "list-iocs", "status", "timing", "list-axes",
                 "list-slaves", "list-plcs", "system-overview", "test-all"):
        parser.add_argument("--" + flag, action="store_true")
    parser.add_argument("--axis", type=int)
    parser.add_argument("--allow-plc-diagnostics", action="store_true")
    parser.add_argument("--allow-parameter-diagnostics", action="store_true")
    args = parser.parse_args()
    if not any(v for k, v in vars(args).items() if k not in ("ioc", "axis")) and args.axis is None:
        parser.error("Select at least one check, e.g. --list-tools or --test-all")
    try:
        return asyncio.run(execute(args))
    except (Exception, KeyboardInterrupt) as exc:
        print(f"MCP client failed: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(main())
