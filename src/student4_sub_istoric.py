"""Student 4 — Subscriber MQTT: Jurnal Istoric, Grafice Live & Export CSV."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from common.domain_logic import (
    TelemetryHistoryStore,
    monotone_cubic_interpolate,
    safe_float,
)
from common.mqtt_config import CROPS, DEFAULT_SUBSCRIBE_TOPIC, PARCELS
from common.ui_helpers import (
    HeaderBanner,
    MqttConnectionBar,
    MqttSubscriberSession,
    configure_style,
)

PARCEL_COLORS: dict[str, str] = {
    "Parcela A": "#0284c7",
    "Parcela B": "#16a34a",
    "Parcela C": "#9333ea",
}


class HistoryAnalyticsApp:
    """Aplicatie Subscriber pentru grafice fluide multi-parcela, statistici si export CSV."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Student 4 | Subscriber MQTT - Istoric, Grafice & Export CSV")
        self.root.geometry("1040x790")
        self.root.minsize(880, 680)
        configure_style(self.root)

        self.store = TelemetryHistoryStore(maxlen=600)
        self._redraw_job: str | None = None

        self._build_ui()
        self.session = MqttSubscriberSession(
            root=self.root,
            client_prefix="sub_istoric_s4",
            conn_bar=self.conn_bar,
            on_message_cb=self._on_mqtt_message,
            on_status_cb=self._set_status_line,
        )
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        HeaderBanner(
            self.root,
            title="SUBSCRIBER 3 — Istoric Telemetrie, Grafice & Export CSV (Student 4)",
            subtitle="Curbe fluide per parcela, prag dinamic din Publisher (sau manual) si export raport CSV.",
            accent_color="#7c3aed",
        ).pack(fill="x")

        main = ttk.Frame(self.root, padding=12)
        main.pack(fill="both", expand=True)

        self.conn_bar = MqttConnectionBar(
            main,
            default_topic=DEFAULT_SUBSCRIBE_TOPIC,
            topic_label="Topic abonare:",
            on_connect_click=lambda h, p, t: self.session.connect(h, p, t),
            on_disconnect_click=lambda: self.session.disconnect(),
        )
        self.conn_bar.pack(fill="x", pady=(0, 10))

        self._build_query_bar(main)
        self._build_chart_and_stats(main)
        self._build_table(main)

        self.status_line = tk.StringVar(value="Pregatit. Conectati-va la brokerul MQTT.")
        ttk.Label(main, textvariable=self.status_line, foreground="#475569").pack(anchor="w", pady=(6, 0))

    def _build_query_bar(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Specificul Interogarii & Optimizare Vizualizare", padding=10)
        frame.pack(fill="x", pady=(0, 10))

        self.parcel_filter = tk.StringVar(value="Toate")
        self.crop_filter = tk.StringVar(value="Toate")
        self.limit_var = tk.IntVar(value=30)
        self.metric_var = tk.StringVar(value="Umiditate (%)")
        self.use_pub_ref_var = tk.BooleanVar(value=True)
        self.ref_threshold = tk.StringVar(value="38.0")

        ttk.Label(frame, text="Parcela:").grid(row=0, column=0, padx=4, sticky="w")
        cb1 = ttk.Combobox(frame, textvariable=self.parcel_filter, values=["Toate", *PARCELS], state="readonly", width=12)
        cb1.grid(row=0, column=1, padx=(0, 10))
        cb1.bind("<<ComboboxSelected>>", lambda _e: self._refresh_views())

        ttk.Label(frame, text="Cultura:").grid(row=0, column=2, padx=4, sticky="w")
        cb2 = ttk.Combobox(frame, textvariable=self.crop_filter, values=["Toate", *CROPS], state="readonly", width=10)
        cb2.grid(row=0, column=3, padx=(0, 10))
        cb2.bind("<<ComboboxSelected>>", lambda _e: self._refresh_views())

        ttk.Label(frame, text="Ultimele N:").grid(row=0, column=4, padx=4, sticky="w")
        cb3 = ttk.Combobox(frame, textvariable=self.limit_var, values=[15, 30, 50, 100], state="readonly", width=6)
        cb3.grid(row=0, column=5, padx=(0, 10))
        cb3.bind("<<ComboboxSelected>>", lambda _e: self._refresh_views())

        ttk.Label(frame, text="Grafic:").grid(row=0, column=6, padx=4, sticky="w")
        cb4 = ttk.Combobox(
            frame,
            textvariable=self.metric_var,
            values=["Umiditate (%)", "Temperatura (°C)", "Ambele"],
            state="readonly",
            width=15,
        )
        cb4.grid(row=0, column=7, padx=(0, 10))
        cb4.bind("<<ComboboxSelected>>", lambda _e: self._refresh_views())

        ttk.Checkbutton(
            frame,
            text="Prag ref din Publisher",
            variable=self.use_pub_ref_var,
            command=self._on_ref_toggle,
        ).grid(row=0, column=8, padx=(0, 6))

        self.ref_spin = ttk.Spinbox(
            frame,
            from_=5,
            to=95,
            increment=1,
            textvariable=self.ref_threshold,
            width=6,
            command=self._refresh_views,
        )
        self.ref_spin.grid(row=0, column=9, padx=(0, 10))
        self.ref_spin.bind("<Return>", lambda _e: self._refresh_views())
        self.ref_spin.bind("<FocusOut>", lambda _e: self._refresh_views())
        self.ref_spin.bind("<KeyRelease>", lambda _e: self._schedule_redraw())

        ttk.Button(frame, text="Export CSV", style="Primary.TButton", command=self._export_csv).grid(row=0, column=10, padx=4)
        ttk.Button(frame, text="Reseteaza", command=self._clear_history).grid(row=0, column=11, padx=4)
        self.ref_spin.config(state="disabled" if self.use_pub_ref_var.get() else "normal")

    def _on_ref_toggle(self) -> None:
        self.ref_spin.config(state="disabled" if self.use_pub_ref_var.get() else "normal")
        self._refresh_views()

    def _build_chart_and_stats(self, parent: ttk.Frame) -> None:
        container = ttk.Frame(parent)
        container.pack(fill="both", expand=True, pady=(0, 10))
        container.columnconfigure(0, weight=1)
        container.rowconfigure(0, weight=1)

        self.fig = Figure(figsize=(8.2, 3.4), dpi=96, facecolor="#ffffff")
        self.fig.subplots_adjust(left=0.07, right=0.97, top=0.87, bottom=0.17)
        self.ax = self.fig.add_subplot(111)
        self.canvas = FigureCanvasTkAgg(self.fig, master=container)
        self.canvas.get_tk_widget().grid(row=0, column=0, sticky="nsew")

        self.stats_var = tk.StringVar(value="Citiri filtrate: 0  |  Umiditate (Min/Med/Max): -  |  Temp (Min/Med/Max): -")
        ttk.Label(container, textvariable=self.stats_var, font=("Segoe UI", 9, "bold"), foreground="#0f172a").grid(
            row=1, column=0, sticky="w", pady=(6, 0)
        )
        self._draw_empty_chart()

    def _build_table(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Tabel Ultimele Citiri Receptionate", padding=6)
        frame.pack(fill="both", expand=True)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        cols = ("timestamp", "seq", "parcel", "crop", "stage", "soil_humidity", "thresh_min", "valve", "air_temp", "tank_level")
        self.tree = ttk.Treeview(frame, columns=cols, show="headings", height=7)
        headers = {
            "timestamp": ("Ora", 122),
            "seq": ("#", 38),
            "parcel": ("Parcela", 80),
            "crop": ("Cultura", 66),
            "stage": ("Maturitate", 125),
            "soil_humidity": ("Umid %", 70),
            "thresh_min": ("Prag %", 68),
            "valve": ("Electrovalva", 84),
            "air_temp": ("Temp °C", 68),
            "tank_level": ("Rezervor %", 76),
        }
        for col, (title, width) in headers.items():
            self.tree.heading(col, text=title)
            self.tree.column(col, width=width, anchor="center")

        self.tree.grid(row=0, column=0, sticky="nsew")
        self.tree.tag_configure("even", background="#ffffff")
        self.tree.tag_configure("odd", background="#f8fafc")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)

    def _on_mqtt_message(self, _topic: str, payload: dict[str, Any]) -> None:
        self.store.add(payload)
        self._set_status_line(
            f"Primit #{payload['seq']} de la {payload['parcel']} ({payload['crop']}): "
            f"Umid={payload['soil_humidity']:.1f}% | Prag={payload.get('humidity_threshold_min', 38.0):.1f}% "
            f"| Valva={'PORNITA' if payload.get('valve_open') else 'OPRITA'}"
        )
        # Grupeaza rafalele de mesaje (A, B, C trimise simultan) intr-o singura redesenare fluida
        self._schedule_redraw()

    def _schedule_redraw(self) -> None:
        if self._redraw_job is not None:
            self.root.after_cancel(self._redraw_job)
        self._redraw_job = self.root.after(60, self._run_scheduled_redraw)

    def _run_scheduled_redraw(self) -> None:
        self._redraw_job = None
        self._refresh_views()

    def _refresh_views(self) -> None:
        limit = int(self.limit_var.get())
        parcel_f = self.parcel_filter.get()
        crop_f = self.crop_filter.get()
        query_limit = limit * 3 if parcel_f == "Toate" else limit
        items = self.store.query(parcel_filter=parcel_f, crop_filter=crop_f, limit=query_limit)

        stats = self.store.compute_stats(items)
        if stats["count"] == 0:
            self.stats_var.set("Citiri filtrate: 0  |  Umiditate (Min/Med/Max): -  |  Temp (Min/Med/Max): -")
            self._draw_empty_chart()
        else:
            self.stats_var.set(
                f"Citiri filtrate: {stats['count']}  |  "
                f"Umiditate: {stats['hum_min']}% / {stats['hum_avg']}% / {stats['hum_max']}%  |  "
                f"Temp: {stats['temp_min']}°C / {stats['temp_avg']}°C / {stats['temp_max']}°C"
            )
            self._draw_chart(items, per_parcel_limit=limit)

        for row_id in self.tree.get_children():
            self.tree.delete(row_id)
        for idx, item in enumerate(reversed(items[-limit:])):
            valve_txt = "PORNITA" if item.get("valve_open") else "OPRITA"
            tag = "even" if idx % 2 == 0 else "odd"
            self.tree.insert(
                "",
                "end",
                tags=(tag,),
                values=(
                    item["timestamp"],
                    item["seq"],
                    item["parcel"],
                    item["crop"],
                    item.get("plant_stage", "-"),
                    f"{item['soil_humidity']:.1f}",
                    f"{item.get('humidity_threshold_min', 38.0):.1f}",
                    valve_txt,
                    f"{item['air_temp']:.1f}",
                    f"{item['tank_level']:.1f}",
                ),
            )

    def _style_axes(self) -> None:
        self.ax.set_facecolor("#fafafa")
        self.ax.spines["top"].set_visible(False)
        self.ax.spines["right"].set_visible(False)
        self.ax.spines["left"].set_color("#cbd5e1")
        self.ax.spines["bottom"].set_color("#cbd5e1")
        self.ax.grid(True, linestyle="--", alpha=0.35, color="#cbd5e1")

    def _draw_empty_chart(self) -> None:
        self.ax.clear()
        self._style_axes()
        self.ax.set_title("Evolutie Telemetrie (in asteptare date MQTT...)", fontsize=10, color="#0f172a")
        self.ax.set_xlabel("Esantion", fontsize=9)
        self.ax.set_ylabel("Valoare", fontsize=9)
        self.ax.set_ylim(0, 100)
        self.canvas.draw_idle()

    def _draw_chart(self, items: list[dict[str, Any]], per_parcel_limit: int) -> None:
        self.ax.clear()
        self._style_axes()
        metric = self.metric_var.get()
        grouped: dict[str, list[dict[str, Any]]] = {}
        for item in items:
            grouped.setdefault(item["parcel"], []).append(item)
        for parcel in grouped:
            grouped[parcel] = grouped[parcel][-per_parcel_limit:]

        max_len = max((len(pts) for pts in grouped.values()), default=1)
        ref_series_for_timestamps: list[dict[str, Any]] = max(grouped.values(), key=len)

        if metric in ("Ambele", "Umiditate (%)"):
            for parcel, points in grouped.items():
                xs = [float(i) for i in range(1, len(points) + 1)]
                ys = [float(p["soil_humidity"]) for p in points]
                color = PARCEL_COLORS.get(parcel, "#0284c7")
                last_thresh = float(points[-1].get("humidity_threshold_min", 38.0))
                label = f"{parcel} Umid (prag {last_thresh:.0f}%)"

                smooth_x, smooth_y = monotone_cubic_interpolate(xs, ys, samples_per_segment=10)
                smooth_y = [max(0.0, min(100.0, val)) for val in smooth_y]
                self.ax.plot(smooth_x, smooth_y, color=color, linewidth=2.2, label=label, antialiased=True)
                self.ax.plot(xs, ys, linestyle="None", marker="o", markersize=3.5, color=color, alpha=0.85)

                if len(grouped) == 1:
                    self.ax.fill_between(smooth_x, 0.0, smooth_y, color=color, alpha=0.08)

                if self.use_pub_ref_var.get():
                    thresh_ys = [float(p.get("humidity_threshold_min", 38.0)) for p in points]
                    if len(grouped) == 1:
                        self.ax.step(
                            xs,
                            thresh_ys,
                            where="post",
                            color="#dc2626",
                            linestyle="--",
                            linewidth=1.5,
                            label=f"Prag Publisher ({thresh_ys[-1]:.1f}%)",
                        )
                    else:
                        self.ax.axhline(last_thresh, color=color, linestyle="--", linewidth=1.0, alpha=0.45)

            if not self.use_pub_ref_var.get():
                manual_ref = safe_float(self.ref_threshold.get(), 38.0, 5.0, 95.0)
                self.ax.axhline(
                    manual_ref,
                    color="#dc2626",
                    linestyle="--",
                    linewidth=1.5,
                    label=f"Prag manual ({manual_ref:.1f}%)",
                )

        if metric in ("Ambele", "Temperatura (°C)"):
            for parcel, points in grouped.items():
                xs = [float(i) for i in range(1, len(points) + 1)]
                ys = [float(p["air_temp"]) for p in points]
                color = PARCEL_COLORS.get(parcel, "#ea580c")
                smooth_x, smooth_y = monotone_cubic_interpolate(xs, ys, samples_per_segment=10)
                self.ax.plot(
                    smooth_x,
                    smooth_y,
                    color=color if metric == "Temperatura (°C)" else "#ea580c",
                    linestyle="-" if metric == "Temperatura (°C)" else ":",
                    linewidth=2.0,
                    label=f"{parcel} Temp (°C)",
                    antialiased=True,
                )
                self.ax.plot(xs, ys, linestyle="None", marker="s", markersize=3.0, alpha=0.75)

        if metric == "Temperatura (°C)":
            self.ax.set_ylim(-5, 48)
            self.ax.set_ylabel("Temperatura (°C)")
        else:
            self.ax.set_ylim(0, 105)
            self.ax.set_ylabel("Umiditate (%) / Valoare")

        self.ax.set_xlim(0.7, max(2.0, float(max_len)) + 0.3)
        step = max(1, max_len // 6)
        ticks = list(range(1, max_len + 1, step))
        labels = [
            ref_series_for_timestamps[t - 1]["timestamp"].split(" ")[-1]
            for t in ticks
            if t - 1 < len(ref_series_for_timestamps)
        ]
        self.ax.set_xticks(ticks[: len(labels)])
        self.ax.set_xticklabels(labels, fontsize=8)

        self.ax.set_title(f"Evolutie {self.parcel_filter.get()} / {self.crop_filter.get()}", fontsize=10, color="#0f172a")
        self.ax.set_xlabel("Ora citirii", fontsize=9)
        self.ax.legend(loc="upper right", fontsize=8, ncol=2, framealpha=0.92, edgecolor="#cbd5e1")
        self.canvas.draw_idle()

    def _export_csv(self) -> None:
        items = self.store.query(
            parcel_filter=self.parcel_filter.get(),
            crop_filter=self.crop_filter.get(),
            limit=0,
        )
        if not items:
            messagebox.showinfo("Export CSV", "Nu exista date filtrate pentru export.")
            return

        path = filedialog.asksaveasfilename(
            title="Salveaza raport telemetrie CSV",
            defaultextension=".csv",
            filetypes=[("Fisiere CSV", "*.csv")],
            initialfile="raport_irigare_cereale.csv",
        )
        if not path:
            return
        count = self.store.export_csv(path, items)
        messagebox.showinfo("Export reusit", f"Au fost exportate {count} inregistrari in:\n{path}")

    def _clear_history(self) -> None:
        self.store.clear()
        self._refresh_views()
        self._set_status_line("Istoric resetat.")

    def _set_status_line(self, msg: str) -> None:
        self.status_line.set(msg)

    def _on_close(self) -> None:
        if self._redraw_job is not None:
            self.root.after_cancel(self._redraw_job)
        self.session.disconnect(silent=True)
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    HistoryAnalyticsApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
