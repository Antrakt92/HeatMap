"""One-minute desktop activity charts. Only the overlay's cached readings are used."""
from collections import deque
import math
import tkinter as tk
from tkinter import font as tkfont

from thermal_policy import finite


HISTORY_SECONDS = 60
MAX_SAMPLE_GAP = 5
BACKGROUND = "#1a1a2e"
_METRICS = {
    # Label, line and translucent-looking area on the dark panel.
    "cpu_load": ("CPU load", "#82b5ff", "#243758"),
    "gpu_load": ("GPU load", "#c99bff", "#382953"),
    "ram_pct": ("RAM used", "#67e8f9", "#193c4e"),
    "case_rpm": ("SYS average", "#86efc3", "#1a3e40"),
}


class ActivityHistory:
    def __init__(self):
        # Even the 500 ms startup refresh fits in this bound.
        self.samples = deque(maxlen=128)

    def record(self, stamp, data, *, case_fans=None):
        if self.samples and stamp < self.samples[-1][0]:
            return
        if self.samples and stamp == self.samples[-1][0]:
            self.samples.pop()
        while self.samples and self.samples[0][0] < stamp - HISTORY_SECONDS:
            self.samples.popleft()
        readings = {key: finite(data.get(key), 0, 100) for key in ("cpu_load", "gpu_load", "ram_pct")}
        # Average only the visible SYS rows. A missing tach isn't a stopped
        # fan, and a duty percentage isn't evidence of an actual speed.
        fans = case_fans or {}
        speeds = [finite((fan or {}).get("rpm"), 0, 100000) for fan in fans.values()]
        readings["case_rpm"] = sum(speeds) / len(speeds) if speeds and None not in speeds else None
        readings["sources"] = tuple((n, (fans[n] or {}).get("id")) for n in sorted(fans))
        self.samples.append((stamp, readings))

    def segments(self, key, now):
        """Break on missing readings, sleep, stalled sensors or a different set of fans."""
        line = []
        sources = None
        for stamp, readings in self.samples:
            if not now - HISTORY_SECONDS <= stamp <= now:
                continue
            value = readings[key]
            changed = key == "case_rpm" and sources != readings["sources"]
            if line and (value is None or changed or stamp - line[-1][0] > MAX_SAMPLE_GAP):
                yield line
                line = []
            if value is not None:
                line.append((stamp, value))
            sources = readings["sources"]
        if line:
            yield line


