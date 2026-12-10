"""
Focus Lock 4 - keep only the websites and apps you choose, close everything else.
Windows only.  Setup:  python -m pip install customtkinter
Run:  python focus_lock_v4.py   (or rename to .pyw and double-click, no console window)
Ctrl + Alt + F (while the app is running) repeats your last session from anywhere.
"""
import ctypes
import ctypes.wintypes as wt
import json
import math
import os
import queue
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import webbrowser

import customtkinter as ctk

if os.name != "nt":
    sys.exit("Focus Lock only works on Windows.")

# ---------- Windows API ----------
user32, kernel32, dwmapi = ctypes.windll.user32, ctypes.windll.kernel32, ctypes.windll.dwmapi
user32.GetForegroundWindow.restype = wt.HWND
user32.GetParent.restype = wt.HWND
user32.GetParent.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
kernel32.CloseHandle.argtypes = [wt.HANDLE]
dwmapi.DwmSetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
WM_CLOSE, WM_HOTKEY, MINIMIZE = 0x0010, 0x0312, 6

# ---------- themes ----------
THEMES = {
    "Dusk":     dict(bg="#1A1528", card="#241D38", field="#2F2747", track="#3A3156", text="#F4EFFF",
                     muted="#A49BBF", a1="#FFB38A", a2="#B9A6FF", on="#1A1528", dark=True),
    "Ocean":    dict(bg="#0F1E2B", card="#16293A", field="#1E3549", track="#284459", text="#EAF6FF",
                     muted="#8FB0C6", a1="#7FE0D4", a2="#6FA8FF", on="#0F1E2B", dark=True),
    "Forest":   dict(bg="#142019", card="#1C2C22", field="#24382C", track="#2F4637", text="#EEF6EC",
                     muted="#9DB5A2", a1="#C8E6A0", a2="#7CC4A0", on="#142019", dark=True),
    "Midnight": dict(bg="#0E0F1A", card="#171A2B", field="#20243A", track="#2A2F4A", text="#ECEEFF",
                     muted="#8D92B5", a1="#8FA2FF", a2="#E3B6FF", on="#0E0F1A", dark=True),
    "Blush":    dict(bg="#F8EDEB", card="#FFF8F6", field="#F3E1DD", track="#EBCFCA", text="#4A3035",
                     muted="#9A7B80", a1="#E8A0A8", a2="#C9A7E8", on="#4A3035", dark=False),
    "Latte":    dict(bg="#F3ECE2", card="#FBF7F1", field="#ECE2D4", track="#E0D2BF", text="#3D3128",
                     muted="#8C7B6B", a1="#D9A273", a2="#A7B89A", on="#3D3128", dark=False),
}
ERROR = "#E5737D"
TITLE_FONT, FONT, NUM_FONT = "Georgia", "Segoe UI Variable Display", "Segoe UI Light"

BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe",
            "opera.exe", "opera_gx.exe", "vivaldi.exe"}
SHELL_OK = {"shellexperiencehost.exe", "startmenuexperiencehost.exe", "searchhost.exe",
            "searchapp.exe", "shellhost.exe", "textinputhost.exe", "lockapp.exe"}
APP_ALIASES = {"file explorer": "explorer", "vs code": "code", "vscode": "code",
               "word": "winword", "powerpoint": "powerpnt"}

SETTINGS_PATH = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")),
                             "FocusLock", "settings.json")


def load_settings():
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_settings(data):
    try:
        os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
        with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


# ---------- helpers ----------
def mix(c1, c2, t):
    t = max(0.0, min(1.0, t))
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def colorref(hex_color):
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return b << 16 | g << 8 | r


def window_info(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    title = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, title, n + 1)
    cls = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, cls, 256)
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe = ""
    handle = kernel32.OpenProcess(0x1000, False, pid.value)
    if handle:
        size, path = wt.DWORD(260), ctypes.create_unicode_buffer(260)
        if kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
            exe = os.path.basename(path.value).lower()
        kernel32.CloseHandle(handle)
    return title.value, exe, pid.value, cls.value


def parse_url(text):
    host = text.strip().lower().replace("https://", "").replace("http://", "").split("/")[0]
    if host.startswith("www."):
        host = host[4:]
    if "." not in host:
        host += ".com"
    return host.split(".")[0], "https://" + host


def clock(ts):
    return time.strftime("%I:%M %p", time.localtime(ts)).lstrip("0")


def nice_minutes(m):
    h, m = divmod(int(m), 60)
    return f"{h} h {m} min" if h and m else f"{h} h" if h else f"{m} min"


