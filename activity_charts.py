"""One-minute desktop activity charts. Only the overlay's cached readings are used."""
from collections import deque
import math
import tkinter as tk
from tkinter import font as tkfont

from thermal_policy import finite


HISTORY_SECONDS = 60
MAX_SAMPLE_GAP = 5
ROW_MARGIN = 30  # Group, heading and plot padding on both sides.
PLOT_WIDTH = 74
BACKGROUND = "#1a1a2e"
PANEL = "#151e36"
HOVER = "#213252"
MUTED = "#a9bad4"
_METRICS = {
    # Label, line and translucent-looking area on the dark panel.
    "cpu_load": ("CPU load", "#82b5ff", "#243758"),
    "gpu_load": ("GPU load", "#c99bff", "#382953"),
    "ram_pct": ("RAM used", "#67e8f9", "#193c4e"),
    "case_rpm": ("Case fans", "#86efc3", "#1a3e40"),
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
        readings["case_rpm_source"] = tuple((n, (fans[n] or {}).get("id")) for n in sorted(fans))
        readings["gpu_load_source"] = (data.get("gpu_load_source"), data.get("gpu_id") or data.get("gpu_adapter_luid"))
        self.samples.append((stamp, readings))

    def current(self, key, now):
        if self.samples:
            stamp, readings = self.samples[-1]
            if 0 <= now - stamp <= MAX_SAMPLE_GAP:
                return readings[key]
        return None

    def segments(self, key, now, *, latest_source=False):
        """Break on missing readings, sleep, stalled sensors or a change of source."""
        source_key = key + "_source"
        start = now - HISTORY_SECONDS
        # A peak or average must describe the same inputs as the live number.
        # A missing sample alone says nothing about a change of sensor.
        if latest_source and key in ("case_rpm", "gpu_load"):
            source = None
            after_change = now
            for stamp, readings in reversed(self.samples):
                if stamp < start:
                    break
                if stamp > now or readings[key] is None:
                    continue
                if source is not None and source != readings[source_key]:
                    start = after_change
                    break
                source, after_change = readings[source_key], stamp
        line = []
        sources = None
        for stamp, readings in self.samples:
            if not start <= stamp <= now:
                continue
            value = readings[key]
            changed = sources != readings.get(source_key)
            if line and (value is None or changed or stamp - line[-1][0] > MAX_SAMPLE_GAP):
                yield line
                line = []
            if value is not None:
                line.append((stamp, value))
            sources = readings.get(source_key)
        if line:
            yield line


class ActivityPlot(tk.Canvas):
    """A sparkline or an expanded plot sharing the same scale and samples."""
    def __init__(self, parent, history, key, *, detail=False, caption=None, average=None, width=1, height=1):
        self.history, self.key, self.detail = history, key, detail
        self.caption, self.average = caption, average
        self.title, self.accent, self.shade = _METRICS[key]
        self.now = self._pointer = None
        self.unit = " RPM" if key == "case_rpm" else "%"
        super().__init__(parent, width=width, height=height, bd=0, highlightthickness=0,
                         bg="#10192e" if detail else PANEL if caption else BACKGROUND)
        if detail:
            self.font = tkfont.Font(root=self, family="Segoe UI", size=8)
            self.line_height = self.font.metrics("linespace")
            self.configure(height=self.line_height * 6 + 8, cursor="crosshair")
        if detail or caption:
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
            if self.caption:
                self.caption.configure(text=self._summary, fg=MUTED)
            return
        left, top, right, bottom = self._bounds
        text = self._range_text if self.detail else self._summary
        if self._pointer is not None:
            x = max(left, min(self._pointer, right))
            stamp, value, px, py = min(self._points, key=lambda p: abs(p[2] - x))
            target = self.now - HISTORY_SECONDS * (right - x) / (right - left)
            nearest = min((t for t, _ in self.history.samples if self.now - HISTORY_SECONDS <= t <= self.now),
                          key=lambda t: abs(t - target), default=None)
            if stamp == nearest and abs(stamp - target) <= MAX_SAMPLE_GAP / 2:
                age = round(self.now - stamp)
                unit = self.unit if self.detail or self.key != "case_rpm" else ""
                text = (f"{age}s ago" if age else "Now") + f" · {round(value)}{unit}"
                self.create_line(px, top, px, bottom, fill="#94a7cb", tags="probe")
                self.create_oval(px-3, py-3, px+3, py+3, fill=self.accent, outline="#fff", tags="probe")
            else:
                text = f"{round(self.now - target)}s ago · No sample" if self.detail else "No sample"
                self.create_line(x, top, x, bottom, fill="#7084a6", dash=(2, 3), tags="probe")
        if self.caption:
            self.caption.configure(text=text, fg=MUTED if self._pointer is None else self.accent)
            return
        self.itemconfigure("readout", text=text)
        title = self.itemcget("title", "text")
        self.itemconfigure("title", state="normal" if self.font.measure(title + "    " + text)
                           <= right - 8 else "hidden")

    def render(self, now):
        self.now = now
        self.delete("all")
        self._points = []
        if now is None:
            return
        lines = list(self.history.segments(self.key, now, latest_source=True))
        values = [value for line in lines for _, value in line]
        if self.caption:
            average = ""
            if self.history.current(self.key, now) is None:
                # The overlay can keep a delayed reading briefly before marking it stale.
                if values and lines[-1][-1][0] == self.history.samples[-1][0]:
                    self._summary = f"{round(now - lines[-1][-1][0])}s ago"
                else:
                    self._summary = "No reading"
            elif len(values) == 1:
                self._summary = "Last 60s"
            else:
                unit = "" if self.key == "case_rpm" else "%"
                self._summary = f"60s peak {round(max(values))}{unit}"
                if self.average:
                    average = f"Avg {round(sum(values) / len(values))}%"
            if self.average:
                self.average.configure(text=average)
        w, h = self.winfo_width(), self.winfo_height()
        if w < 12 or h < 9:
            self._readout()
            return
        low, high = 0, 100
        if values and self.key == "case_rpm":
            # Keep small tach jitter in proportion even at constant speed.
            low = max(0, math.floor(min(values) / 100) * 100 - 100)
            high = max(low + 400, math.ceil(max(values) / 100) * 100 + 100)
        left, top, right, bottom = 3, 3, w - 3, h - 3
        if self.detail:
            labels = [str(int(v)) + ("" if self.key == "case_rpm" else "%")
                      for v in (low, (low + high) / 2, high)] if values else []
            left = 13 + max((self.font.measure(label) for label in labels), default=0)
            right = w - 10
            top, bottom = self.line_height + 9, h - self.line_height - 7
            if right <= left or bottom <= top:
                return
            title = self.title if self.key != "case_rpm" else "SYS average"
            self.create_text(8, 4, text=title, font=self.font, fill=self.accent, anchor="nw", tags="title",
                             state="normal" if self.font.measure(title + "    No samples") <= right - 8 else "hidden")
            self.create_text(right, 4, text="No samples", font=self.font, fill="#dae6fc",
                             anchor="ne", tags="readout")
            if values:
                self._range_text = f"{round(min(values))}–{round(max(values))}{self.unit}"
            for i, label in enumerate(labels):
                y = bottom - i * (bottom - top) / 2
                self.create_text(left - 6, y, text=label, anchor="e", font=self.font, fill=MUTED, tags="scale")
                self.create_line(left, y, right, y, fill="#2c3c59")
            for f, text, anchor in ((0, "60s ago", "sw"), (0.5, "30s", "s"), (1, "Now", "se")):
                if f == 0.5 and right - left < 2 * self.font.measure("60s ago  30"):
                    continue
                self.create_text(left + f * (right - left), h - 3, text=text,
                                 font=self.font, fill="#97a9ca", anchor=anchor, tags="time")
            for i in range(1, 4):
                x = left + i * (right - left) / 4
                self.create_line(x, top, x, bottom, fill="#25324d")
        elif self.caption:
            for frac in (0.25, 0.5, 0.75):
                x = left + frac * (right - left)
                self.create_line(x, top, x, bottom, fill="#253451")
            self.create_line(left, h / 2, right, h / 2, fill="#34445f", dash=(2, 3))
        self._bounds = (left, top, right, bottom)
        self.create_line(left, bottom, right, bottom, fill="#394062")
        for line in lines:
            points = []
            for stamp, value in line:
                x = right - (right - left) * (now - stamp) / HISTORY_SECONDS
                y = bottom - (bottom - top) * (value - low) / (high - low)
                points.append((x, y))
                if self.detail or self.caption:
                    self._points.append((stamp, value, x, y))
            if len(points) > 1:
                self.create_polygon([(points[0][0], bottom), *points, (x, bottom)], fill=self.shade, outline="")
                self.create_line(points, fill=self.accent, width=2, joinstyle="round", tags="trace")
            elif now - stamp > MAX_SAMPLE_GAP or stamp != self.history.samples[-1][0]:
                self.create_oval(x-1, y-1, x+1, y+1, fill=self.accent, outline="")
            if stamp == self.history.samples[-1][0] and now - stamp <= MAX_SAMPLE_GAP:
                self.create_oval(x-2, y-2, x+2, y+2, fill=self.accent, outline="", tags="latest")
        if self.detail or self.caption:
            self._readout()


class SectionCharts:
    """Keep the live value in view while the pointer inspects a past sample."""
    def __init__(self, history, refit):
        self.history, self.refit = history, refit
        self.labels, self.plots, self.details = {}, {}, {}
        self.captions, self.values, self.notes = {}, {}, {}
        self.columns = {}
        self._condensed = False
        self.expanded = None

    def attach(self, key, parent, rows):
        row = tk.Frame(parent, bg=PANEL, padx=4, pady=1)
        row.pack(fill="x")
        title, color, _ = _METRICS[key]
        left, right = tk.Frame(row, bg=PANEL), tk.Frame(row, bg=PANEL)
        left.pack(side="left")
        right.pack(side="right")
        self.columns[key] = left, right
        small = ("Segoe UI", 8)
        bold = ("Segoe UI", 9 if key == "case_rpm" else 10, "bold")
        font = tkfont.Font(root=row, font=small)
        # Reserve common widths so changing percentages don't move the plots.
        self._label_width = font.measure("60s peak 100%")
        self._value_width = font.measure("00.0/00.0 GiB")
        left.columnconfigure(0, minsize=self._label_width)
        right.columnconfigure(0, minsize=self._value_width)
        label = tk.Label(left, text=title, font=("Segoe UI", 9, "bold"), fg=color,
                         bg=PANEL, padx=0, pady=0, bd=0, highlightthickness=0)
        label.grid(row=0, column=0, sticky="w")
        caption = tk.Label(left, text="Last 60s", font=small, fg=MUTED, bg=PANEL, padx=0, pady=0,
                           bd=0, highlightthickness=0, justify="left")
        caption.grid(row=1, column=0, sticky="w")
        value = tk.Label(right, text="--", font=bold, fg=color, bg=PANEL, padx=0, pady=0,
                         bd=0, highlightthickness=0)
        value.grid(row=0, column=0, sticky="e")
        self.captions[key], self.values[key] = caption, value
        if key != "case_rpm":
            rows[key] = value
        note = tk.Label(right, text="SYS average" if key == "case_rpm" else "",
                        font=small, fg=MUTED, bg=PANEL, padx=0, pady=0, bd=0, highlightthickness=0)
        note.grid(row=1, column=0, sticky="e")
        self.notes[key] = note
        if key == "ram_pct":
            rows["ram_gb"] = note
        plot = ActivityPlot(row, self.history, key, caption=caption, height=font.metrics("linespace"),
                            average=note if key in ("cpu_load", "gpu_load") else None)
        plot.pack(side="left", fill="both", expand=True, padx=6)
        self.labels[key], self.plots[key] = label, plot
        for widget in (row, left, right, plot, *left.winfo_children(), *right.winfo_children()):
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda _: self.toggle(key))
            widget.bind("<Enter>", lambda _: plot.configure(bg=HOVER), add="+")
            widget.bind("<Leave>", lambda _: plot.configure(bg=PANEL), add="+")

    def preferred_width(self):
        columns = max(max(self._label_width, left.winfo_reqwidth()) + max(self._value_width, right.winfo_reqwidth())
                      for left, right in self.columns.values())
        return columns + ROW_MARGIN + PLOT_WIDTH

    def fit_width(self, width):
        condensed = width < self._label_width + self._value_width + ROW_MARGIN
        for key, (left, right) in self.columns.items():
            if condensed != self._condensed:
                left.columnconfigure(0, minsize=0 if condensed else self._label_width)
                right.columnconfigure(0, minsize=0 if condensed else self._value_width)
            plot = self.plots[key]
            stacked = condensed or width < left.winfo_reqwidth() + right.winfo_reqwidth() + ROW_MARGIN + 36
            # On very small screens, let the two text columns take their own lines.
            side = "top" if width < left.winfo_reqwidth() + right.winfo_reqwidth() + 22 else "left"
            if left.pack_info()["side"] != side:
                left.pack_configure(side=side, anchor="w")
            if stacked != (plot.pack_info()["side"] == "bottom"):
                if stacked:
                    plot.pack_configure(side="bottom", before=left, fill="x", expand=False, padx=0)
                else:
                    plot.pack_configure(side="left", after=right, fill="both", expand=True, padx=6)
        self._condensed = condensed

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
        if "case_rpm" in self.values:
            rpm = self.history.current("case_rpm", now)
            self.values["case_rpm"].configure(text=f"{round(rpm)} RPM" if rpm is not None else "--")
        for plot in self.plots.values():
            plot.render(now)
        if self.expanded:
            self.details[self.expanded].render(now)
