import contextlib
import os
import pathlib
import shutil
import signal
import subprocess
import tempfile
import time

import pytest
from apiclient import Api
from xinput import Keyboard

ROOT = pathlib.Path(__file__).resolve().parent.parent

# A shell that starts the tests in the background lets them, and so the tracker, ignore this signal.
signal.signal(signal.SIGINT, signal.default_int_handler)
SANITIZER_MARKS = (b"ERROR: AddressSanitizer", b"runtime error:")


def assert_clean(output: bytes) -> None:
    assert not any(mark in output for mark in SANITIZER_MARKS), output.decode(errors="replace")[:4000]


class Tracker:
    """Launches the tracker in a private directory and HOME. Every process it starts is killed at teardown."""

    def __init__(self, cwd: pathlib.Path):
        self.cwd = cwd
        self.procs: list[subprocess.Popen] = []
        self.apis: list[Api] = []
        self.runtime = pathlib.Path(tempfile.mkdtemp(prefix="pt2mcp"))  # short: socket paths are limited to 107 characters
        self.log = cwd / "tracker.log"
        self.proc: subprocess.Popen | None = None
        self.display: str | None = None
        self.keys: Keyboard | None = None
        (cwd / "home").mkdir()
        (cwd / "files").mkdir()
        self.files = cwd / "files"
        shutil.copy(ROOT / "release/other/protracker.ini", cwd)

    def environment(self, **env: str) -> dict[str, str]:
        full = dict(os.environ, HOME=str(self.cwd / "home"), XDG_RUNTIME_DIR=str(self.runtime),
                    SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy")
        for name in ("WAYLAND_DISPLAY", "PT2_MCP", "PT2_MCP_ROOTS", "PT2_MCP_SOCKET"):
            full.pop(name, None)
        full.update(env)
        return full

    def start(self, *args: str, variant: str = "asan", **env: str) -> subprocess.Popen:
        exe = ROOT / "build" / variant / "bin/pt2-clone"
        if not exe.exists():
            pytest.fail(f"{exe} missing: run scripts/build.sh {variant}")
        return self.spawn([str(exe), *args], env=self.environment(**env), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def spawn(self, cmd: list[str], **kwargs) -> subprocess.Popen:
        # its own process group, because SDL shows error boxes from a forked child
        proc = subprocess.Popen(cmd, cwd=self.cwd, start_new_session=True, **kwargs)
        self.procs.append(proc)
        return proc

    # --- with the API enabled ---

    def start_api(self, *args: str, variant: str = "asan", **env: str) -> Api:
        """Start with PT2_MCP=1 and return a connected client. Output goes to self.log."""
        env = {"PT2_MCP": "1", "PT2_MCP_ROOTS": str(self.files), **env}
        with self.log.open("ab") as log:
            self.proc = self.spawn([str(ROOT / "build" / variant / "bin/pt2-clone"), *args], env=self.environment(**env),
                                   stdout=log, stderr=log)
        return self.connect()

    @property
    def socket_path(self) -> pathlib.Path:
        return self.runtime / "pt2-mcp" / f"{self.proc.pid}.sock"

    def connect(self) -> Api:
        deadline = time.monotonic() + 15
        while True:
            try:
                api = Api(self.socket_path)
                self.apis.append(api)
                return api
            except OSError:
                assert self.proc.poll() is None, "tracker died:\n" + self.log.read_text(errors="replace")[:4000]
                assert time.monotonic() < deadline, "no socket"
                time.sleep(0.05)

    def start_display(self) -> str:
        xvfb = shutil.which("Xvfb") or str(ROOT / ".deps/prefix/usr/bin/Xvfb")
        if not os.path.exists(xvfb):
            pytest.skip("needs Xvfb (scripts/bootstrap-deps.sh)")
        read_fd, write_fd = os.pipe()
        self.spawn([xvfb, "-displayfd", str(write_fd), "-noreset", "-screen", "0", "1024x800x24"], pass_fds=[write_fd],
                   stderr=subprocess.DEVNULL)
        os.close(write_fd)
        with os.fdopen(read_fd) as pipe:
            self.display = ":" + pipe.readline().strip()
        return self.display

    def start_gui(self, *args: str, variant: str = "asan", **env: str) -> Api:
        """As start_api, but with a real window on a virtual display and a keyboard in self.keys."""
        display = self.start_display()
        api = self.start_api(*args, variant=variant, SDL_VIDEODRIVER="x11", DISPLAY=display, **env)
        api("ping")  # the main loop runs: it can be connected to a little earlier
        self.keys = Keyboard(display)
        self.keys.focus("ProTracker")
        for _ in range(5):  # one answer per frame at most, so the window has been drawn with the focus
            api("ping")
        return api

    def screenshot(self, area: str = "1024x800+0+0") -> bytes:
        return subprocess.run(["import", "-display", self.display, "-window", "root", "-crop", area, "rgb:-"], capture_output=True, check=True,
                              timeout=10).stdout

    def quit(self) -> None:
        """Quit as the window's close button does. Only works without unsaved changes."""
        self.proc.send_signal(signal.SIGINT)
        assert self.proc.wait(timeout=10) == 0

    def close(self) -> None:
        for api in self.apis:
            api.close()
        for proc in self.procs:  # all of them, before anything here can fail
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
        for proc in self.procs:
            proc.communicate(timeout=10)
        shutil.rmtree(self.runtime, ignore_errors=True)
        if self.log.exists():
            assert_clean(self.log.read_bytes())

    def assert_healthy(self) -> None:
        assert self.proc.poll() is None, "tracker died:\n" + self.log.read_text(errors="replace")[:4000]
        assert_clean(self.log.read_bytes())


@pytest.fixture
def tracker(tmp_path):
    instance = Tracker(tmp_path)
    yield instance
    instance.close()
