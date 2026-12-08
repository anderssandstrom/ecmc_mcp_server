# ECMC MCP server

Initial read-only MCP diagnostics server for ECMC / ECMCCFG. Runs outside the IOC and uses existing Channel Access PVs. No ECMC real-time changes, motion commands, arbitrary PV writes or command parser access. Fixed diagnostic transactions are opt-in.

## Local setup

From this repository, run:

    ./setup.sh
    ./test.sh

Setup creates a repository-local .venv and installs dependencies only there.
No package installation, shell activation, global entry points, Java or
JavaScript are needed. Set PYTHON=/path/to/python3 before setup to choose
the interpreter (Python 3.10 or newer). Delete .venv to remove dependencies.
The scripts locate the repository relative to their own path.
Running ./test.sh without arguments runs pytest.

## Run with a local MCP client

Configure EPICS_CA_ADDR_LIST and EPICS_CA_AUTO_ADDR_LIST as appropriate for your test IOC network. Example client configuration (adjust the absolute executable path):

    {
      "mcpServers": {
        "ecmc": {
          "command": "/absolute/path/ecmc_mcp_server/start.sh",
          "args": ["--ioc", "SIMIOC"]
        }
      }
    }

Repeat --ioc to allow more prefixes, or set ECMC_IOCS to a comma-separated list. The server speaks stdio, not interactive terminal text. Start a simulation IOC separately. Ask the MCP client to list axes, inspect one axis or read real-time timing.

## Scope and limitations

Fourteen tools provide configured IOC listing, IOC status, timing, axis/slave/PLC inventory and selected axis status/configuration. PV naming follows the Qt-independent mappings in ecmc_cfg_tool; no Qt dependency. Inventory is bounded, and partial reads are explicitly marked. Missing PVs are unavailable, never zero. Independent reads are not coherent snapshots. Requests are serialized, rate limited and subject to a soft deadline; CA connection and read timeouts can extend that deadline slightly.

The IOC prefix list is not an authentication or network security boundary. Use only approved CA networks and server-side EPICS read-only access rules. Axis motor names are resolved from trusted IOC metadata. Do not connect to untrusted IOCs or export operational data to a cloud AI without authorization. This release supports local stdio only; authenticated remote HTTP, parameter reports, PLC diagnostic transactions and sampler ownership are future work. Sampler and PLC snapshot operations need explicitly scoped diagnostic writes, so they are deliberately excluded from this strictly read-only release.

## Development

Run the mock tests before testing against SIMIOC. No live hardware tests are implied by the unit tests.

## Python-only test client

No Java, JavaScript, Node.js, browser or additional dependencies are required.
After installation, the CLI starts and stops the server automatically and uses
the actual MCP stdio protocol. Tool discovery and configured IOC listing do
not require a running IOC.

    ./test.sh --ioc SIMIOC --list-tools --list-iocs

Start the simulated IOC before running live checks. For the local Podman
simulation with forwarded CA ports:

    export EPICS_CA_AUTO_ADDR_LIST=NO
    export EPICS_CA_ADDR_LIST=127.0.0.1
    caget SIMIOC:MCU-Cfg-Rate

Use the actual IOC prefix and network settings for other environments.

    ./test.sh --ioc SIMIOC --status
    ./test.sh --ioc SIMIOC --list-axes
    ./test.sh --ioc SIMIOC --axis 1
    ./test.sh --ioc SIMIOC --test-all

--test-all exercises the diagnostic tools,
using the first discovered axis unless --axis is specified. Incomplete
inventories, wholly unavailable signal groups and tool errors produce exit
code 1. Individual optional PVs may be unavailable without failing the group.
This is a connectivity smoke test, not a validation of motion or diagnostic
values. Empty inventories are accepted only if the IOC reports a complete
list. The client never commands motion and respects the server rate limit.
EPICS environment variables are inherited by the server subprocess.

## Extended diagnostics

Error and warning IDs are decoded against a bundled snapshot of the ecmc_cfg_tool error catalog; unknown IDs remain unknown. MSTA bits and RT timing units are included. Master, domain and slave diagnostics use existing records. Capability probes do not write or infer support from missing PVs. Extended axis diagnostics preserve raw active-low limits and expose their interpreted state. Optional diagnostics can be unavailable on older IOCs. No PLC diagnostic transactions or sampler writes are included.

## PLC diagnostics (opt-in)

`get_plc_status` uses ordinary read-only records. Start with `--allow-plc-diagnostics` to additionally expose `get_plc_source`, `list_plc_variables` and `read_plc_variables`. The latter tools issue only fixed tokenized DiagCmd, DiagStat.PROC and DiagData.PROC requests. They never modify PLC variables, motion or configuration. Requests share the existing backend rate limit and deadline. Other clients may replace a request; tokens detect replacement but cannot guarantee exclusive ownership. Pages are 32 registered variables, not a coherent multi-page snapshot. Older IOCs may lack these records.

Test using `./test.sh --ioc SIMIOC --test-all --allow-plc-diagnostics`.

## Parameter diagnostics (experimental MCP IOC branches)

Use matched `ecmc/MCP` and `ecmccfg/MCP` branches. Start with `--allow-parameter-diagnostics`. `list_parameters` and `search_parameters` operate on one page of 32 actual registered parameters; follow `next_page` even if a search page has no matches. `read_parameters` takes up to 16 indices from a single page and reads only associated scalar EPICS records within the configured IOC prefix. Values are record values, not raw internal values; unlinked or array parameters are reported unsupported. No sampler activation or arbitrary command writes. Test with `./test.sh --ioc SIMIOC --test-all --allow-plc-diagnostics --allow-parameter-diagnostics`.

## Mixed read-only and diagnostic IOCs

Use `./start.sh --config iocs.json` with a JSON file based on `iocs.example.json`. JSON avoids additional Python dependencies. Missing access defaults to readonly. Diagnostic mode enables fixed PLC diagnostic requests only; experimental parameter requests additionally require `"parameter_diagnostics": true`. The configuration file is authoritative and cannot be combined with global diagnostic flags or --ioc. ECMC_IOCS is ignored when a configuration file is supplied. Legacy CLI options retain their explicit global behavior. Overview and capability tools report the per-IOC permission ceiling; this is not a claim about actual CA write access. No test writes are used to discover permission. Diagnostic tools are listed only if at least one IOC permits them, and the backend rejects requests to other IOCs before any CA operation. CA access rules remain the actual security boundary. Sampler writes and motion commands are not enabled.
