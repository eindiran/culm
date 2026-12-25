"""
The MCP server (`culm mcp`) end to end: an in-process MCP client calls its tools, which
run the real commands against fakes of the printer's connections.
"""

import asyncio
import base64
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from mcp import Client
from mcp.types import ImageContent, TextContent

from culm import cli
from culm.backends.bambu.session import PrinterState
from culm.backends.bambu.slicer import StudioSlicer
from culm.backends.base import DEFAULT_TIMEOUT_S
from culm.errors import PrinterError
from culm.mcp_server import build
from fakes import FakeSession, FakeTarget, toml_string

FRAME = b"\xff\xd8 a camera frame"
# The cap the server's docstring and its record name.
MOST_ONE_CALL_WAITS_S = 300.0


@pytest.fixture
def common(tmp_path: Path) -> list[str]:
    """
    Options that point every command at a config for a printer that does not exist.
    """
    (tmp_path / "access_code").write_text("12345678\n", encoding="utf-8")
    config = tmp_path / "config.toml"
    config.write_text(
        f'host = "printer.test"\naccess_code_file = {toml_string(tmp_path / "access_code")}\n'
        f"[slicer]\nstudio_app = {toml_string(tmp_path / 'No Studio.app')}\n",
        encoding="utf-8",
    )
    return [f"--config={config}"]


@pytest.fixture
def target(idle_h2s: PrinterState, monkeypatch: pytest.MonkeyPatch) -> FakeTarget:
    """
    Fakes that the commands get in place of connections to a printer.
    """
    idle_h2s.status["ipcam"] = {"rtsp_url": "rtsps://printer.test:322/streaming/live/1"}
    fake = FakeTarget(FakeSession(idle_h2s, {"result": "SUCCESS", "err_code": 0}))
    monkeypatch.setattr(cli, "open_printer", lambda *_settings: fake.printer)
    return fake


def _run(common: list[str], body: Callable[[Client], Awaitable[None]]) -> None:
    async def main() -> None:
        async with Client(build(common)) as client:
            await body(client)

    asyncio.run(main())


def _text(block: object) -> str:
    assert isinstance(block, TextContent)
    return block.text


def _image(block: object) -> ImageContent:
    assert isinstance(block, ImageContent)
    return block


