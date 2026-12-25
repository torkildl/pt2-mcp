import os
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class Tracker:
    """Launches the tracker in a private directory and HOME. Every process it starts is killed at teardown."""

    def __init__(self, cwd: pathlib.Path):
        self.cwd = cwd
        self.procs: list[subprocess.Popen] = []
        (cwd / "home").mkdir()
        shutil.copy(ROOT / "release/other/protracker.ini", cwd)

    def start(self, *args: str, variant: str = "asan", **env: str) -> subprocess.Popen:
        exe = ROOT / "build" / variant / "bin/pt2-clone"
        if not exe.exists():
            pytest.fail(f"{exe} missing: run scripts/build.sh {variant}")
        full = dict(os.environ, HOME=str(self.cwd / "home"), SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy")
        full.pop("WAYLAND_DISPLAY", None)
        full.update(env)
        return self.spawn([str(exe), *args], env=full, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def spawn(self, cmd: list[str], **kwargs) -> subprocess.Popen:
        proc = subprocess.Popen(cmd, cwd=self.cwd, **kwargs)
        self.procs.append(proc)
        return proc


@pytest.fixture
def tracker(tmp_path):
    instance = Tracker(tmp_path)
    yield instance
    for proc in reversed(instance.procs):
        if proc.poll() is None:
            proc.kill()
        proc.communicate(timeout=10)
