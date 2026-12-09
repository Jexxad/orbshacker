"""
timer.py – what a faked game process actually runs.

A renamed copy of orbshacker (or of pythonw.exe in source mode) shows this
small countdown window. Discord only looks at the process name.

This module is deliberately self-contained (stdlib only, no package imports)
because in source mode its text is written next to the fake exe as a .pyw.
"""

import base64
import subprocess
import sys
import tkinter as tk

BG = "#111214"
FG = "#e8e8e6"
MUTED = "#7c7f86"
LINE = "#25272b"
ACCENT = "#9fe870"

# Static cleanup script. Paths arrive through environment variables, never
# through the command line, so nothing in a path can be interpreted as code.
_CLEANUP_PS = r"""
Start-Sleep -Seconds 2
foreach ($p in ($env:ORB_FILES -split "`n")) {
  if (-not $p) { continue }
  for ($i = 0; $i -lt 20; $i++) {
    if (-not (Test-Path -LiteralPath $p)) { break }
    try { Remove-Item -LiteralPath $p -Force -ErrorAction Stop; break } catch { Start-Sleep -Milliseconds 500 }
  }
}
foreach ($d in ($env:ORB_DIRS -split "`n")) {
  if ($d -and (Test-Path -LiteralPath $d -PathType Container)) {
    if (-not (Get-ChildItem -LiteralPath $d -Force | Select-Object -First 1)) {
      Remove-Item -LiteralPath $d -Force -ErrorAction SilentlyContinue
    }
  }
}
"""


def _dark_titlebar(root):
    if sys.platform != "win32":
        return
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        on = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), 4)
        color = ctypes.c_int(0x00141211)  # COLORREF of BG (0x00BBGGRR)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(color), 4)
    except Exception:
        pass


def spawn_cleanup(files, dirs):
    """Delete *files*, then any of *dirs* left empty, after this process exits."""
    import os
    env = dict(os.environ)
    env["ORB_FILES"] = "\n".join(str(f) for f in files)
    env["ORB_DIRS"] = "\n".join(str(d) for d in dirs)
    encoded = base64.b64encode(_CLEANUP_PS.encode("utf-16-le")).decode("ascii")
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-WindowStyle", "Hidden", "-EncodedCommand", encoded],
        env=env,
        # Run from a neutral directory: a process's cwd can't be deleted.
        cwd=os.environ.get("SystemRoot") or os.path.expanduser("~"),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        close_fds=True,
    )


class TimerApp:
    def __init__(self, root, cfg):
        self.root = root
        self.cfg = cfg
        minutes = int(cfg.get("minutes", 15))
        self.total = max(1, minutes * 60)
        self.remaining = self.total

        root.title(cfg.get("label") or "Timer")
        root.geometry("360x190")
        root.resizable(False, False)
        root.configure(bg=BG)

        self.name = tk.Label(root, text=cfg.get("label") or "", font=("Segoe UI", 10),
                             fg=MUTED, bg=BG, anchor="w")
        self.name.pack(fill="x", padx=22, pady=(18, 0))

        self.clock = tk.Label(root, text=self._fmt(self.remaining),
                              font=("Cascadia Mono", 44), fg=FG, bg=BG, anchor="w")
        self.clock.pack(fill="x", padx=18)

        self.bar = tk.Canvas(root, height=2, bg=LINE, highlightthickness=0, bd=0)
        self.bar.pack(fill="x", padx=22, pady=(6, 0))
        self.fill = self.bar.create_rectangle(0, 0, 0, 2, fill=ACCENT, width=0)

        self.status = tk.Label(root, text="running", font=("Segoe UI", 9),
                               fg=MUTED, bg=BG, anchor="w")
        self.status.pack(fill="x", padx=22, pady=(10, 0))

        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(10, lambda: _dark_titlebar(root))
        self._tick()

    @staticmethod
    def _fmt(sec):
        m, s = divmod(max(0, sec), 60)
        return f"{m:02d}:{s:02d}"

    def _tick(self):
        self.clock.config(text=self._fmt(self.remaining))
        w = self.bar.winfo_width() or 316
        done = (self.total - self.remaining) / self.total
        self.bar.coords(self.fill, 0, 0, int(w * done), 2)
        if self.remaining > 0:
            self.remaining -= 1
            self.root.after(1000, self._tick)
        else:
            # Fakes made before auto_close existed closed only when auto_delete was on.
            auto_close = self.cfg.get("auto_close", self.cfg.get("auto_delete"))
            self.status.config(text="done" if auto_close else "done · still running, close when ready", fg=ACCENT)
            self.root.update()
            if auto_close:
                self.root.after(1500, self.close)

    def close(self):
        if self.cfg.get("auto_delete"):
            self.self_destruct()
        else:
            self.root.destroy()

    def self_destruct(self):
        try:
            spawn_cleanup(self.cfg.get("files") or [], self.cfg.get("dirs") or [])
        except Exception:
            pass
        self.root.destroy()
        sys.exit(0)


def run_timer(cfg=None):
    """Entry point for a faked game process."""
    cfg = cfg if isinstance(cfg, dict) else {}
    root = tk.Tk()
    TimerApp(root, cfg)
    root.mainloop()
