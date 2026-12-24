"""Compact Tk view of the existing samples. No polling, disk access or saved history."""
import tkinter as tk

from activity_charts import ActivityHistory, ActivityPlot


_LINES = (("CPU", "cpu_temp", "cpu_load", "#82b5ff"),
          ("GPU", "gpu_temp", "gpu_load", "#c99bff"),
          ("RAM", "ram_gb", "ram_pct", "#67e8f9"))
_BACKGROUND = "#1a1a2e"


class CompactView(tk.Frame):
    def __init__(self, parent):
        super().__init__(parent, bg=_BACKGROUND, padx=4, pady=2)
        self.history = ActivityHistory()
        self.values = {}
        self.charts = {}
        self.columnconfigure(1, weight=1)
        value_font = ("Segoe UI", 9)
        for index, (name, metric, key, accent) in enumerate(_LINES):
            tk.Label(self, text=name, bg=_BACKGROUND, fg=accent, font=("Segoe UI", 9, "bold"),
                     anchor="w").grid(row=2 * index, column=0, sticky="w", pady=2)
            chart = ActivityPlot(self, self.history, key, width=60, height=12)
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
        for chart in self.charts.values():
            chart.render(now)
