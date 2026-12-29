"""Code Mode's c5t tool server: tools load, run in the project folder, and answer over MCP."""

import json
import os
import shutil
import sys
from pathlib import Path

import anyio
import pytest

from c5t.execution.codemode import tools as toolbox

HERE = Path(__file__).resolve().parent
# The folder the fixture paths start from: the staging folder here, the repo root in c5t.
STAGING = next(p for p in HERE.parents if (p / "control").is_dir() or (p / "src" / "c5t").is_dir())
TOOLS = HERE / "fixtures" / "tools-test.toml"
ARGS = {
    "plant": "src/c5t/verification/packs/control/options/fixtures/fx_2nd/plant.toml",
    "requirements": "src/c5t/verification/packs/control/options/fixtures/fx_2nd/requirements.toml",
    "options": {"name": "zeta", "values": [0.6, 0.7]},
}


def _by_name():
    return {t.name: t for t in toolbox.load(TOOLS)}


def test_built_in_list_is_read_only_checks():
    names = {t.name for t in toolbox.load()}
    assert {"control_options", "ecvt_reengage", "project_status"} <= names


def test_bad_tool_files(tmp_path):
    bad = tmp_path / "t.toml"
    bad.write_text('[[tool]]\nname = "Bad Name"\ndescription = "x"\nargv = ["x"]\n')
    with pytest.raises(toolbox.ToolError, match="lowercase"):
        toolbox.load(bad)
    bad.write_text('[[tool]]\nname = "a"\ndescription = "x"\nargv = ["x"]\n' * 2)
    with pytest.raises(toolbox.ToolError, match="share a name"):
        toolbox.load(bad)


def test_calls_and_their_failures():
    tools = _by_name()
    answer = toolbox.call(tools["control_options"], ARGS, STAGING)
    assert answer.get("status") in ("PASS", "SKIPPED")
    assert "gave no JSON" in toolbox.call(tools["say_text"], {}, STAGING)["error"]
    assert toolbox.call(tools["say_list"], {}, STAGING) == {"result": [1, 2]}
    assert "longer than" in toolbox.call(tools["slow"], {}, STAGING)["error"]
    assert "could not start" in toolbox.call(tools["missing"], {}, STAGING)["error"]


def _client(command, args, env=None):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def go(work):
        params = StdioServerParameters(command=command, args=args, env=env, cwd=str(STAGING))
        async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
            await session.initialize()
            return await work(session)

    return go


def test_server_over_mcp():
    pytest.importorskip("mcp")
    env = {**os.environ, "PYTHONPATH": str(STAGING / "src")}
    go = _client(
        sys.executable,
        ["-m", "c5t.execution.codemode", "--root", str(STAGING), "--tools", str(TOOLS)],
        env,
    )

    async def work(session):
        listed = [t.name for t in (await session.list_tools()).tools]
        good = await session.call_tool("control_options", ARGS)
        unknown = await session.call_tool("nope", {})
        return listed, json.loads(good.content[0].text), unknown

    listed, good, unknown = anyio.run(go, work)
    assert "control_options" in listed and good["status"] in ("PASS", "SKIPPED")
    assert unknown.is_error and "no c5t tool" in unknown.content[0].text


PCTX = os.environ.get("C5T_PCTX") or shutil.which("pctx")


@pytest.mark.skipif(not PCTX, reason="tool_missing: pctx (set C5T_PCTX)")
def test_worker_code_through_pctx(tmp_path):
    starter = tmp_path / "c5t-server.sh"
    starter.write_text(
        f"#!/bin/sh\nexport PYTHONPATH={STAGING / 'src'}\n"
        f"exec {sys.executable} -m c5t.execution.codemode --root {STAGING} --tools {TOOLS}\n"
    )
    starter.chmod(0o755)
    config = tmp_path / "pctx.json"
    config.write_text(
        json.dumps(
            {
                "name": "c5t",
                "version": "0.1.0",
                "servers": [{"name": "c5t", "command": str(starter), "args": []}],
            }
        )
    )
    go = _client(PCTX, ["-q", "code-mode", "start", "--stdio", "-c", str(config)])
    code = (
        "async function run() { const ok = []; for (const z of [0.6, 0.69, 0.7, 0.8]) {"
        " const r = await C5t.controlOptions({plant: 'src/c5t/verification/"
        "packs/control/options/fixtures/fx_2nd/plant.toml',"
        " requirements: 'src/c5t/verification/"
        "packs/control/options/fixtures/fx_2nd/requirements.toml',"
        " options: {name: 'zeta', values: [z]}});"
        " if (r.evidence.options[0].meets) ok.push(z); } return ok; }"
    )
    escape = (
        "async function run() { try { await fetch('https://example.com'); return 'open'; }"
        " catch (e) { return 'blocked'; } }"
    )

    async def work(session):
        names = [t.name for t in (await session.list_tools()).tools]
        listing = (await session.call_tool("list_functions", {})).content[0].text
        ran = (await session.call_tool("execute_typescript", {"code": code})).content[0].text
        net = (await session.call_tool("execute_typescript", {"code": escape})).content[0].text
        return names, listing, ran, net

    names, listing, ran, net = anyio.run(go, work)
    assert "execute_typescript" in names and "controlOptions" in listing
    assert "0.7" in ran and "0.69" not in ran.split("Return Value")[1]
    assert '"blocked"' in net