class ActivityPlot(tk.Canvas):
    """A sparkline or an expanded plot sharing the same scale and samples."""
    def __init__(self, parent, history, key, *, detail=False, width=1, height=1):
        self.history, self.key, self.detail = history, key, detail
        self.title, self.accent, self.shade = _METRICS[key]
        self.now = self._pointer = None
        super().__init__(parent, width=width, height=height, bd=0, highlightthickness=0,
                         bg="#121a30" if detail else BACKGROUND)
        if detail:
            self.font = tkfont.Font(root=self, family="Segoe UI", size=8)
            self.line_height = self.font.metrics("linespace")
            self.configure(height=self.line_height * 6 + 8, cursor="crosshair")
            self.bind("<Motion>", self._inspect)
            self.bind("<Leave>", self._clear_pointer)
            self.bind("<Unmap>", self._clear_pointer)
        self.bind("<Configure>", lambda _: self.render(self.now))

    def _inspect(self, event):
        if self.now is not None:
            self._pointer = event.x
            self._readout()

    def _clear_pointer(self, _event):
        self._pointer = None
        if self.now is not None:
            self._readout()

    def _readout(self):
        self.delete("probe")
        if not self._points:
            return
        left, top, right, bottom = self._bounds
        text = self._range_text
        if self._pointer is not None:
            x = max(left, min(self._pointer, right))
            stamp, value, px, py = min(self._points, key=lambda p: abs(p[2] - x))
            target = self.now - HISTORY_SECONDS * (right - x) / (right - left)
            nearest = min((t for t, _ in self.history.samples if self.now - HISTORY_SECONDS <= t <= self.now),
                          key=lambda t: abs(t - target), default=None)
            if stamp == nearest and abs(stamp - target) <= MAX_SAMPLE_GAP / 2:
                age = round(self.now - stamp)
                text = (f"{age}s ago" if age else "Now") + f"  ·  {round(value)}{self.unit}"
                self.create_line(px, top, px, bottom, fill="#94a7cb", tags="probe")
                self.create_oval(px-3, py-3, px+3, py+3, fill=self.accent, outline="#fff", tags="probe")
            else:
                text = f"{round(self.now - target)}s ago  ·  No sample"
                self.create_line(x, top, x, bottom, fill="#7084a6", dash=(2, 3), tags="probe")
        self.itemconfigure("readout", text=text)
        self.itemconfigure("title", state="normal" if self.font.measure(self.title + "    " + text)
                           <= right - left else "hidden")

    def render(self, now):
        self.now = now
        self.delete("all")
        self._points = []
        w, h = self.winfo_width(), self.winfo_height()
        if now is None or w < 12 or h < 9:
            return
        lines = list(self.history.segments(self.key, now))
        values = [value for line in lines for _, value in line]
        low, high = 0, 100
        self.unit = " RPM" if self.key == "case_rpm" else "%"
        if values and self.key == "case_rpm":
            # Keep small tach jitter in proportion even at constant speed.
            low = max(0, math.floor(min(values) / 100) * 100 - 100)
            high = max(low + 400, math.ceil(max(values) / 100) * 100 + 100)
        left, top, right, bottom = 3, 3, w - 3, h - 3
        if self.detail:
            left, right = 9, w - 9
            top, bottom = self.line_height + 9, h - self.line_height - 7
            if right <= left or bottom <= top:
                return
            self._bounds = (left, top, right, bottom)
            self.create_text(left, 4, text=self.title, font=self.font, fill=self.accent, anchor="nw", tags="title")
            self.create_text(right, 4, text="No samples", font=self.font, fill="#dae6fc",
                             anchor="ne", tags="readout")
            if values:
                self._range_text = f"{round(min(values))}–{round(max(values))}{self.unit}"
            for f, text, anchor in ((0, "60s ago", "sw"), (0.5, "30s", "s"), (1, "Now", "se")):
                self.create_text(left + f * (right - left), h - 3, text=text,
                                 font=self.font, fill="#97a9ca", anchor=anchor)
            for i in range(1, 4):
                x = left + i * (right - left) / 4
                self.create_line(x, top, x, bottom, fill="#25324d")
            self.create_line(left, top, right, top, fill="#25324d")
        self.create_line(left, bottom, right, bottom, fill="#394062")
        for line in lines:
            points = []
            for stamp, value in line:
                x = right - (right - left) * (now - stamp) / HISTORY_SECONDS
                y = bottom - (bottom - top) * (value - low) / (high - low)
                points.append((x, y))
                if self.detail:
                    self._points.append((stamp, value, x, y))
            if len(points) > 1:
                self.create_polygon([(points[0][0], bottom), *points, (x, bottom)], fill=self.shade, outline="")
                self.create_line(points, fill=self.accent, width=2, joinstyle="round", tags="trace")
            elif now - stamp > MAX_SAMPLE_GAP or stamp != self.history.samples[-1][0]:
                self.create_oval(x-1, y-1, x+1, y+1, fill=self.accent, outline="")
            if stamp == self.history.samples[-1][0] and now - stamp <= MAX_SAMPLE_GAP:
                self.create_oval(x-2, y-2, x+2, y+2, fill=self.accent, outline="", tags="latest")
        if self.detail:
            self._readout()


class SectionCharts:
    """Put plots in the spare row width, reserving all label and reading widths first."""
    def __init__(self, history, refit):
        self.history, self.refit = history, refit
        self.labels, self.plots, self.details = {}, {}, {}
        self.expanded = None

    def attach(self, key, label, *readings):
        row = label.master
        plot = ActivityPlot(row, self.history, key)
        plot.pack(side="left", fill="both", expand=True, padx=(6, 2))
        self.labels[key], self.plots[key] = label, plot
        for widget in (label, plot, *readings):
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda _: self.toggle(key))
            widget.bind("<Enter>", lambda _: plot.configure(bg="#25314d"))
            widget.bind("<Leave>", lambda _: plot.configure(bg=BACKGROUND))

    def toggle(self, key):
        if self.expanded is not None:
            self.details[self.expanded].pack_forget()
        self.expanded = key if key != self.expanded else None
        if self.expanded is not None:
            row = self.plots[key].master
            if key not in self.details:
                chart = ActivityPlot(row.master, self.history, key, detail=True)
                chart.bind("<Button-1>", lambda _: self.toggle(key))
                self.details[key] = chart
            self.details[key].pack(after=row, fill="x", pady=(2, 4))
            self.details[key].render(self.plots[key].now)
        self.refit(self.details.get(self.expanded))

    def render(self, now):
        for plot in self.plots.values():
            plot.render(now)
        if self.expanded:
            self.details[self.expanded].render(now)
