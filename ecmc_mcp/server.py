"""Local stdio MCP entry point. No arbitrary PV or parser writes."""
import argparse
import os
from mcp.server.fastmcp import FastMCP
from .backend import Backend, epics_reader
from .diagnostics import decode_error
from .plc_diagnostics import request
from .parameter_diagnostics import request as parameter_request

def create_server(backend):
    mcp = FastMCP("ECMC")
    @mcp.tool()
    def list_iocs() -> list[str]:
        """List explicitly configured IOC prefixes (not network discovery)."""
        return list(backend.prefixes)

    @mcp.tool()
    def get_system_overview(prefix: str) -> dict:
        """Discover a production IOC from existing read-only configuration and status records."""
        return backend.system_overview(prefix)

    @mcp.tool()
    def get_ioc_status(prefix: str) -> dict:
        """Read IOC configuration summary and error status."""
        return backend.ioc_status(prefix)

    @mcp.tool()
    def get_rt_timing(prefix: str) -> dict:
        """Read existing thread diagnostics, without starting acquisition."""
        return backend.timing(prefix)

    @mcp.tool()
    def list_axes(prefix: str) -> dict:
        """Follow configured axis IDs, reporting incomplete discovery."""
        return backend.objects(prefix, "AX")

    @mcp.tool()
    def list_slaves(prefix: str) -> dict:
        """List configured EtherCAT slaves and hardware types."""
        return backend.objects(prefix, "EC")

    @mcp.tool()
    def list_plcs(prefix: str) -> dict:
        """List configured PLC IDs and descriptions."""
        return backend.objects(prefix, "PLC")

    @mcp.tool()
    def get_axis_status(prefix: str, axis: int) -> dict:
        """Read native and motor record status; values are not simultaneous."""
        return backend.axis(prefix, axis)

    @mcp.tool()
    def get_axis_config(prefix: str, axis: int) -> dict:
        """Read selected axis configuration fields."""
        return backend.axis(prefix, axis, config=True)

    @mcp.tool()
    def get_error_description(error_id: int) -> dict:
        """Decode ECMC error or warning ID using a local catalog; unknown IDs remain unknown."""
        return decode_error(error_id)

    @mcp.tool()
    def get_master_status(prefix: str) -> dict:
        """Read the configured EtherCAT master's communication status."""
        return backend.ethercat(prefix, "master")

    @mcp.tool()
    def get_domain_status(prefix: str, domain: int) -> dict:
        """Read one EtherCAT domain's working counter and failure status."""
        return backend.ethercat(prefix, "domain", domain)

    @mcp.tool()
    def get_slave_status(prefix: str, slave: int) -> dict:
        """Read one configured master's slave identity and AL state."""
        return backend.ethercat(prefix, "slave", slave)

    @mcp.tool()
    def diagnose_axis(prefix: str, axis: int) -> dict:
        """Read extended native and motor diagnostics, including interlocks and status bits."""
        return backend.axis(prefix, axis, extended=True)

    @mcp.tool()
    def get_ioc_capabilities(prefix: str) -> dict:
        """Probe existing IOC records without writes; absence does not prove unsupported."""
        return backend.capabilities(prefix)

    @mcp.tool()
    def get_plc_status(prefix: str, plc: int) -> dict:
        """Read PLC status records without writes."""
        return backend.plc_status(prefix, plc)

    if backend.any_allowed("plc"):
        @mcp.tool()
        def get_plc_source(prefix: str, plc: int) -> dict:
            """Request compiled PLC source and registered variable metadata via fixed diagnostic PVs."""
            return backend.plc_inspect(prefix, plc)

        @mcp.tool()
        def list_plc_variables(prefix: str, plc: int) -> dict:
            """Request registered variable metadata; indices correspond to snapshot pages."""
            data = backend.plc_inspect(prefix, plc)
            return {"variables": data["variables"]}

        @mcp.tool()
        def read_plc_variables(prefix: str, plc: int, page: int = 0) -> dict:
            """Request a bounded page of up to 32 registered PLC values; no variable writes."""
            return backend.plc_inspect(prefix, plc, page)

    if backend.any_allowed("parameter"):
        @mcp.tool()
        def list_parameters(prefix: str, page: int = 0) -> dict:
            """Discover one page of 32 actual ECMC registry parameters."""
            return backend.parameters(prefix,page)

        @mcp.tool()
        def search_parameters(prefix: str, pattern: str, page: int = 0,
                              port: str | None = None, data_type: str | None = None) -> dict:
            """Search one registry page using a glob; follow next_page for remaining pages."""
            return backend.parameters(prefix,page,pattern,port,data_type)

        @mcp.tool()
        def read_parameters(prefix: str, page: int, indices: list[int]) -> dict:
            """Read up to 16 linked scalar EPICS records from one registry page; not raw RT values."""
            return backend.parameters(prefix,page,indices=indices)

    return mcp

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ioc", action="append", default=[])
    parser.add_argument("--allow-plc-diagnostics", action="store_true", help="Permit fixed PLC diagnostic request PV writes")
    parser.add_argument("--allow-parameter-diagnostics", action="store_true")
    parser.add_argument("--config", help="JSON file with per-IOC access policies (authoritative)")
    args = parser.parse_args()
    from .access_config import resolve
    try:
        prefixes, policies = resolve(args.config, args.ioc, os.environ.get("ECMC_IOCS", ""),
                                     args.allow_plc_diagnostics, args.allow_parameter_diagnostics)
        backend = Backend(prefixes, epics_reader,
                          plc_diagnostics=request if any("plc" in v for v in policies.values()) else None,
                          parameter_diagnostics=parameter_request if any("parameter" in v for v in policies.values()) else None,
                          access_policies=policies)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    create_server(backend).run(transport="stdio")

if __name__ == "__main__":
    main()
