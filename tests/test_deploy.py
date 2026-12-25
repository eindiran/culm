"""
Tests for scripts/deploy-watcher.sh, run whole with ssh, scp and docker replaced by
stand-ins that act on a directory in place of the Docker host.
"""

import os
import subprocess
from pathlib import Path

import pytest

from culm.config import load_config

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "deploy-watcher.sh"

# Runs the remote command here, with the host's home directory as HOME.
FAKE_SSH = """#!/usr/bin/env bash
shift
cd "${HOME}" && exec bash -c "$*"
"""
# Written for the bash 3.2 of macOS, like the script.
FAKE_SCP = """#!/usr/bin/env bash
[[ "$1" == -q ]] && shift
target="${!#}"
cp "${@:1:$(($# - 1))}" "${HOME}/${target#*:}"
"""
# Logs each call. BREAKS names the step that fails: the build, the trial run of the new
# image, or the new container, which then does not stay up.
FAKE_DOCKER = """#!/usr/bin/env bash
echo "$*" >> "${HOME}/docker.log"
case "${BREAKS:-}:$1 $2" in
    build:build*|trial:"run --rm")
        echo "$1 failed" >&2
        exit 1
        ;;
    *:"inspect "*)
        if [[ "${BREAKS:-}" == container ]]; then echo "restarting 3"; else echo "running 0"; fi
        ;;
esac
"""
# The script's pause before it looks at the new container.
FAKE_SLEEP = """#!/usr/bin/env bash
"""

pytestmark = pytest.mark.skipif(
    not (REPO / ".venv" / "bin" / "python").exists(),
    reason="the script runs the checkout's own interpreter",
)


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """
    A home directory that serves as this machine's and as the Docker host's.

    It holds the printer's settings and a watcher that an earlier deploy left.
    """
    home = tmp_path / "home"
    settings = home / ".config" / "culm"
    settings.mkdir(parents=True)
    (settings / "access_code").write_text("12345678\n", encoding="utf-8")
    (settings / "printer.cer").write_text("certificates", encoding="utf-8")
    (settings / "ntfy_topic").write_text("topic\n", encoding="utf-8")
    (settings / "config.toml").write_text(
        f'host = "printer.test"\nca_file = "{settings / "printer.cer"}"\n'
        '[watcher]\nphoto = false\nntfy_server = "https://ntfy.home.test"\n',
        encoding="utf-8",
    )
    for name in ("src", "config"):
        (home / "culm-watcher" / name).mkdir(parents=True)
        (home / "culm-watcher" / name / "earlier").write_text("earlier", encoding="utf-8")
    tools = tmp_path / "bin"
    tools.mkdir()
    fakes = {"ssh": FAKE_SSH, "scp": FAKE_SCP, "docker": FAKE_DOCKER, "sleep": FAKE_SLEEP}
    for name, text in fakes.items():
        (tools / name).write_text(text, encoding="utf-8")
        (tools / name).chmod(0o755)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    return home


def _deploy() -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(SCRIPT), "user@host.test"], capture_output=True, text=True, check=False, timeout=60
    )


def test_a_deploy_puts_source_and_settings_in_place_and_starts_the_container(host: Path) -> None:
    done = _deploy()
    assert done.returncode == 0, done.stderr
    watcher = host / "culm-watcher"
    assert sorted(path.name for path in watcher.iterdir()) == ["config", "data", "src"]
    assert sorted(path.name for path in (watcher / "config").iterdir()) == [
        "access_code",
        "config.toml",
        "ntfy_topic",
        "printer.cer",
    ]
    assert (watcher / "config").stat().st_mode & 0o777 == 0o700
    deployed = load_config(watcher / "config" / "config.toml")
    assert (deployed.entry().host, deployed.watcher.photo) == ("printer.test", False)
    assert deployed.watcher.ntfy_server == "https://ntfy.home.test"
    assert (watcher / "src" / "src" / "culm" / "watcher.py").is_file()
    assert not (watcher / "src" / "earlier").exists()
    assert _docker_calls(host)[:7] == ["build", "run --rm", "stop", "rm", "tag", "run -d", "images"]
    assert "--log-opt max-size=10m" in (host / "docker.log").read_text("utf-8")


def _docker_calls(host: Path) -> list[str]:
    """
    The docker commands the script ran, each with the first option that tells runs apart.
    """
    calls = []
    for line in (host / "docker.log").read_text("utf-8").splitlines():
        command, first, *_ = [*line.split(), ""]
        calls.append(f"{command} {first}" if command == "run" else command)
    return calls


@pytest.mark.parametrize(
    ("breaks", "ran"), [("build", ["build"]), ("trial", ["build", "run --rm"])]
)
def test_a_deploy_that_fails_before_the_swap_leaves_the_running_watcher_as_it_was(
    host: Path, monkeypatch: pytest.MonkeyPatch, breaks: str, ran: list[str]
) -> None:
    monkeypatch.setenv("BREAKS", breaks)
    done = _deploy()
    assert done.returncode != 0
    watcher = host / "culm-watcher"
    for name in ("src", "config"):
        assert [path.name for path in (watcher / name).iterdir()] == ["earlier"]
    assert _docker_calls(host) == ran


def test_a_deploy_whose_container_does_not_stay_up_fails_with_its_log(
    host: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BREAKS", "container")
    done = _deploy()
    assert done.returncode != 0
    assert "does not stay up (restarting 3)" in done.stderr
    assert _docker_calls(host)[-2:] == ["inspect", "logs"]
