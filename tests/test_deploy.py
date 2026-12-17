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
# Logs each call. A build fails when the test asks for that.
FAKE_DOCKER = """#!/usr/bin/env bash
echo "$*" >> "${HOME}/docker.log"
if [[ "$1" == build && -n "${BUILD_FAILS:-}" ]]; then
    echo "build failed" >&2
    exit 1
fi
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
    for name, text in (("ssh", FAKE_SSH), ("scp", FAKE_SCP), ("docker", FAKE_DOCKER)):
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
    assert (deployed.host, deployed.watcher.photo) == ("printer.test", False)
    assert deployed.watcher.ntfy_server == "https://ntfy.home.test"
    assert (watcher / "src" / "src" / "culm" / "watcher.py").is_file()
    assert not (watcher / "src" / "earlier").exists()
    calls = [line.split()[0] for line in (host / "docker.log").read_text("utf-8").splitlines()]
    assert calls[:3] == ["build", "rm", "run"]


def test_a_deploy_whose_build_fails_leaves_the_running_watcher_as_it_was(
    host: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BUILD_FAILS", "1")
    done = _deploy()
    assert done.returncode != 0
    watcher = host / "culm-watcher"
    for name in ("src", "config"):
        assert [path.name for path in (watcher / name).iterdir()] == ["earlier"]
    assert (host / "docker.log").read_text("utf-8").split()[0] == "build"
    assert len((host / "docker.log").read_text("utf-8").splitlines()) == 1