def hotkey_listener(events):
    """Ctrl + Alt + F from anywhere in Windows."""
    if not user32.RegisterHotKey(None, 1, 0x0001 | 0x0002 | 0x4000, ord("F")):
        events.put("hotkey_failed")
        return
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == WM_HOTKEY:
            events.put("hotkey")


# ---------- floating pieces ----------
class Toast(tk.Toplevel):
    """The 'Not now, back to work' popup, bottom-right."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.96)
        self.stripe = tk.Frame(self, width=5)
        self.stripe.pack(side="left", fill="y")
        self.body = tk.Frame(self, padx=18, pady=14)
        self.body.pack(side="left", fill="both")
        self.head = tk.Label(self.body, font=(FONT, 13, "bold"), anchor="w")
        self.head.pack(fill="x")
        self.sub = tk.Label(self.body, font=(FONT, 10), anchor="w", justify="left", wraplength=300)
        self.sub.pack(fill="x", pady=(2, 0))
        self.job = None

    def show(self, head, sub, ms=2600):
        t = self.app.t
        for w in (self, self.body):
            w.configure(bg=t["card"])
        self.stripe.configure(bg=t["a1"])
        self.head.configure(text=head, bg=t["card"], fg=t["text"])
        self.sub.configure(text=sub, bg=t["card"], fg=t["muted"])
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        self.geometry(f"+{self.winfo_screenwidth() - w - 24}+{self.winfo_screenheight() - h - 80}")
        self.deiconify()
        self.lift()
        if self.job:
            self.after_cancel(self.job)
        self.job = self.after(ms, self.withdraw)


class TopBar(tk.Toplevel):
    """Short glass bar pinned to the top of the screen during a session."""
    KEY, H = "#010203", 46

    def __init__(self, app):
        super().__init__(app, bg=self.KEY)
        self.app = app
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-transparentcolor", self.KEY)
        self.attributes("-alpha", 0.0)
        self.c = tk.Canvas(self, height=self.H, bg=self.KEY, highlightthickness=0)
        self.c.pack()
        self.c.bind("<ButtonPress-1>", self.press)
        self.c.bind("<B1-Motion>", self.drag)
        self.c.bind("<Double-Button-1>", lambda e: app.expand())
        self.bind("<Enter>", lambda e: self.visible and self.attributes("-alpha", 0.97))
        self.bind("<Leave>", lambda e: self.visible and self.attributes("-alpha", self.REST))
        self.grab, self.visible, self.placed, self.W = (0, 0), False, False, 400
        self.items, self.buttons = [], []
        self.num = tkfont.Font(family=NUM_FONT, size=15)
        self.small = tkfont.Font(family=FONT, size=10)

    REST = 0.84

    def press(self, e):
        self.grab = (e.x, e.y)

    def drag(self, e):
        self.geometry(f"+{self.winfo_x() + e.x - self.grab[0]}+{self.winfo_y() + e.y - self.grab[1]}")

    def setup_session(self, items):
        """items: list of (label, action). Works out the layout once per session."""
        self.items = items[:3]
        self.more = len(items) - len(self.items)
        x = 46 + self.num.measure("0:00:00") + 18
        self.buttons = []
        for i, (label, action) in enumerate(self.items):
            text = label if len(label) <= 12 else label[:11] + "…"
            w = self.small.measure(text) + 26
            self.buttons.append((x, x + w, text, action, f"chip{i}"))
            x += w + 6
        if self.more:
            x += self.small.measure(f"+{self.more}") + 8
        x += 10
        self.counter_x = x
        x += self.small.measure("🛡 999") + 14
        self.plus_x = x
        x += 40
        self.open_x = x
        self.W = x + 40
        self.c.configure(width=self.W)
        for i, (_, _, _, action, tag) in enumerate(self.buttons):
            self.c.tag_bind(tag, "<Button-1>", lambda e, a=action: a())
        self.c.tag_bind("plus", "<Button-1>", lambda e: self.app.add_time(5))
        self.c.tag_bind("open", "<Button-1>", lambda e: self.app.expand())
        self.placed = False

    @staticmethod
    def capsule(c, x1, y1, x2, y2, fill, tag=None):
        d = y2 - y1
        kw = dict(fill=fill, outline=fill, tags=tag)
        c.create_oval(x1, y1, x1 + d, y2, **kw)
        c.create_oval(x2 - d, y1, x2, y2, **kw)
        c.create_rectangle(x1 + d / 2, y1, x2 - d / 2, y2, **kw)

    def draw(self, left, frac):
        t, c, W, H = self.app.t, self.c, self.W, self.H
        c.delete("all")
        final = 0 < left <= 60
        pulse = 0.5 + 0.5 * math.sin(time.time() * 2 * math.pi)
        edge = mix(t["track"], t["a1"], 0.4 + 0.5 * pulse) if final else t["track"]
        self.capsule(c, 0, 0, W, H, edge)
        self.capsule(c, 1.5, 1.5, W - 1.5, H - 1.5, t["card"])
        # thin progress line along the bottom
        c.create_line(24, H - 5, W - 24, H - 5, fill=t["field"], width=2)
        c.create_line(24, H - 5, 24 + (W - 48) * frac, H - 5, fill=t["a1"], width=2)
        # mini ring + time
        cx, cy, r = 24, H / 2 - 1, 11
        c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=t["track"], width=4)
        if frac > 0:
            c.create_arc(cx - r, cy - r, cx + r, cy + r, start=90, extent=-359.9 * frac,
                         style="arc", outline=t["a1"], width=4)
        secs = int(math.ceil(left))
        h, rem = divmod(secs, 3600)
        m, s = divmod(rem, 60)
        text = f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
        c.create_text(46, cy, text=text, anchor="w", font=self.num,
                      fill=t["a1"] if final else t["text"])
        # quick-open chips for the allowed sites and apps
        for x1, x2, label, _, tag in self.buttons:
            self.capsule(c, x1, cy - 12, x2, cy + 12, t["field"], tag)
            c.create_text((x1 + x2) / 2, cy, text=label, font=self.small, fill=t["text"], tags=tag)
        if self.more:
            c.create_text(self.buttons[-1][1] + 6, cy, text=f"+{self.more}", anchor="w",
                          font=self.small, fill=t["muted"])
        # blocked counter, +5 min, open full window
        c.create_text(self.counter_x, cy, text=f"🛡 {self.app.blocked}", anchor="w",
                      font=self.small, fill=t["muted"])
        self.capsule(c, self.plus_x, cy - 12, self.plus_x + 34, cy + 12, t["field"], "plus")
        c.create_text(self.plus_x + 17, cy, text="+5", font=self.small, fill=t["text"], tags="plus")
        self.capsule(c, self.open_x, cy - 12, self.open_x + 28, cy + 12, t["a1"], "open")
        c.create_text(self.open_x + 14, cy, text="⤢", font=(FONT, 11, "bold"), fill=t["on"], tags="open")
        for tag in ["plus", "open"] + [b[4] for b in self.buttons]:
            c.tag_bind(tag, "<Enter>", lambda e: c.configure(cursor="hand2"))
            c.tag_bind(tag, "<Leave>", lambda e: c.configure(cursor=""))

    def show(self):
        if not self.placed:
            self.geometry(f"{self.W}x{self.H}+{(self.winfo_screenwidth() - self.W) // 2}+10")
            self.placed = True
        self.visible = True
        self.attributes("-alpha", 0.0)
        self.deiconify()
        self.lift()
        self.app.fade(self, 0.0, self.REST)

    def hide(self):
        if self.visible:
            self.visible = False
            self.app.fade(self, self.REST, 0.0, done=self.withdraw)


class TagInput(ctk.CTkFrame):
    """Type, press Enter, it becomes a removable chip."""

    def __init__(self, master, t, placeholder, items):
        super().__init__(master, fg_color="transparent")
        self.t, self.items = t, list(items)
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x")
        self.entry = ctk.CTkEntry(row, placeholder_text=placeholder, height=40, corner_radius=14,
                                  fg_color=t["field"], border_width=0, text_color=t["text"],
                                  placeholder_text_color=t["muted"], font=(FONT, 13))
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", lambda e: self.add())
        ctk.CTkButton(row, text="Add", width=58, height=40, corner_radius=14, fg_color=t["track"],
                      hover_color=t["a2"], text_color=t["text"], font=(FONT, 13),
                      command=self.add).pack(side="left", padx=(8, 0))
        self.chips = ctk.CTkFrame(self, fg_color="transparent")
        self.chips.pack(fill="x")
        self.render()

    def add(self):
        for part in self.entry.get().split(","):
            v = part.strip()
            if v and v.lower() not in (x.lower() for x in self.items):
                self.items.append(v)
        self.entry.delete(0, "end")
        self.render()

    def set_items(self, items):
        self.items = list(items)
        self.render()

    def remove(self, v):
        self.items.remove(v)
        self.render()

    def render(self):
        for w in self.chips.winfo_children():
            w.destroy()
        for i, v in enumerate(self.items):
            label = v if len(v) <= 16 else v[:15] + "…"
            ctk.CTkButton(self.chips, text=f"{label}  ✕", width=40, height=30, corner_radius=15,
                          fg_color=self.t["field"], hover_color=self.t["track"],
                          text_color=self.t["text"], font=(FONT, 12),
                          command=lambda v=v: self.remove(v)
                          ).grid(row=i // 3, column=i % 3, padx=(0, 6), pady=(8, 0), sticky="w")

    def get(self):
        self.add()
        return list(self.items)


# ---------- the app ----------
class FocusLock(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.settings = load_settings()
        last = self.settings.get("last", {})
        name = self.settings.get("theme", "Dusk")
        self.theme_name = name if name in THEMES else "Dusk"
        self.t = THEMES[self.theme_name]
        self.glass = self.settings.get("glass", True)
        self.hours = tk.IntVar(value=last.get("hours", 0))
        self.minutes = tk.IntVar(value=last.get("minutes", 45))
        self.keep_sites, self.keep_apps = last.get("sites", []), last.get("apps", [])
        self.keep_strict = bool(last.get("strict", False))

        self.title("Focus Lock")
        self.geometry("460x700")
        self.minsize(440, 560)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.running, self.total, self.strict_on = False, 0, False
        self.grace_until = self.last_redirect = 0
        self.recent, self.hits = {}, {}
        self.current, self.setup, self.focus_screen = None, None, None
        self.hotkey_ok = True

        self.toast, self.pill = Toast(self), TopBar(self)
        self.blocked = 0
        self.apply_theme(self.theme_name, first=True)
        self.events = queue.Queue()
        threading.Thread(target=hotkey_listener, args=(self.events,), daemon=True).start()
        self.after(150, self.poll_events)

    # ---------- looks ----------
    def main_alpha(self):
        return 0.93 if self.glass else 1.0

    def style_window(self):
        """Rounded corners and a title bar that matches the theme (Windows 11)."""
        try:
            hwnd = user32.GetParent(self.winfo_id())
            for attr, val in ((20, 1 if self.t["dark"] else 0), (33, 2),
                              (35, colorref(self.t["bg"])), (36, colorref(self.t["text"]))):
                v = ctypes.c_int(val)
                dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
        except Exception:
            pass
        self.attributes("-alpha", self.main_alpha())

    def apply_theme(self, name, first=False):
        if self.running:
            return
        if not first:
            self.keep_sites, self.keep_apps = self.sites.get(), self.apps.get()
            self.keep_strict = bool(self.strict.get())
        self.theme_name, self.t = name, THEMES[name]
        ctk.set_appearance_mode("dark" if self.t["dark"] else "light")
        self.configure(fg_color=self.t["bg"])
        for frame in (self.setup, self.focus_screen):
            if frame:
                frame.destroy()
        self.build_setup()
        self.build_focus()
        self.current = None
        self.show_now(self.setup)
        self.after(120, self.style_window)
        self.settings["theme"] = name
        save_settings(self.settings)

    def toggle_glass(self):
        self.glass = bool(self.glass_switch.get())
        self.attributes("-alpha", self.main_alpha())
        self.settings["glass"] = self.glass
        save_settings(self.settings)

    def fade(self, win, start, end, ms=200, done=None):
        steps = 10

        def step(i):
            try:
                win.attributes("-alpha", start + (end - start) * i / steps)
            except tk.TclError:
                return
            if i < steps:
                self.after(ms // steps, step, i + 1)
            elif done:
                done()
        step(0)

    def show_now(self, frame):
        for f in (self.setup, self.focus_screen):
            if f is not frame:
                f.place_forget()
        frame.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.current = frame

    def slide(self, new, direction=1):
        old = self.current
        if old is None or old is new:
            return self.show_now(new)
        self.current = new
        steps = 16

        def step(i):
            e = 1 - (1 - i / steps) ** 3  # ease-out
            old.place(relx=-direction * e, rely=0, relwidth=1, relheight=1)
            new.place(relx=direction * (1 - e), rely=0, relwidth=1, relheight=1)
            if i < steps:
                self.after(16, step, i + 1)
            else:
                old.place_forget()
        new.lift()
        step(1)

    # ---------- building blocks ----------
    def card(self, parent, title, subtitle=None):
        t = self.t
        c = ctk.CTkFrame(parent, fg_color=t["card"], corner_radius=22, border_width=1,
                         border_color=t["track"])
        c.pack(fill="x", padx=(16, 8), pady=(0, 14))
        ctk.CTkLabel(c, text=title, font=(TITLE_FONT, 16), text_color=t["text"]
                     ).pack(anchor="w", padx=20, pady=(16, 0))
        if subtitle:
            ctk.CTkLabel(c, text=subtitle, font=(FONT, 12), text_color=t["muted"], justify="left",
                         wraplength=350).pack(anchor="w", padx=20)
        inner = ctk.CTkFrame(c, fg_color="transparent")
        inner.pack(fill="x", padx=20, pady=(10, 18))
        return inner

    def stepper(self, parent, unit, var, step, maximum):
        t = self.t
        box = ctk.CTkFrame(parent, fg_color=t["field"], corner_radius=16)
        style = dict(width=34, height=34, corner_radius=12, fg_color="transparent",
                     hover_color=t["track"], text_color=t["text"], font=(FONT, 18))
        bump = lambda d: var.set(max(0, min(maximum, var.get() + d)))
        ctk.CTkButton(box, text="–", command=lambda: bump(-step), **style).pack(side="left", padx=4, pady=4)
        ctk.CTkLabel(box, textvariable=var, width=40, font=(NUM_FONT, 24), text_color=t["text"]).pack(side="left")
        ctk.CTkLabel(box, text=unit, font=(FONT, 12), text_color=t["muted"]).pack(side="left", padx=(0, 2))
        ctk.CTkButton(box, text="+", command=lambda: bump(step), **style).pack(side="left", padx=4, pady=4)
        return box

    def switch(self, parent, text, on, command=None):
        t = self.t
        s = ctk.CTkSwitch(parent, text=text, font=(FONT, 13), text_color=t["text"],
                          progress_color=t["a1"], button_color=t["card"] if t["dark"] else "#FFFFFF",
                          button_hover_color=t["a2"], fg_color=t["track"], command=command)
        if on:
            s.select()
        s.pack(anchor="w", pady=(12, 0))
        return s

    def build_setup(self):
        t = self.t
        f = self.setup = ctk.CTkFrame(self, fg_color=t["bg"], corner_radius=0)
        head = ctk.CTkFrame(f, fg_color="transparent")
        head.pack(fill="x", padx=26, pady=(24, 14))
        ctk.CTkLabel(head, text="Focus Lock", font=(TITLE_FONT, 32), text_color=t["text"]).pack(anchor="w")
        ctk.CTkLabel(head, text="Choose what stays open. Everything else waits.",
                     font=(FONT, 13), text_color=t["muted"]).pack(anchor="w")

        bottom = ctk.CTkFrame(f, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=22, pady=(4, 18))
        self.error = ctk.CTkLabel(bottom, text="", font=(FONT, 12), text_color=ERROR)
        self.error.pack(anchor="w", padx=4)
        ctk.CTkButton(bottom, text="Start focus", height=54, corner_radius=27, fg_color=t["a1"],
                      hover_color=mix(t["a1"], "#FFFFFF", 0.25), text_color=t["on"],
                      font=(FONT, 17, "bold"), command=self.start).pack(fill="x")
        hint = ("Ctrl + Alt + F repeats your last session from anywhere." if self.hotkey_ok
                else "Ctrl + Alt + F is taken by another app, so the shortcut is off.")
        ctk.CTkLabel(bottom, text=hint, font=(FONT, 11), text_color=t["muted"]).pack(pady=(8, 0))

        body = ctk.CTkScrollableFrame(f, fg_color="transparent", scrollbar_button_color=t["track"],
                                      scrollbar_button_hover_color=t["a2"])
        body.pack(fill="both", expand=True, padx=4)

        c = self.card(body, "How long?")
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.pack(anchor="w")
        self.stepper(row, "h", self.hours, 1, 8).pack(side="left", padx=(0, 10))
        self.stepper(row, "min", self.minutes, 5, 55).pack(side="left")
        presets = ctk.CTkFrame(c, fg_color="transparent")
        presets.pack(anchor="w", pady=(12, 0))
        for label, h, m in (("25 min", 0, 25), ("45 min", 0, 45), ("1 h", 1, 0), ("2 h", 2, 0)):
            ctk.CTkButton(presets, text=label, width=62, height=30, corner_radius=15,
                          fg_color="transparent", border_width=1, border_color=t["track"],
                          hover_color=t["field"], text_color=t["muted"], font=(FONT, 12),
                          command=lambda h=h, m=m: (self.hours.set(h), self.minutes.set(m))
                          ).pack(side="left", padx=(0, 6))

        c = self.card(body, "Websites to allow", "Only these will load in your browser.")
        self.sites = TagInput(c, t, "e.g. notion.so, youtube.com", self.keep_sites)
        self.sites.pack(fill="x")

        c = self.card(body, "Apps to allow",
                      "Anything else you open gets closed. Try notepad, word, code, spotify.")
        self.apps = TagInput(c, t, "e.g. notepad, code", self.keep_apps)
        self.apps.pack(fill="x")

        c = self.card(body, "Mood and rules")
        swatches = ctk.CTkFrame(c, fg_color="transparent")
        swatches.pack(anchor="w")
        for name, th in THEMES.items():
            ctk.CTkButton(swatches, text="", width=32, height=32, corner_radius=16,
                          fg_color=th["a1"], hover_color=th["a2"],
                          border_width=3 if name == self.theme_name else 2,
                          border_color=t["text"] if name == self.theme_name else th["bg"],
                          command=lambda n=name: self.apply_theme(n)).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(c, text=f"{self.theme_name} theme", font=(FONT, 12),
                     text_color=t["muted"]).pack(anchor="w", pady=(6, 0))
        self.glass_switch = self.switch(c, "Glass window (see-through)", self.glass, self.toggle_glass)
        self.strict = self.switch(c, "Strict mode: no way to end early", self.keep_strict)

    def build_focus(self):
        t = self.t
        f = self.focus_screen = ctk.CTkFrame(self, fg_color=t["bg"], corner_radius=0)
        self.canvas = tk.Canvas(f, width=320, height=320, bg=t["bg"], highlightthickness=0)
        self.canvas.pack(pady=(34, 10))
        self.status = ctk.CTkLabel(f, text="", font=(TITLE_FONT, 20), text_color=t["text"])
        self.status.pack()
        self.detail = ctk.CTkLabel(f, text="", font=(FONT, 13), text_color=t["muted"],
                                   wraplength=380, justify="center")
        self.detail.pack(pady=(6, 0), padx=24)
        bottom = ctk.CTkFrame(f, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=24, pady=22)
        self.shrink_btn = ctk.CTkButton(bottom, text="Shrink to top bar", height=46, corner_radius=23,
                                        fg_color=t["field"], hover_color=t["track"],
                                        text_color=t["text"], font=(FONT, 14), command=self.to_pill)
        self.end_btn = ctk.CTkButton(bottom, text="End early", height=46, corner_radius=23,
                                     fg_color="transparent", border_width=1, border_color=t["track"],
                                     hover_color=t["card"], text_color=t["muted"], font=(FONT, 14),
                                     command=self.end_early)
        self.lock_note = ctk.CTkLabel(bottom, text="🔒  Strict mode is on. Stay with it.",
                                      font=(FONT, 13), text_color=t["muted"])

    # ---------- the glowing ring ----------
    def draw_ring(self, left):
        t, c = self.t, self.canvas
        c.delete("all")
        cx = cy = 160
        r, w = 116, 12
        box = (cx - r, cy - r, cx + r, cy + r)
        frac = left / self.total if self.total else 0
        final = 0 < left <= 60
        now = time.time()
        pulse = 0.5 + 0.5 * math.sin(now * 2 * math.pi / (1.0 if final else 3.2))
        if frac > 0:
            glow = t["a1"] if final else mix(t["a1"], t["a2"], 0.5)
            power = (0.6 if final else 0.3) * (0.5 + 0.5 * pulse)
            for extra, k in ((30, 0.22), (18, 0.45), (9, 0.75)):
                c.create_arc(*box, start=90, extent=-359.9 * frac, style="arc",
                             outline=mix(t["bg"], glow, power * k), width=w + extra)
        c.create_oval(*box, outline=t["track"], width=w)
        if frac > 0:
            segs = max(2, int(72 * frac))
            ext = 360 * frac / segs
            for i in range(segs):
                c.create_arc(*box, start=90 - i * ext, extent=-(ext + 1.0), style="arc",
                             outline=mix(t["a1"], t["a2"], i / (segs - 1) * frac), width=w)
            for ang, col in ((90, t["a1"]), (90 - 360 * frac, mix(t["a1"], t["a2"], frac))):
                x, y = cx + r * math.cos(math.radians(ang)), cy - r * math.sin(math.radians(ang))
                c.create_oval(x - w / 2, y - w / 2, x + w / 2, y + w / 2, fill=col, outline="")
        secs = int(math.ceil(left))
        if final:
            c.create_text(cx, cy - 10, text=str(secs), font=(NUM_FONT, 76),
                          fill=mix(t["text"], t["a1"], 0.3 + 0.5 * pulse))
            c.create_text(cx, cy + 46, text="seconds", fill=t["muted"], font=(FONT, 14))
        else:
            h, rem = divmod(secs, 3600)
            m, s = divmod(rem, 60)
            text = f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
            c.create_text(cx, cy - 8, text=text, fill=t["text"], font=(NUM_FONT, 44 if h else 54))
            c.create_text(cx, cy + 42, text="left" if left > 0 else "done", fill=t["muted"],
                          font=(FONT, 14))

    def animate(self):
        if not self.running:
            return
        left = max(0, self.end_time - time.time())
        if left <= 0:
            return self.finish()
        if self.state() == "normal":
            self.draw_ring(left)
        self.frame_i += 1
        if self.pill.visible and self.frame_i % 6 == 0:
            self.pill.draw(left, left / self.total)
        self.after(40, self.animate)

    # ---------- pill <-> window ----------
    def to_pill(self):
        if not self.running or self.pill.visible:
            return
        self.pill.draw(max(0, self.end_time - time.time()), 1)
        self.fade(self, self.main_alpha(), 0.0, done=lambda: (self.withdraw(), self.pill.show()))

    def expand(self):
        self.pill.hide()
        self.attributes("-alpha", 0.0)
        self.deiconify()
        self.lift()
        self.focus_force()
        self.fade(self, 0.0, self.main_alpha())

    # ---------- session ----------
    def start(self):
        if self.running:
            return
        total = self.hours.get() * 3600 + self.minutes.get() * 60
        if total <= 0:
            return self.error.configure(text="Set a time longer than 0 minutes.")
        self.error.configure(text="")
        sites, apps = self.sites.get(), self.apps.get()
        self.strict_on = bool(self.strict.get())
        self.settings["last"] = dict(hours=self.hours.get(), minutes=self.minutes.get(),
                                     sites=sites, apps=apps, strict=self.strict_on)
        save_settings(self.settings)

        self.urls = [parse_url(x) for x in sites]
        keys = [a.lower().replace(".exe", "").strip() for a in apps]
        self.app_keys = [APP_ALIASES.get(k, k) for k in keys if k]
        self.total, self.end_time = total, time.time() + total
        self.until = clock(self.end_time)
        kernel32.FreeConsole()  # closing the command window can't kill the app now
        self.running, self.frame_i, self.blocked = True, 0, 0
        self.pill.setup_session([(s, lambda s=s: webbrowser.open(parse_url(s)[1])) for s in sites]
                                + [(a, lambda a=a: self.launch(a)) for a in apps])
        self.recent.clear()
        self.hits.clear()

        self.status.configure(text=f"Focusing until {self.until}")
        self.detail.configure(text="Allowed: " + (", ".join(sites + apps) or "just this timer"))
        for w in (self.shrink_btn, self.end_btn, self.lock_note):
            w.pack_forget()
        self.shrink_btn.configure(text="Shrink to top bar", command=self.to_pill)
        self.shrink_btn.pack(fill="x")
        if self.strict_on:
            self.lock_note.pack(pady=(12, 0))
        else:
            self.end_btn.configure(text="End early", command=self.end_early)
            self.end_btn.pack(fill="x", pady=(10, 0))
        self.draw_ring(total)
        self.slide(self.focus_screen, 1)
        if self.urls:
            self.grace_until = time.time() + 3
            webbrowser.open(self.urls[0][1])
        self.animate()
        self.after(1200, self.enforce)
        self.after(2200, self.to_pill)

    def quick_start(self):
        if self.running:
            return self.expand() if self.pill.visible else self.to_pill()
        last = self.settings.get("last")
        if self.state() != "normal":
            self.deiconify()
            self.attributes("-alpha", self.main_alpha())
        self.lift()
        if not last:
            return self.toast.show("No session yet",
                                   "Start one session normally first. Then Ctrl + Alt + F repeats it.")
        self.hours.set(last.get("hours", 0))
        self.minutes.set(last.get("minutes", 45))
        self.sites.set_items(last.get("sites", []))
        self.apps.set_items(last.get("apps", []))
        if last.get("strict"):
            self.strict.select()
        else:
            self.strict.deselect()
        self.start()

    def poll_events(self):
        try:
            while True:
                ev = self.events.get_nowait()
                if ev == "hotkey":
                    self.quick_start()
                elif ev == "hotkey_failed":
                    self.hotkey_ok = False
        except queue.Empty:
            pass
        self.after(150, self.poll_events)

    # ---------- blocking ----------
    def app_ok(self, title, exe):
        t = title.lower()
        return any(k in exe or k in t for k in self.app_keys)

    def is_allowed(self, title, exe, pid, cls):
        if pid == os.getpid() or not title.strip():
            return True
        if exe == "explorer.exe":  # taskbar and desktop stay, folder windows don't
            return cls != "CabinetWClass" or self.app_ok(title, exe)
        if exe in SHELL_OK:
            return True
        if exe in BROWSERS:
            if time.time() < self.grace_until:
                return True
            if any(key in title.lower() for key, _ in self.urls):
                return True
        return self.app_ok(title, exe)

    def enforce(self):
        if not self.running:
            return
        try:
            hwnd = user32.GetForegroundWindow()
            if hwnd:
                self.check(hwnd)
        except Exception:
            pass
        self.after(300, self.enforce)

    def check(self, hwnd):
        title, exe, pid, cls = window_info(hwnd)
        if self.is_allowed(title, exe, pid, cls):
            return
        now = time.time()
        if now - self.recent.get(hwnd, 0) < 1.5:
            return
        self.recent[hwnd] = now
        name = "File Explorer" if exe == "explorer.exe" else (title.split(" - ")[-1].strip() or exe)[:40]

        if exe in BROWSERS and self.urls:
            if now - self.last_redirect > 4:
                self.last_redirect, self.grace_until = now, now + 3
                webbrowser.open(self.urls[0][1])
                self.blocked += 1
                return self.toast.show("Not now, back to work 🙂",
                                       f"Taking you back to {self.urls[0][1][8:]}.")
            user32.ShowWindow(hwnd, MINIMIZE)
            return

        hits = [x for x in self.hits.get(pid, []) if now - x < 15] + [now]
        self.hits[pid] = hits
        self.blocked += 1
        if len(hits) > 4:  # app won't close (e.g. a save prompt): tuck it away instead
            user32.ShowWindow(hwnd, MINIMIZE)
        else:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        self.toast.show("Not now, back to work 🙂", f"{name} stays closed until {self.until}.")

    def add_time(self, minutes):
        if not self.running:
            return
        self.end_time += minutes * 60
        self.total += minutes * 60
        self.until = clock(self.end_time)
        self.status.configure(text=f"Focusing until {self.until}")
        self.toast.show(f"+{minutes} minutes", f"Now focusing until {self.until}.")

    def launch(self, name):
        key = name.lower().replace(".exe", "").strip()
        try:
            os.startfile(APP_ALIASES.get(key, key))
        except OSError:
            self.toast.show(f"Couldn't open {name}", "Open it from the Start menu instead. It's allowed.")

    # ---------- ending ----------
    def end_early(self):
        answer = ctk.CTkInputDialog(text='Type "I give up" to end the session early.',
                                    title="End early").get_input()
        if (answer or "").strip().lower() == "i give up":
            self.finish(early=True)

    def finish(self, early=False):
        if not self.running:
            return
        self.running = False
        done = (self.total - max(0, self.end_time - time.time())) / 60
        self.pill.hide()
        if self.state() != "normal":
            self.expand()
        self.draw_ring(0)
        self.status.configure(text="Session ended early" if early else "Session complete ✨")
        self.detail.configure(text=f"{nice_minutes(round(done))} of focus, {self.blocked} distractions blocked.\nEverything is unlocked.")
        self.lock_note.pack_forget()
        self.end_btn.pack_forget()
        self.shrink_btn.configure(text="Start another", command=lambda: self.slide(self.setup, -1))
        if not early:
            self.toast.show("Time's up ✨", "Everything is unlocked. Nice work.", 5000)
        self.attributes("-topmost", True)
        self.after(700, lambda: self.attributes("-topmost", False))

    def on_close(self):
        if self.running:
            self.to_pill()
            self.toast.show("Still focusing 🙂", "Double-click the bar at the top to open it.")
        else:
            self.destroy()


def report_crash():
    import traceback
    text = traceback.format_exc()
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "focus_lock_error.txt")
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    except Exception:
        pass
    print(text)
    user32.MessageBoxW(None, text[-900:], "Focus Lock crashed", 0x10)


if __name__ == "__main__":
    try:
        app = FocusLock()
        app.report_callback_exception = lambda *a: report_crash()
        app.mainloop()
    except Exception:
        report_crash()