async def _ok(client: Client, tool: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    result = await client.call_tool(tool, args or {})
    assert not result.is_error, result.content
    assert result.structured_content is not None
    return result.structured_content


def test_tools_that_act_on_the_printer_are_marked(common: list[str]) -> None:
    async def body(client: Client) -> None:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        for name in ("print_file", "stop_job", "delete_file"):
            hints = tools[name].annotations
            assert hints is not None
            assert hints.destructive_hint is True
        for name in ("printer_status", "check_file"):
            hints = tools[name].annotations
            assert hints is not None
            assert hints.read_only_hint is True
        # No default: a caller has to state whether the user approved.
        assert "user_approved" in tools["print_file"].input_schema["required"]

    _run(common, body)


def test_print_file_without_approval_uploads_and_starts_nothing(
    common: list[str], target: FakeTarget, sliced_file: Callable[..., Path]
) -> None:
    async def body(client: Client) -> None:
        arguments = {"file": str(sliced_file()), "user_approved": False}
        result = await _ok(client, "print_file", arguments)
        assert (result["ok"], result["started"], result["approval_missing"]) == (False, False, True)
        assert target.fake_storage.uploaded == []
        assert target.fake_session.sent == []

    _run(common, body)


def test_print_file_with_approval_uploads_and_starts(
    common: list[str], target: FakeTarget, sliced_file: Callable[..., Path]
) -> None:
    file = sliced_file()

    async def body(client: Client) -> None:
        result = await _ok(client, "print_file", {"file": str(file), "user_approved": True})
        assert result["ok"] is True
        assert result["started"] is True
        assert target.fake_storage.uploaded == [(file, "cube.gcode.3mf")]
        assert [(section, name) for section, name, _ in target.fake_session.sent] == [
            ("print", "project_file")
        ]

    _run(common, body)


def test_the_filament_a_bambu_printer_reports_goes_before_what_the_user_says(
    common: list[str], target: FakeTarget, sliced_file: Callable[..., Path]
) -> None:
    file = str(sliced_file())

    async def body(client: Client) -> None:
        reported = await _ok(client, "check_file", {"file": file})
        [spool] = reported["filaments"]
        assert (reported["ok"], spool["source"], spool["material"]) == (True, "printer", "PLA")
        assert (await _ok(client, "printer_status"))["filaments"] == [spool]
        arguments = {"file": file, "user_approved": True, "loaded_filament": "PETG"}
        contradicted = await _ok(client, "print_file", arguments)
        assert (contradicted["started"], contradicted["problems"]) == (
            False,
            ["the user says PETG is loaded, the external spool is PLA"],
        )
        assert target.fake_storage.uploaded == []

    _run(common, body)


def test_a_health_notice_is_a_warning_and_keeps_no_file_from_printing(
    common: list[str], target: FakeTarget, sliced_file: Callable[..., Path]
) -> None:
    target.fake_session.state.status["hms"] = [{"attr": 0x05000200, "code": 0x0003000A}]

    async def body(client: Client) -> None:
        checked = await _ok(client, "check_file", {"file": str(sliced_file())})
        assert (checked["ok"], checked["problems"]) == (True, [])
        assert checked["warnings"] == ["the printer reports the health notice 050002000003000A"]
        status = await _ok(client, "printer_status")
        assert (status["health"], status["health_notices"]) == ([], ["050002000003000A"])

    _run(common, body)


def test_printer_status_summarizes_and_leaves_the_serial_out(
    common: list[str], target: FakeTarget
) -> None:
    target.fake_session.state.status["upgrade_state"] = {"sn": target.fake_session.serial}

    async def body(client: Client) -> None:
        status = await _ok(client, "printer_status", {"report": True})
        assert status["idle"] is True
        assert (status["backend"], status["state"]) == ("bambu", "finished")
        assert status["firmware"] == "01.02.00.00"
        assert status["external_spool"] == {"type": "PLA", "color": "161616FF"}
        assert status["report"]["upgrade_state"] == {"sn": "<serial>"}
        assert target.fake_session.serial not in json.dumps(status)
        assert "report" not in await _ok(client, "printer_status")

    _run(common, body)


def test_snapshot_returns_the_frame_as_an_image(
    common: list[str], target: FakeTarget, tmp_path: Path
) -> None:
    target.fake_camera.frame = FRAME

    async def body(client: Client) -> None:
        result = await client.call_tool("snapshot", {})
        [block] = result.content
        assert _image(block).mime_type == "image/jpeg"
        assert base64.b64decode(_image(block).data) == FRAME

        saved = tmp_path / "bed.png"
        result = await client.call_tool("snapshot", {"output": str(saved)})
        note, block = result.content
        assert str(saved) in _text(note)
        assert _image(block).mime_type == "image/png"
        assert saved.read_bytes() == FRAME

    _run(common, body)


def test_wait_job_and_delete_file_reach_the_printer(common: list[str], target: FakeTarget) -> None:
    async def body(client: Client) -> None:
        waited = await _ok(client, "wait_job", {"timeout_s": 5})
        assert (waited["ok"], waited["state"], waited["timed_out"]) == (True, "finished", False)
        # A name that looks like an option is still taken as the name.
        await _ok(client, "delete_file", {"name": "--json.gcode.3mf"})
        assert target.fake_storage.deleted == ["--json.gcode.3mf"]

    _run(common, body)


def test_the_job_controls_send_the_printers_commands(common: list[str], target: FakeTarget) -> None:
    async def body(client: Client) -> None:
        for tool in ("pause_job", "resume_job", "stop_job"):
            result = await _ok(client, tool)
            assert (result["ok"], result["reply"]) == (True, {"result": "SUCCESS", "err_code": 0})
        assert target.fake_session.sent == [
            ("print", "pause", {"param": ""}),
            ("print", "resume", {"param": ""}),
            ("print", "stop", {"param": ""}),
        ]

    _run(common, body)


def test_slice_model_gives_bambu_studio_no_longer_than_one_call_waits(
    common: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    allowed: list[float] = []

    def slice_model(_slicer: object, _model: Path, _output: Path, timeout_s: float) -> None:
        allowed.append(timeout_s)
        raise PrinterError("Bambu Studio did not finish")

    monkeypatch.setattr(StudioSlicer, "slice", slice_model)

    async def body(client: Client) -> None:
        result = await client.call_tool("slice_model", {"model": str(tmp_path / "cube.stl")})
        assert result.is_error

    _run(common, body)
    assert allowed == [MOST_ONE_CALL_WAITS_S]


def test_antigravity_allows_a_call_longer_than_the_longest_wait() -> None:
    plugin = Path(__file__).parents[1] / "mcp_config.json"
    entry = json.loads(plugin.read_text(encoding="utf-8"))["mcpServers"]["culm"]
    # Connecting to the printer comes on top of the wait.
    assert entry["timeoutSeconds"] >= MOST_ONE_CALL_WAITS_S + 2 * DEFAULT_TIMEOUT_S


def test_a_command_that_cannot_run_is_a_tool_error(common: list[str]) -> None:
    async def body(client: Client) -> None:
        result = await client.call_tool("list_presets", {"kind": "machine"})
        assert result.is_error
        assert "cannot read the preset index" in _text(result.content[0])
        result = await client.call_tool("check_file", {"file": "cube.gcode.3mf"})
        assert result.is_error
        assert "not an absolute path" in _text(result.content[0])

    _run(common, body)
