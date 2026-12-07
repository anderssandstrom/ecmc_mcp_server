# ECMC MCP server

Initial read-only MCP diagnostics server for ECMC / ECMCCFG. Runs outside the IOC and uses existing Channel Access PVs. No ECMC real-time changes, caput calls, command parser, motion commands or arbitrary PV access.

## Install

    python -m venv .venv
    source .venv/bin/activate
    pip install -e '.[test]'
    pytest

## Run with a local MCP client

Configure EPICS_CA_ADDR_LIST and EPICS_CA_AUTO_ADDR_LIST as appropriate for your test IOC network. Example client configuration (adjust the absolute executable path):

    {
      "mcpServers": {
        "ecmc": {
          "command": "/absolute/path/ecmc_mcp_server/.venv/bin/ecmc-mcp",
          "args": ["--ioc", "SIMSLIT"]
        }
      }
    }

Repeat --ioc to allow more prefixes, or set ECMC_IOCS to a comma-separated list. The server speaks stdio, not interactive terminal text. Start a simulation IOC separately. Ask the MCP client to list axes, inspect one axis or read real-time timing.

## Scope and limitations

Eight tools provide configured IOC listing, IOC status, timing, axis/slave/PLC inventory and selected axis status/configuration. PV naming follows the Qt-independent mappings in ecmc_cfg_tool; no Qt dependency. Inventory is bounded, and partial reads are explicitly marked. Missing PVs are unavailable, never zero. Independent reads are not coherent snapshots. Requests are serialized, rate limited and subject to a soft deadline; CA connection and read timeouts can extend that deadline slightly.

The IOC prefix list is not an authentication or network security boundary. Use only approved CA networks and server-side EPICS read-only access rules. Axis motor names are resolved from trusted IOC metadata. Do not connect to untrusted IOCs or export operational data to a cloud AI without authorization. This release supports local stdio only; authenticated remote HTTP, error catalogs, parameter reports, PLC diagnostic transactions and sampler ownership are future work. Sampler and PLC snapshot operations need explicitly scoped diagnostic writes, so they are deliberately excluded from this strictly read-only release.

## Development

Run the mock tests before testing against SIMSLIT. No live hardware tests are implied by the unit tests.

## Python-only test client

No Java, JavaScript, Node.js, browser or additional dependencies are required.
After installation, the CLI starts and stops the server automatically and uses
the actual MCP stdio protocol. Tool discovery and configured IOC listing do
not require a running IOC.

    python -m ecmc_mcp.client --ioc SIMSLIT --list-tools --list-iocs

Start the simulated slit IOC before running live checks:

    python -m ecmc_mcp.client --ioc SIMSLIT --status
    python -m ecmc_mcp.client --ioc SIMSLIT --list-axes
    python -m ecmc_mcp.client --ioc SIMSLIT --axis 1
    python -m ecmc_mcp.client --ioc SIMSLIT --test-all

The installed alias is ecmc-mcp-test. --test-all exercises all eight tools,
using the first discovered axis unless --axis is specified. Incomplete
inventories, wholly unavailable signal groups and tool errors produce exit
code 1. Individual optional PVs may be unavailable without failing the group.
This is a connectivity smoke test, not a validation of motion or diagnostic
values. Empty inventories are accepted only if the IOC reports a complete
list. The client never commands motion and respects the server rate limit.
EPICS environment variables are inherited by the server subprocess.
