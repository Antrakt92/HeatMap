"""Compact Tk view of the existing samples. No polling, disk access or saved history."""
from collections import deque
import tkinter as tk

from thermal_policy import finite


HISTORY_SECONDS = 60
MAX_SAMPLE_GAP = 5
_LINES = (("CPU", "cpu_temp", "cpu_load", "#82b5ff"),
          ("GPU", "gpu_temp", "gpu_load", "#c99bff"),
          ("RAM", "ram_gb", "ram_pct", "#67e8f9"))
_BACKGROUND = "#1a1a2e"


class ActivityHistory:
    def __init__(self):
        # Even the 500 ms startup refresh fits in this bound.
        self.samples = deque(maxlen=128)

    def record(self, stamp, data):
        if self.samples and stamp < self.samples[-1][0]:
            return
        if self.samples and stamp == self.samples[-1][0]:
            self.samples.pop()
        while self.samples and self.samples[0][0] < stamp - HISTORY_SECONDS:
            self.samples.popleft()
        self.samples.append((stamp, {key: finite(data.get(key), 0, 100) for _, _, key, _ in _LINES}))

    def segments(self, key, now):
        """Break the line on missing readings and across sleep or a stalled sensor."""
        line = []
        for stamp, readings in self.samples:
            if stamp < now - HISTORY_SECONDS:
                continue
            value = readings[key]
            if line and (value is None or stamp - line[-1][0] > MAX_SAMPLE_GAP):
                yield line
                line = []
            if value is not None:
                line.append((stamp, value))
        if line:
            yield line


class CompactView(tk.Frame):
    def __init__(self, parent):
        super().__init__(parent, bg=_BACKGROUND, padx=4, pady=2)
        self.history = ActivityHistory()
        self.values = {}
        self.charts = {}
        self._now = None
        self.columnconfigure(1, weight=1)
        value_font = ("Segoe UI", 9)
        for index, (name, metric, key, accent) in enumerate(_LINES):
            tk.Label(self, text=name, bg=_BACKGROUND, fg=accent, font=("Segoe UI", 9, "bold"),
                     anchor="w").grid(row=2 * index, column=0, sticky="w", pady=2)
            chart = tk.Canvas(self, width=60, height=12, highlightthickness=0, bg=_BACKGROUND)
            chart.bind("<Configure>", lambda event, k=key, color=accent: self._draw_chart(k, color))
            self.charts[key] = chart
            for column, field in enumerate((metric, key), start=2):
                value = tk.Label(self, text="--", fg="#888888", bg=_BACKGROUND, anchor="e",
                                 font=value_font, width=8)
                value.grid(row=2 * index, column=column, sticky="e")
                self.values[field] = value
        self._chart_height = max(16, int(self.tk.call("font", "metrics", value_font, "-linespace")))
        self._place_charts(False)

    def preferred_width(self):
        if not self._stacked:
            self._inline_width = self.winfo_reqwidth()
        return self._inline_width

    def fit_width(self, width):
        # On narrow, high-DPI screens preserve the numbers and put the plots below.
        stacked = width < self.preferred_width() - 24
        if stacked != self._stacked:
            self._place_charts(stacked)

    def _place_charts(self, stacked):
        self._stacked = stacked
        for index, chart in enumerate(self.charts.values()):
            chart.configure(height=self._chart_height if stacked else 12)
            chart.grid(row=2 * index + int(stacked), column=0 if stacked else 1,
                       columnspan=4 if stacked else 1, sticky="nsew", padx=0 if stacked else 6, pady=2)

    def render(self, rows, now):
        # Mirror the main view's exact source markers, thresholds and unavailable states.
        for key, label in self.values.items():
            source = rows[key]
            text = source.cget("text") or "--"
            if key == "ram_gb" and "/" in text:
                text = text.split("/", 1)[0] + " GiB"
            label.configure(text=text, fg=source.cget("fg"))
        self._now = now
        for _, _, key, accent in _LINES:
            self._draw_chart(key, accent)

    def _draw_chart(self, key, accent):
        if self._now is None:
            return
        chart = self.charts[key]
        chart.delete("all")
        width, height = chart.winfo_width() - 6, chart.winfo_height() - 6
        if width < 4 or height < 4:
            return
        chart.create_line(3, height + 3, width + 3, height + 3, fill="#394062")
        for line in self.history.segments(key, self._now):
            points = [(3 + width * (1 - (self._now - stamp) / HISTORY_SECONDS),
                       3 + height * (1 - value / 100)) for stamp, value in line]
            if len(points) > 1:
                chart.create_line(points, fill=accent, width=2, joinstyle="round")
            x, y = points[-1]
            chart.create_oval(x - 2, y - 2, x + 2, y + 2, fill=accent, outline="")
