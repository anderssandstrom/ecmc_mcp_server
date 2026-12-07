"""Real MCP handshake and tool discovery without an IOC."""
import subprocess
import sys
from types import SimpleNamespace
import pytest
from ecmc_mcp.client import unpack

def test_stdio_handshake():
    result = subprocess.run(
        [sys.executable, "-m", "ecmc_mcp.client", "--ioc", "SIMSLIT",
         "--list-tools", "--list-iocs"], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert "get_axis_status" in result.stdout
    assert "SIMSLIT" in result.stdout

def test_unpack_error():
    with pytest.raises(RuntimeError, match="test error"):
        unpack(SimpleNamespace(isError=True, content=[SimpleNamespace(text="test error")]))

def test_unpack_structured():
    assert unpack(SimpleNamespace(isError=False, structuredContent={"result": ["SIMSLIT"]})) == ["SIMSLIT"]
