"""Student 3 — Subscriber MQTT: Monitor Stare Cultura & Alerte Agronomice."""

from __future__ import annotations

import tkinter as tk
from datetime import datetime
from tkinter import ttk
from typing import Any

from common.domain_logic import evaluate_crop_status, safe_float
from common.mqtt_config import CROPS, DEFAULT_SUBSCRIBE_TOPIC, PARCELS, matches_filter
from common.ui_helpers import (
    HeaderBanner,
    MqttConnectionBar,
    MqttSubscriberSession,
    configure_style,
)


class CropMonitorApp:
    """Aplicatie Subscriber pentru monitorizarea gradului de irigare si generarea alertelor."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Student 3 | Subscriber MQTT - Monitor Grad Irigare & Alerte")
        self.root.geometry("1000x760")
        self.root.minsize(860, 660)
        configure_style(self.root)

        self.parcel_cards: dict[str, dict[str, Any]] = {}
        self.last_levels: dict[str, str] = {}

        self._build_ui()
        self.session = MqttSubscriberSession(
            root=self.root,
            client_prefix="sub_monitor_s3",
            conn_bar=self.conn_bar,
            on_message_cb=self._on_mqtt_message,
            on_status_cb=lambda msg: self._append_alert("INFO", msg),
        )
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        HeaderBanner(
            self.root,
            title="SUBSCRIBER 2 — Monitor Stare Cultura & Alerte (Student 3)",
            subtitle="Carduri live per parcela, praguri din Publisher sau locale, stres hidric si diagnostic.",
            accent_color="#d97706",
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

        self._build_filter_bar(main)
        self._build_cards_panel(main)
        self._build_alerts_panel(main)

    def _build_filter_bar(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Specificul Interogarii & Praguri Evaluare", padding=10)
        frame.pack(fill="x", pady=(0, 10))

        self.parcel_filter = tk.StringVar(value="Toate")
        self.crop_filter = tk.StringVar(value="Toate")
        self.use_pub_thresh_var = tk.BooleanVar(value=True)
        self.drought_thresh = tk.StringVar(value="30.0")
        self.optimal_thresh = tk.StringVar(value="38.0")
        self.excess_thresh = tk.StringVar(value="80.0")
        self.heat_thresh = tk.StringVar(value="33.0")
        self.show_ok_var = tk.BooleanVar(value=False)
        self.only_changes_var = tk.BooleanVar(value=True)

        ttk.Label(frame, text="Parcela:").grid(row=0, column=0, sticky="w", padx=4)
        ttk.Combobox(frame, textvariable=self.parcel_filter, values=["Toate", *PARCELS], state="readonly", width=12).grid(
            row=0, column=1, padx=(0, 10)
        )

        ttk.Label(frame, text="Cultura:").grid(row=0, column=2, sticky="w", padx=4)
        ttk.Combobox(frame, textvariable=self.crop_filter, values=["Toate", *CROPS], state="readonly", width=10).grid(
            row=0, column=3, padx=(0, 10)
        )

        ttk.Label(frame, text="Seceta < (%):").grid(row=0, column=4, sticky="w", padx=4)
        self.s_drought = ttk.Spinbox(frame, from_=5, to=50, textvariable=self.drought_thresh, width=5)
        self.s_drought.grid(row=0, column=5, padx=(0, 8))

        ttk.Label(frame, text="Optim >= (%):").grid(row=0, column=6, sticky="w", padx=4)
        self.s_opt = ttk.Spinbox(frame, from_=25, to=70, textvariable=self.optimal_thresh, width=5)
        self.s_opt.grid(row=0, column=7, padx=(0, 8))

        ttk.Label(frame, text="Exces > (%):").grid(row=0, column=8, sticky="w", padx=4)
        self.s_exc = ttk.Spinbox(frame, from_=60, to=99, textvariable=self.excess_thresh, width=5)
        self.s_exc.grid(row=0, column=9, padx=(0, 8))

        ttk.Label(frame, text="Canicula >= (°C):").grid(row=0, column=10, sticky="w", padx=4)
        self.s_heat = ttk.Spinbox(frame, from_=25, to=45, textvariable=self.heat_thresh, width=5)
        self.s_heat.grid(row=0, column=11, padx=(0, 8))

        ttk.Checkbutton(
            frame,
            text="Foloseste pragurile din Publisher",
            variable=self.use_pub_thresh_var,
            command=self._sync_spinboxes,
        ).grid(row=1, column=0, columnspan=4, sticky="w", pady=(6, 0), padx=4)

        ttk.Checkbutton(frame, text="Logheaza doar schimbarile de stare", variable=self.only_changes_var).grid(
            row=1, column=4, columnspan=4, sticky="w", pady=(6, 0), padx=4
        )
        ttk.Checkbutton(frame, text="Include si starile OPTIME", variable=self.show_ok_var).grid(
            row=1, column=8, columnspan=4, sticky="w", pady=(6, 0), padx=4
        )
        self._sync_spinboxes()

    def _sync_spinboxes(self) -> None:
        state = "disabled" if self.use_pub_thresh_var.get() else "normal"
        for widget in (self.s_drought, self.s_opt, self.s_exc, self.s_heat):
            widget.config(state=state)

    def _build_cards_panel(self, parent: ttk.Frame) -> None:
        container = ttk.LabelFrame(parent, text="Gradul de Irigare per Parcela (Live)", padding=10)
        container.pack(fill="x", pady=(0, 10))

        for col, parcel in enumerate(PARCELS):
            container.columnconfigure(col, weight=1, uniform="cards")
            card = tk.Frame(container, bg="#ffffff", highlightbackground="#cbd5e1", highlightthickness=1, padx=12, pady=10)
            card.grid(row=0, column=col, sticky="nsew", padx=6)

            top_row = tk.Frame(card, bg="#ffffff")
            top_row.pack(fill="x")
            tk.Label(top_row, text=parcel, bg="#ffffff", fg="#0f172a", font=("Segoe UI", 11, "bold"), anchor="w").pack(
                side="left"
            )
            valve_lbl = tk.Label(top_row, text="VALVA OPRITA", bg="#64748b", fg="#ffffff", font=("Segoe UI", 7, "bold"), padx=6, pady=2)
            valve_lbl.pack(side="right")

            badge = tk.Label(card, text="FARA DATE", bg="#64748b", fg="#ffffff", font=("Segoe UI", 9, "bold"), pady=5)
            badge.pack(fill="x", pady=(6, 6))

            bar = ttk.Progressbar(card, maximum=100, value=0, style="Green.Horizontal.TProgressbar")
            bar.pack(fill="x", pady=(0, 6))

            crop_lbl = tk.Label(card, text="Cultura: -  |  Sol: -", bg="#ffffff", fg="#334155", anchor="w", wraplength=260, justify="left")
            crop_lbl.pack(fill="x")

            metrics_lbl = tk.Label(
                card, text="Umiditate: - %  |  Temp: - °C", bg="#ffffff", fg="#0f172a", font=("Segoe UI", 9, "bold"), anchor="w"
            )
            metrics_lbl.pack(fill="x", pady=2)

            thresh_lbl = tk.Label(card, text="Prag tinta: -  |  Actualizat: -", bg="#ffffff", fg="#475569", font=("Segoe UI", 8), anchor="w")
            thresh_lbl.pack(fill="x")

            stress_lbl = tk.Label(card, text="Indice stres hidric: - / 100", bg="#ffffff", fg="#475569", anchor="w")
            stress_lbl.pack(fill="x", pady=(2, 0))

            rec_lbl = tk.Label(
                card,
                text="Recomandare: in asteptare telemetrie...",
                bg="#ffffff",
                fg="#475569",
                wraplength=260,
                justify="left",
                anchor="w",
            )
            rec_lbl.pack(fill="x", pady=(4, 0))

            self.parcel_cards[parcel] = {
                "valve": valve_lbl,
                "badge": badge,
                "bar": bar,
                "crop": crop_lbl,
                "metrics": metrics_lbl,
                "thresh": thresh_lbl,
                "stress": stress_lbl,
                "rec": rec_lbl,
            }

    def _build_alerts_panel(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Flux Alerte & Diagnostic Agronomic", padding=8)
        frame.pack(fill="both", expand=True)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        self.alert_text = tk.Text(
            frame, height=10, wrap="word", font=("Consolas", 9), state="disabled", bg="#0f172a", fg="#f8fafc"
        )
        self.alert_text.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.alert_text.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.alert_text.configure(yscrollcommand=scroll.set)

        self.alert_text.tag_configure("CRITIC", foreground="#f87171")
        self.alert_text.tag_configure("AVERTIZARE", foreground="#fbbf24")
        self.alert_text.tag_configure("EXCES", foreground="#60a5fa")
        self.alert_text.tag_configure("OPTIM", foreground="#4ade80")
        self.alert_text.tag_configure("INFO", foreground="#cbd5e1")

        ttk.Button(frame, text="Curata alerte", command=self._clear_alerts).grid(row=1, column=0, sticky="e", pady=(6, 0))

    def _on_mqtt_message(self, _topic: str, payload: dict[str, Any]) -> None:
        if not matches_filter(payload, self.parcel_filter.get(), self.crop_filter.get()):
            return

        pub_min = float(payload["humidity_threshold_min"])
        pub_max = float(payload["humidity_threshold_max"])
        pub_heat = float(payload["heat_threshold"])

        if self.use_pub_thresh_var.get():
            opt_min = pub_min
            drought_t = max(5.0, round(pub_min - 8.0, 1))
            excess_t = min(98.0, round(pub_max + 15.0, 1))
            heat_t = pub_heat
            self.drought_thresh.set(f"{drought_t:.1f}")
            self.optimal_thresh.set(f"{opt_min:.1f}")
            self.excess_thresh.set(f"{excess_t:.1f}")
            self.heat_thresh.set(f"{heat_t:.1f}")
        else:
            drought_t = safe_float(self.drought_thresh.get(), 30.0, 5.0, 50.0)
            opt_min = safe_float(self.optimal_thresh.get(), 38.0, 15.0, 75.0)
            excess_t = safe_float(self.excess_thresh.get(), 80.0, 50.0, 99.0)
            heat_t = safe_float(self.heat_thresh.get(), 33.0, 20.0, 45.0)

        assessment = evaluate_crop_status(
            soil_humidity=float(payload["soil_humidity"]),
            air_temp=float(payload["air_temp"]),
            rain_mm=float(payload["rain_mm"]),
            drought_threshold=drought_t,
            optimal_min=opt_min,
            excess_threshold=excess_t,
            heat_threshold=heat_t,
        )

        parcel = payload["parcel"]
        if parcel in self.parcel_cards:
            card = self.parcel_cards[parcel]
            if payload.get("valve_open"):
                card["valve"].config(text="IRIGARE ACTIVA", bg="#16a34a")
            else:
                card["valve"].config(text="VALVA OPRITA", bg="#475569")

            card["badge"].config(text=f"{assessment.level}: {assessment.title}", bg=assessment.color)
            card["bar"]["value"] = max(0.0, min(100.0, float(payload["soil_humidity"])))
            card["crop"].config(
                text=f"{payload['crop']} ({payload.get('plant_stage', '-')})  |  Sol: {payload['soil_type']}  |  Ploaie: {payload['rain_mm']:.1f} mm/h"
            )
            card["metrics"].config(text=f"Umiditate: {payload['soil_humidity']:.1f}%  |  Temp: {payload['air_temp']:.1f}°C")
            card["thresh"].config(
                text=f"Prag Publisher: {pub_min:.0f}%–{pub_max:.0f}%  |  Ora: {payload['timestamp'].split(' ')[-1]}"
            )
            card["stress"].config(text=f"Indice stres hidric: {assessment.stress_index} / 100")
            card["rec"].config(text=f"Recomandare: {assessment.recommendation}")

        prev_level = self.last_levels.get(parcel)
        self.last_levels[parcel] = assessment.level
        level_changed = prev_level != assessment.level

        should_log = (assessment.level != "OPTIM" or self.show_ok_var.get()) and (
            not self.only_changes_var.get() or level_changed
        )
        if should_log:
            msg = (
                f"[{assessment.level}] {parcel} ({payload['crop']}) -> "
                f"Umid={payload['soil_humidity']:.1f}% (Prag {opt_min:.0f}%), Temp={payload['air_temp']:.1f}°C | {assessment.recommendation}"
            )
            self._append_alert(assessment.level, msg)

    def _append_alert(self, tag: str, text: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.alert_text.configure(state="normal")
        self.alert_text.insert("1.0", f"{ts} | {text}\n", tag)
        lines = int(self.alert_text.index("end-1c").split(".")[0])
        if lines > 150:
            self.alert_text.delete("151.0", "end")
        self.alert_text.configure(state="disabled")

    def _clear_alerts(self) -> None:
        self.alert_text.configure(state="normal")
        self.alert_text.delete("1.0", "end")
        self.alert_text.configure(state="disabled")

    def _on_close(self) -> None:
        self.session.disconnect(silent=True)
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    CropMonitorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
