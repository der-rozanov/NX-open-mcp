"""The agent panel: a small window in NX's own look, drawn by the panel itself.

NX has no themed common controls, so standard Windows controls look out of place in it.
The panel is one borderless window: everything is painted (``_draw``) and every clickable
place is a zone (``self.zones``) found again on a click. Colours are NX 2306's light theme.

- Minimize: a normal Windows minimize. Nothing of it stays in NX; the taskbar brings it
  back. A request card opens it by itself and minimizes it again after the answer.
- The X stops the agent (the bridge); NX and its parts stay open.
- Language: the engineer's choice (``panel.json`` in the state folder), else Windows'.

The host (``interactive.InteractiveHost``) only uses ``update``, ``show_parts``,
``show_grant``, ``selected_part``, ``wake``, ``alert``, ``close`` and ``hwnd``. No NX calls.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import uuid
from ctypes import wintypes as w
from typing import Any

from nx_mcp.host import panel_texts

# Commands (WM_COMMAND ids, also sent by a click on a zone).
ID_STOP, ID_DECLINE, ID_OPEN_LOG, ID_GRANT, ID_RUN_ONCE, ID_RUN_AUTO = 103, 104, 105, 106, 107, 108
ID_SHOW_PART, ID_AUTO, ID_ASK, ID_CHANGE_LOG, ID_MINIMIZE = 109, 111, 113, 114, 115
ID_MODES = {ID_AUTO: "auto", ID_ASK: "ask"}
ANSWERS = {ID_RUN_ONCE: "run_once", ID_RUN_AUTO: "run_auto", ID_DECLINE: "decline"}

# Panel window messages: the bridge's listening socket has a connection
# (WSAAsyncSelect), and "tick again now" (posted by the host itself).
WM_BRIDGE_ACCEPT = 0x8000 + 0x4E1
WM_HOST_WAKE = 0x8000 + 0x4E2
# "Repaint the panel now": the dialog watchdog posts it from its thread while a modal NX
# dialog holds the UI thread; NX's modal loop still dispatches it to the panel.
WM_HOST_ALERT = 0x8000 + 0x4E3


def _rgb(hex_color):
    """A Win32 COLORREF (0x00BBGGRR) from ``#RRGGBB``."""
    r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    return r | (g << 8) | (b << 16)


COLOURS = {
    name: _rgb(value)
    for name, value in {
        "nx": "#006487", "nx_hot": "#057AA3", "white": "#FFFFFF", "group": "#F1F1F1",
        "foot": "#F5F5F5", "line": "#DCDCDC", "border": "#AAAAAA", "text": "#1E1E1E",
        "muted": "#6E6E6E", "hot": "#CFE3EA", "card": "#FFF6DC", "waiting": "#FFB900",
        "ready": "#3C8C3C", "running": "#006487", "dialog": "#D96A12", "failed": "#B3261E",
    }.items()
}  # fmt: skip

# Sizes in pixels at 96 dpi.
WIDTH, STEPS_HEIGHT = 372, 92  # opening size
MIN_WIDTH, MIN_STEPS = 340, 50
TITLE, STATUS, GROUP, ROW, LINE, FOOT, EDGE = 28, 32, 26, 20, 18, 42, 5
PARTS_SHOWN = 3  # rows of "Parts in use" before it scrolls

LEFT, CENTER, RIGHT = 0, 1, 2  # DT_*
RECT = w.RECT


def system_language() -> str:
    """``ru`` on a Windows with a Russian interface, else ``en``."""
    try:
        russian = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x19
    except (AttributeError, OSError):
        russian = False
    return "ru" if russian else "en"


class _WNDCLASS(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("proc", ctypes.c_void_p), ("cls_extra", ctypes.c_int),
                ("wnd_extra", ctypes.c_int), ("instance", w.HINSTANCE), ("icon", w.HICON),
                ("cursor", w.HANDLE), ("background", w.HBRUSH), ("menu", w.LPCWSTR),
                ("name", w.LPCWSTR)]  # fmt: skip


class _PAINT(ctypes.Structure):
    _fields_ = [("dc", ctypes.c_void_p), ("erase", w.BOOL), ("rect", RECT), ("restore", w.BOOL),
                ("update", w.BOOL), ("reserved", ctypes.c_byte * 32)]  # fmt: skip


