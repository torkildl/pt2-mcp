"""Real key presses and mouse clicks on an X display through the XTEST extension: stands in for the human in tests."""
import ctypes
import ctypes.util
import time


class Keyboard:
    def __init__(self, display: str):
        self.x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        self.xtst = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")
        self.x11.XOpenDisplay.restype = ctypes.c_void_p
        self.x11.XStringToKeysym.restype = ctypes.c_ulong
        self.display = ctypes.c_void_p(self.x11.XOpenDisplay(display.encode()))
        assert self.display.value, f"cannot open display {display}"

    def focus(self, needle: str) -> None:
        """No window manager runs in Xvfb, so focus the window whose title contains needle ourselves."""
        self.x11.XDefaultRootWindow.restype = ctypes.c_ulong
        root = ctypes.c_ulong(self.x11.XDefaultRootWindow(self.display))
        root_out, parent, children, count = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.POINTER(ctypes.c_ulong)(), ctypes.c_uint()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            self.x11.XQueryTree(self.display, root, ctypes.byref(root_out), ctypes.byref(parent), ctypes.byref(children),
                                ctypes.byref(count))
            for i in range(count.value):
                name = ctypes.c_char_p()
                window = ctypes.c_ulong(children[i])
                if self.x11.XFetchName(self.display, window, ctypes.byref(name)) and needle.encode() in (name.value or b""):
                    self.x11.XSetInputFocus(self.display, window, 1, ctypes.c_ulong(0))
                    self.x11.XSync(self.display, 0)
                    self.window = window
                    time.sleep(0.2)
                    return
            time.sleep(0.1)
        raise AssertionError(f"no window titled {needle!r}")

    def press(self, *names: str, hold: float = 0.05) -> None:
        """Press keys one after another, e.g. press("space", "q"). "Shift_L+a" holds the first."""
        for name in names:
            codes = [self.x11.XKeysymToKeycode(self.display, ctypes.c_ulong(self.x11.XStringToKeysym(part.encode())))
                     for part in name.split("+")]
            for code in codes:
                self.xtst.XTestFakeKeyEvent(self.display, code, 1, ctypes.c_ulong(0))
                self.x11.XFlush(self.display)
                time.sleep(hold)  # the tracker reads modifier keys once per frame
            for code in reversed(codes):
                self.xtst.XTestFakeKeyEvent(self.display, code, 0, ctypes.c_ulong(0))
            self.x11.XFlush(self.display)
            time.sleep(0.05)

    def click_in_tracker(self, x: int, y: int) -> None:
        """Click at a point given in the tracker's own 320 x 255 coordinates."""
        root, child = ctypes.c_ulong(), ctypes.c_ulong()
        left, top, width, height, border, depth = (ctypes.c_int(), ctypes.c_int(), ctypes.c_uint(), ctypes.c_uint(),
                                                   ctypes.c_uint(), ctypes.c_uint())
        self.x11.XGetGeometry(self.display, self.window, *map(ctypes.byref, (root, left, top, width, height, border, depth)))
        self.x11.XTranslateCoordinates(self.display, self.window, root, 0, 0, *map(ctypes.byref, (left, top, child)))
        self.xtst.XTestFakeMotionEvent(self.display, -1, left.value + (2 * x + 1) * width.value // 640,
                                       top.value + (2 * y + 1) * height.value // 510, ctypes.c_ulong(0))
        self.x11.XFlush(self.display)
        time.sleep(0.15)
        for down in (1, 0):
            self.xtst.XTestFakeButtonEvent(self.display, 1, down, ctypes.c_ulong(0))
            self.x11.XFlush(self.display)
            time.sleep(0.1)