class _TRACK(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("flags", w.DWORD), ("hwnd", w.HWND), ("time", w.DWORD)]


def _libraries():
    """user32 and gdi32 with the prototypes used here (own instances: ctypes keeps
    prototypes per instance, so nothing else in NX's Python sees them)."""
    user = ctypes.WinDLL("user32", use_last_error=True)
    gdi = ctypes.WinDLL("gdi32")
    vp, i, u = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint
    for lib, name, result, args in (
        (user, "DefWindowProcW", ctypes.c_ssize_t, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]),
        (user, "CreateWindowExW", w.HWND, [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, i, i, i, i,
                                           w.HWND, w.HMENU, w.HINSTANCE, vp]),
        (user, "RegisterClassW", w.ATOM, [vp]),
        (user, "UnregisterClassW", w.BOOL, [w.LPCWSTR, w.HINSTANCE]),
        (user, "DestroyWindow", w.BOOL, [w.HWND]),
        (user, "SetWindowTextW", w.BOOL, [w.HWND, w.LPCWSTR]),
        (user, "ShowWindow", w.BOOL, [w.HWND, i]),
        (user, "IsIconic", w.BOOL, [w.HWND]),
        (user, "IsWindowVisible", w.BOOL, [w.HWND]),
        (user, "SetWindowPos", w.BOOL, [w.HWND, w.HWND, i, i, i, i, u]),
        (user, "GetWindowRect", w.BOOL, [w.HWND, vp]),
        (user, "GetClientRect", w.BOOL, [w.HWND, vp]),
        (user, "ScreenToClient", w.BOOL, [w.HWND, vp]),
        (user, "MonitorFromRect", vp, [vp, w.DWORD]),
        (user, "InvalidateRect", w.BOOL, [w.HWND, vp, w.BOOL]),
        (user, "UpdateWindow", w.BOOL, [w.HWND]),
        (user, "PostMessageW", w.BOOL, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]),
        (user, "SendMessageW", ctypes.c_ssize_t, [w.HWND, w.UINT, w.WPARAM, vp]),
        (user, "GetClassLongPtrW", vp, [w.HWND, i]),
        (user, "LoadCursorW", vp, [w.HINSTANCE, vp]),
        (user, "TrackMouseEvent", w.BOOL, [vp]),
        (user, "BeginPaint", vp, [w.HWND, vp]),
        (user, "EndPaint", w.BOOL, [w.HWND, vp]),
        (user, "FillRect", i, [vp, vp, vp]),
        (user, "FrameRect", i, [vp, vp, vp]),
        (user, "DrawTextW", i, [vp, w.LPCWSTR, i, vp, u]),
        (gdi, "CreateCompatibleDC", vp, [vp]),
        (gdi, "CreateCompatibleBitmap", vp, [vp, i, i]),
        (gdi, "SelectObject", vp, [vp, vp]),
        (gdi, "DeleteObject", w.BOOL, [vp]),
        (gdi, "DeleteDC", w.BOOL, [vp]),
        (gdi, "BitBlt", w.BOOL, [vp, i, i, i, i, vp, i, i, w.DWORD]),
        (gdi, "CreateSolidBrush", vp, [w.DWORD]),
        (gdi, "CreatePen", vp, [i, i, w.DWORD]),
        (gdi, "CreateFontW", vp, [i] * 5 + [w.DWORD] * 8 + [w.LPCWSTR]),
        (gdi, "SetTextColor", w.DWORD, [vp, w.DWORD]),
        (gdi, "SetBkMode", i, [vp, i]),
        (gdi, "MoveToEx", w.BOOL, [vp, i, i, vp]),
        (gdi, "LineTo", w.BOOL, [vp, i, i]),
        (gdi, "Ellipse", w.BOOL, [vp, i, i, i, i]),
        (gdi, "IntersectClipRect", i, [vp, i, i, i, i]),
        (gdi, "SaveDC", i, [vp]),
        (gdi, "RestoreDC", w.BOOL, [vp, i]),
    ):  # fmt: skip
        function = getattr(lib, name)
        function.restype, function.argtypes = result, args
    return user, gdi


class ControlPanel:
    # State a test may build a panel without a window from.
    hwnd = None
    lang = "en"
    shut: frozenset = frozenset()  # closed groups: mode, activity, parts
    zones: list = []
    view: dict[str, Any] = {}
    title = ""
    selected = None  # the part key selected in "Parts in use"
    hot = None  # the zone under the mouse
    raised = None  # how to put the panel away again after a request card: "min", "hide"
    _grant = None
    _drawn = None
    _card = None

    def __init__(self, host):
        self.host = host
        self.user, self.gdi = _libraries()
        self.scroll = {"activity": 0, "parts": 0}
        self.size = [WIDTH, STEPS_HEIGHT]  # window width, height of the activity list
        self.lang = system_language()
        at = self._load()
        self.scale = 1.0
        with contextlib.suppress(AttributeError):  # Windows 10 1607+
            self.scale = (self.user.GetDpiForSystem() or 96) / 96
        proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        self.proc = proc_type(self._message)  # kept: Windows calls it
        self._class = _WNDCLASS()
        self._class.style = 0x0008  # CS_DBLCLKS
        self._class.proc = ctypes.cast(self.proc, ctypes.c_void_p)
        self._class.cursor = self.user.LoadCursorW(None, 32512)
        self._class.name = "NxMcpPanel" + uuid.uuid4().hex  # the prefix finds it (startup)
        if not self.user.RegisterClassW(ctypes.byref(self._class)):
            raise ctypes.WinError(ctypes.get_last_error())
        px = self._px
        self.fonts = [
            self.gdi.CreateFontW(-px(12), 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
            for weight in (400, 600)
        ]
        # WS_POPUP | WS_VISIBLE | WS_SYSMENU | WS_MINIMIZEBOX; WS_EX_APPWINDOW: a taskbar
        # button, where a minimized panel goes (owned windows get none by default).
        self.hwnd = self.user.CreateWindowExW(
            0x40000, self._class.name, "NX", 0x900A0000, *at, px(WIDTH), px(300),
            host.main_hwnd, None, None, None,
        )  # fmt: skip
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        with contextlib.suppress(Exception):  # NX's own icon on the taskbar
            icon = self.user.GetClassLongPtrW(host.main_hwnd, -14)
            if icon:
                for kind in (0, 1):
                    self.user.SendMessageW(self.hwnd, 0x80, kind, icon)
        self.refresh()

    def _px(self, value):
        return round(value * self.scale)

    # -- remembered choices ------------------------------------------------------

    def _file(self):
        folder = getattr(self.host, "state_dir", None)
        return folder / "panel.json" if folder else None

    def _load(self):
        """Read language, closed groups, size and place; returns the window's place."""
        at = (60, 180)
        try:
            data = json.loads(self._file().read_text(encoding="utf-8"))
            if data.get("lang") in panel_texts.LANGUAGES:
                self.lang = data["lang"]
            self.shut = frozenset(data.get("shut") or ())
            width, steps = (int(v) for v in data["size"])
            self.size = [max(MIN_WIDTH, min(width, 900)), max(MIN_STEPS, min(steps, 900))]
            x, y = (int(v) for v in data["at"])
            title = RECT(x, y, x + 200, y + TITLE)
            if self.user.MonitorFromRect(ctypes.byref(title), 0):  # still on a screen
                at = (x, y)
        except Exception:  # nothing remembered yet, or unreadable: the defaults
            pass
        return at

    def _save(self):
        path = self._file()
        if path is None or self.user.IsIconic(self.hwnd):
            return
        rect = RECT()
        self.user.GetWindowRect(self.hwnd, ctypes.byref(rect))
        data = {"lang": self.lang, "shut": sorted(self.shut), "size": self.size,
                "at": [rect.left, rect.top]}  # fmt: skip
        with contextlib.suppress(OSError):
            path.write_text(json.dumps(data), encoding="utf-8")

    # -- what the host calls -------------------------------------------------------

    def update(self, _text=None, title=None, _mode=None, card=None):
        """Show the host's state now. ``card``: a request waits for an answer. The other
        texts are the host's English status; the panel says its own (``panel_texts``)."""
        if bool(card) != bool(self._card):
            self._card = card
            self._make_room_for_card(bool(card))
        self.refresh()
        # Paint only this panel before native work. Never pump arbitrary NX
        # messages here: that would permit reentrant modeling calls.
        self.user.UpdateWindow(self.hwnd)

    def _make_room_for_card(self, asked):
        if asked:
            if self.user.IsIconic(self.hwnd):
                self.raised = "min"
                self.user.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE: NX keeps the focus
            elif not self.user.IsWindowVisible(self.hwnd):
                self.raised = "hide"
                self.user.ShowWindow(self.hwnd, 8)  # SW_SHOWNA
        elif self.raised:
            self.user.ShowWindow(self.hwnd, 7 if self.raised == "min" else 0)
            self.raised = None  # SW_SHOWMINNOACTIVE, SW_HIDE

    def show_parts(self, _lines):
        self.refresh()

    def show_grant(self, grant):
        """The "Allow agent to change <part>" checkbox, or None to hide it."""
        if grant != self._grant:
            self._grant = grant
            self.refresh()

    def selected_part(self):
        """The part key selected in "Parts in use", the only part's, or None."""
        keys = [row[0] for row in self.view.get("parts", ())]
        if self.selected in keys:
            return self.selected
        return keys[0] if len(keys) == 1 else None

    def wake(self):
        """Ask for another tick as soon as NX dispatches messages again."""
        self.user.PostMessageW(self.hwnd, WM_HOST_WAKE, 0, 0)

    def alert(self):
        """Ask for a panel repaint (``WM_HOST_ALERT``) from any thread; never waits."""
        self.user.PostMessageW(self.hwnd, WM_HOST_ALERT, 0, 0)

    def close(self):
        self._save()
        self.user.DestroyWindow(self.hwnd)
        self.user.UnregisterClassW(self._class.name, None)
        for font in self.fonts:
            self.gdi.DeleteObject(font)

    def refresh(self):
        """Repaint when something the panel shows has changed."""
        say = panel_texts.UI[self.lang]
        title = say["title"] + (" DEV" if getattr(self.host, "dev", False) else "")
        if getattr(self.host, "instance", None) not in (None, "1"):
            title += f" · NX {self.host.instance}"  # several NX windows: which one this is
        try:
            view = panel_texts.view(self.host, self.lang)
        except AttributeError:  # the host is still being built
            view = {"status": ("ready", say["ready"]), "mode": "auto", "card": [], "note": "",
                    "steps": [], "parts": []}  # fmt: skip
        if title != self.title:
            self.title = title
            self.user.SetWindowTextW(self.hwnd, title)
        now = (title, repr(view), repr(self._grant), self.lang, self.shut, tuple(self.size),
               dict(self.scroll), self.selected)  # fmt: skip
        if now == self._drawn:
            return
        self._drawn, self.view = now, view
        self._fit()
        self.user.InvalidateRect(self.hwnd, None, False)

    # -- layout --------------------------------------------------------------------

    def _parts_height(self):
        rows = max(1, min(PARTS_SHOWN, len(self.view.get("parts", ()))))
        return rows * ROW + 2 + (ROW + 4 if self._grant else 0)

    def _heights(self):
        """The heights above and below the activity list, at 96 dpi."""
        card, note = self.view.get("card", ()), self.view.get("note")
        above = TITLE + STATUS + (len(card) * LINE + 14 if card else 0) + (LINE + 8 if note else 0)
        above += GROUP + (0 if "mode" in self.shut else ROW + 12) + GROUP
        below = GROUP + (0 if "parts" in self.shut else self._parts_height() + 14) + FOOT
        return above, below

    def _fit(self):
        """Give the window the size its content needs (never while it is minimized)."""
        if self.user.IsIconic(self.hwnd):
            return
        above, below = self._heights()
        steps = 0 if "activity" in self.shut else self.size[1] + 14
        size = self._px(self.size[0]), self._px(above + steps + below)
        rect = RECT()
        self.user.GetWindowRect(self.hwnd, ctypes.byref(rect))
        if size != (rect.right - rect.left, rect.bottom - rect.top):
            self.user.SetWindowPos(self.hwnd, None, 0, 0, *size, 0x16)  # NOMOVE|NOZORDER|NOACTIVATE

    def _resized(self, width, height):
        """The engineer dragged an edge: the activity list takes the height."""
        above, below = self._heights()
        self.size[0] = max(MIN_WIDTH, round(width / self.scale))
        if "activity" not in self.shut:
            self.size[1] = max(MIN_STEPS, round(height / self.scale) - above - below - 14)

    # -- painting ------------------------------------------------------------------

    def _fill(self, dc, box, colour, frame=False):
        brush = self.gdi.CreateSolidBrush(COLOURS[colour])
        rect = RECT(*(self._px(v) for v in box))
        (self.user.FrameRect if frame else self.user.FillRect)(dc, ctypes.byref(rect), brush)
        self.gdi.DeleteObject(brush)

    def _text(self, dc, text, box, colour="text", bold=False, align=LEFT):
        self.gdi.SelectObject(dc, self.fonts[1 if bold else 0])
        self.gdi.SetTextColor(dc, COLOURS[colour])
        rect = RECT(*(self._px(v) for v in box))
        # DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX | DT_END_ELLIPSIS
        self.user.DrawTextW(dc, text, -1, ctypes.byref(rect), align | 0x4 | 0x20 | 0x800 | 0x8000)

    def _lines(self, dc, points, colour, width=1):
        pen = self.gdi.CreatePen(0, max(1, self._px(width)), COLOURS[colour])
        old = self.gdi.SelectObject(dc, pen)
        self.gdi.MoveToEx(dc, *(self._px(v) for v in points[0]), None)
        for point in points[1:]:
            self.gdi.LineTo(dc, *(self._px(v) for v in point))
        self.gdi.SelectObject(dc, old)
        self.gdi.DeleteObject(pen)

    def _zone(self, box, action):
        """Make ``box`` clickable; whether the mouse is over it."""
        self.zones.append((tuple(self._px(v) for v in box), action))
        return self.hot == action

    def _draw(self, dc, width, height):
        say, view = panel_texts.UI[self.lang], self.view
        self.zones = []
        self.gdi.SetBkMode(dc, 1)  # TRANSPARENT
        self._fill(dc, (0, 0, width, height), "white")
        # Title bar: minimize and close.
        self._fill(dc, (0, 0, width, TITLE), "nx")
        self._text(dc, self.title, (11, 0, width - 70, TITLE), "white", bold=True)
        for left, ident in ((width - 65, ID_MINIMIZE), (width - 33, ID_STOP)):
            if self._zone((left, 1, left + 32, TITLE), ident):
                self._fill(dc, (left, 1, left + 32, TITLE), "nx_hot")
        x, y = width - 49, TITLE / 2
        self._lines(dc, [(x - 5, y + 3), (x + 5, y + 3)], "white")
        x = width - 17
        self._lines(dc, [(x - 5, y - 5), (x + 5, y + 5)], "white")
        self._lines(dc, [(x + 4, y - 5), (x - 6, y + 5)], "white")
        # Status and language.
        y = TITLE
        colour, status = view["status"]
        self._fill(dc, (11, y + 11, 21, y + 21), colour)
        self._text(dc, status, (29, y, width - 74, y + STATUS), bold=True)
        for left, lang in ((width - 66, "ru"), (width - 38, "en")):
            chosen = self.lang == lang
            self._zone((left, y + 4, left + 27, y + STATUS - 4), ("lang", lang))
            self._text(dc, lang.upper(), (left, y, left + 27, y + STATUS),
                       "nx" if chosen else "muted", chosen, CENTER)  # fmt: skip
        y += STATUS
        self._fill(dc, (0, y - 1, width, y), "line")
        if view["card"]:
            bottom = y + len(view["card"]) * LINE + 14
            self._fill(dc, (0, y, width, bottom), "card")
            self._fill(dc, (0, bottom - 1, width, bottom), "waiting")
            for i, line in enumerate(view["card"]):
                top = y + 6 + i * LINE
                self._text(dc, line, (11, top, width - 11, top + LINE), bold=i == 0)
            y = bottom
        if view["note"]:
            self._text(dc, view["note"], (11, y + 4, width - 11, y + 4 + LINE), "nx")
            y += LINE + 8
        y = self._group(dc, y, width, "mode")
        if "mode" not in self.shut:
            left = 11
            for ident, mode in ID_MODES.items():
                right = left + (150 if mode == "auto" else 160)
                self._zone((left, y + 4, right, y + ROW + 8), ident)
                self._radio(dc, left, y + 10, view["mode"] == mode)
                self._text(dc, say[mode], (left + 19, y + 4, right, y + ROW + 8))
                left = right
            y += ROW + 12
        y = self._group(dc, y, width, "activity")
        if "activity" not in self.shut:
            rows = [(None, clock, text, "failed" if bad else "text")
                    for clock, text, bad in view["steps"]]  # fmt: skip
            self._list(dc, "activity", rows, y + 7, self.size[1], width, say["no_steps"])
            y += self.size[1] + 14
        y = self._group(dc, y, width, "parts")
        if "parts" not in self.shut:
            tall = self._parts_height() - (ROW + 4 if self._grant else 0)
            rows = [(key, state, name, "text") for key, name, state in view["parts"]]
            self._list(dc, "parts", rows, y + 7, tall, width, say["no_parts"])
            if self._grant:
                top = y + 7 + tall + 4
                self._zone((11, top, width - 11, top + ROW), ID_GRANT)
                self._fill(dc, (11, top + 3, 24, top + 16), "border", frame=True)
                if self._grant["granted"]:
                    self._lines(dc, [(14, top + 9), (17, top + 12), (22, top + 5)], "nx", 2)
                self._text(dc, say["allow"].format(name=self._grant["name"]),
                           (30, top, width - 11, top + ROW))  # fmt: skip
            y += self._parts_height() + 14
        self._foot(dc, y, width, height)
        self._fill(dc, (0, 0, width, height), "nx", frame=True)

    def _foot(self, dc, y, width, height):
        say = panel_texts.UI[self.lang]
        self._fill(dc, (0, y, width, height), "foot")
        self._fill(dc, (0, y, width, y + 1), "line")
        buttons = (
            ((ID_RUN_ONCE, "once"), (ID_RUN_AUTO, "all"), (ID_DECLINE, "decline"))
            if self.view["card"]
            else ((ID_OPEN_LOG, "log"), (ID_SHOW_PART, "show"), (ID_CHANGE_LOG, "history"))
        )
        each = (width - 22 - 12) / 3
        for i, (ident, name) in enumerate(buttons):
            left = 11 + i * (each + 6)
            box = (left, y + 8, left + each, y + FOOT - 8)
            hot, main = self._zone(box, ident), ident == ID_RUN_ONCE
            self._fill(dc, box, ("nx_hot" if hot else "nx") if main else "hot" if hot else "white")
            self._fill(dc, box, "nx" if main or hot else "border", frame=True)
            self._text(dc, say[name], box, "white" if main else "text", main, CENTER)

    def _group(self, dc, y, width, name):
        """A group header like in NX dialogs; the y below it."""
        hot = self._zone((1, y, width - 1, y + GROUP), ("group", name))
        self._fill(dc, (0, y, width, y + GROUP), "hot" if hot else "group")
        self._fill(dc, (0, y + GROUP - 1, width, y + GROUP), "line")
        middle = y + GROUP / 2
        arrow = (
            [(13, middle - 4), (17, middle), (13, middle + 4)]
            if name in self.shut
            else [(11, middle - 2), (15, middle + 2), (19, middle - 2)]
        )
        self._lines(dc, arrow, "nx", 1.5)
        self._text(dc, panel_texts.UI[self.lang][name], (26, y, width - 11, y + GROUP), "nx", True)
        return y + GROUP

    def _radio(self, dc, x, y, checked):
        for size, colour in ((13, "nx" if checked else "border"), (11, "white")) + (
            ((5, "nx"),) if checked else ()
        ):
            brush = self.gdi.CreateSolidBrush(COLOURS[colour])
            pen = self.gdi.CreatePen(0, 1, COLOURS[colour])
            old = self.gdi.SelectObject(dc, brush), self.gdi.SelectObject(dc, pen)
            inset = (13 - size) / 2
            self.gdi.Ellipse(dc, *(self._px(v) for v in (
                x + inset, y + inset, x + inset + size, y + inset + size)))  # fmt: skip
            for handle in old:
                self.gdi.SelectObject(dc, handle)
            self.gdi.DeleteObject(brush)
            self.gdi.DeleteObject(pen)

    def _list(self, dc, name, rows, top, tall, width, empty):
        """A framed list: activity ``(None, clock, text)``, parts ``(key, state, file)``."""
        box = (11, top, width - 11, top + tall)
        self._zone(box, ("list", name))
        self._fill(dc, box, "border", frame=True)
        if not rows:
            self._text(dc, empty, (18, top + 1, width - 18, top + 1 + ROW), "muted")
            return
        most = max(0, len(rows) * ROW + 2 - tall)
        at = self.scroll[name] = max(0, min(self.scroll[name], most))
        saved = self.gdi.SaveDC(dc)
        self.gdi.IntersectClipRect(dc, *(self._px(v) for v in (12, top + 1, width - 12,
                                                               top + tall - 1)))  # fmt: skip
        right = width - (22 if most else 14)
        for i, (key, small, text, colour) in enumerate(rows):
            y = top + 1 + i * ROW - at
            if y + ROW < top or y > top + tall:
                continue
            if key is None:
                self._text(dc, small, (18, y, 54, y + ROW), "muted")
                self._text(dc, text, (56, y, right, y + ROW), colour)
                continue
            if key == self.selected:
                self._fill(dc, (12, y, width - 12, y + ROW), "hot")
            visible = max(y, top + 1), min(y + ROW, top + tall - 1)
            self._zone((12, visible[0], right, visible[1]), ("part", key))
            self._text(dc, text, (18, y, right - 84, y + ROW), colour)
            self._text(dc, small, (right - 80, y, right, y + ROW), "muted", align=RIGHT)
        self.gdi.RestoreDC(dc, saved)
        if most:
            thumb = max(14, tall * tall / (tall + most))
            y = top + 2 + (tall - 4 - thumb) * at / most
            self._fill(dc, (width - 18, y, width - 13, y + thumb), "border")

    def _paint(self, hwnd):
        paint = _PAINT()
        dc = self.user.BeginPaint(hwnd, ctypes.byref(paint))
        rect = RECT()
        self.user.GetClientRect(hwnd, ctypes.byref(rect))
        memory = self.gdi.CreateCompatibleDC(dc)
        bitmap = self.gdi.CreateCompatibleBitmap(dc, max(1, rect.right), max(1, rect.bottom))
        old = self.gdi.SelectObject(memory, bitmap)
        saved = self.gdi.SaveDC(memory)
        try:
            self._draw(memory, rect.right / self.scale, rect.bottom / self.scale)
            self.gdi.BitBlt(dc, 0, 0, rect.right, rect.bottom, memory, 0, 0, 0xCC0020)
        finally:
            self.gdi.RestoreDC(memory, saved)
            self.gdi.SelectObject(memory, old)
            self.gdi.DeleteObject(bitmap)
            self.gdi.DeleteDC(memory)
            self.user.EndPaint(hwnd, ctypes.byref(paint))

    # -- input -----------------------------------------------------------------------

    def _at(self, x, y):
        """The action of the topmost zone at a client point, or None."""
        for (left, top, right, bottom), action in reversed(self.zones):
            if left <= x < right and top <= y < bottom:
                return action
        return None

    def command(self, ident):
        """A button, mode or checkbox was clicked: ask the host (its next tick acts)."""
        host = self.host
        if ident in ID_MODES:
            host.requested_mode = ID_MODES[ident]
        elif ident in ANSWERS:
            host.answer_requested = ANSWERS[ident]
        elif ident == ID_OPEN_LOG:
            host.open_log_requested = True
        elif ident == ID_CHANGE_LOG:
            host.change_log_requested = self.selected_part() or ""
        elif ident == ID_GRANT:
            host.grant_toggle_requested = True
        elif ident == ID_SHOW_PART:
            key = self.selected_part()
            if key is not None:
                host.show_part_requested = key
        elif ident == ID_MINIMIZE:
            self.raised = None  # the engineer's own choice
            self.user.ShowWindow(self.hwnd, 6)  # SW_MINIMIZE
        elif ident == ID_STOP:
            host.stop_requested = True

    def click(self, x, y, double=False):
        action = self._at(x, y)
        if isinstance(action, int):
            self.command(action)
        elif action:
            kind, value = action
            if kind == "lang":
                self.lang = value
                self._save()
            elif kind == "group":
                self.shut = self.shut ^ {value}
                self._save()
            elif kind == "part":
                # A click on the selected line unselects it; a double click shows the part.
                self.selected = value if double or self.selected != value else None
                if double:
                    self.host.show_part_requested = value
            elif value == "parts":
                self.selected = None
        self.refresh()

    def _hit_test(self, lp):
        """Where the mouse is, for Windows: caption (drag), an edge (resize) or inside."""
        point = w.POINT(ctypes.c_short(lp & 0xFFFF).value, ctypes.c_short(lp >> 16 & 0xFFFF).value)
        self.user.ScreenToClient(self.hwnd, ctypes.byref(point))
        rect = RECT()
        self.user.GetClientRect(self.hwnd, ctypes.byref(rect))
        edge = self._px(EDGE)
        right = point.x >= rect.right - edge
        bottom = point.y >= rect.bottom - edge
        if right or bottom:
            return 17 if right and bottom else 11 if right else 15  # HTBOTTOMRIGHT, RIGHT, BOTTOM
        if point.y < self._px(TITLE) and self._at(point.x, point.y) is None:
            return 2  # HTCAPTION
        return 1  # HTCLIENT

    def _hover(self, action):
        if action != self.hot:
            self.hot = action
            self.user.InvalidateRect(self.hwnd, None, False)

    def _message(self, hwnd, msg, wp, lp):
        try:
            if self.hwnd is None:  # Windows still builds the window
                return self.user.DefWindowProcW(hwnd, msg, wp, lp)
            handled = self._handle(hwnd, msg, wp, lp)
            if handled is not None:
                return handled
        except BaseException as exc:
            self.host.last_error = str(exc)
        return self.user.DefWindowProcW(hwnd, msg, wp, lp)

    def _handle(self, hwnd, msg, wp, lp):
        if msg == WM_BRIDGE_ACCEPT:
            self.host.bridge_ready()
        elif msg == WM_HOST_WAKE:
            self.host.tick()
        elif msg == WM_HOST_ALERT:
            self.host.show_alert()
        elif msg == 0x0111:  # WM_COMMAND
            self.command(int(wp) & 0xFFFF)
        elif msg == 0x0010:  # WM_CLOSE: the X, Alt+F4, the taskbar
            self.host.stop_requested = True
        elif msg == 0x000F:  # WM_PAINT
            self._paint(hwnd)
        elif msg == 0x0014:  # WM_ERASEBKGND: _paint covers everything
            return 1
        elif msg == 0x0084:  # WM_NCHITTEST
            return self._hit_test(lp)
        elif msg in (0x0201, 0x0203):  # WM_LBUTTONDOWN, WM_LBUTTONDBLCLK
            self.click(lp & 0xFFFF, lp >> 16 & 0xFFFF, double=msg == 0x0203)
        elif msg == 0x0200:  # WM_MOUSEMOVE
            track = _TRACK(ctypes.sizeof(_TRACK), 2, hwnd, 0)  # TME_LEAVE
            self.user.TrackMouseEvent(ctypes.byref(track))
            self._hover(self._at(lp & 0xFFFF, lp >> 16 & 0xFFFF))
        elif msg == 0x02A3:  # WM_MOUSELEAVE
            self._hover(None)
        elif msg == 0x020A:  # WM_MOUSEWHEEL: the list under the mouse
            hot = self.hot
            if isinstance(hot, tuple) and hot[0] in ("list", "part"):
                name = "parts" if hot[0] == "part" else hot[1]
                self.scroll[name] -= ctypes.c_short(int(wp) >> 16 & 0xFFFF).value // 120 * ROW * 2
                self.scroll[name] = max(0, self.scroll[name])
                self.refresh()
        elif msg == 0x0214:  # WM_SIZING: an edge is dragged
            rect = ctypes.cast(lp, ctypes.POINTER(RECT)).contents
            self._resized(rect.right - rect.left, rect.bottom - rect.top)
            above, below = self._heights()
            steps = 0 if "activity" in self.shut else self.size[1] + 14
            rect.right = rect.left + self._px(self.size[0])
            rect.bottom = rect.top + self._px(above + steps + below)
            self.user.InvalidateRect(self.hwnd, None, False)
            return 1
        elif msg == 0x0232:  # WM_EXITSIZEMOVE
            self._save()
        elif msg == 0x0005 and wp != 1:  # WM_SIZE, not minimized
            self._drawn = None  # it may have changed while minimized
            self.refresh()
        else:
            return None
        return 0
