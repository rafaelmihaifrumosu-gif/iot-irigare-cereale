"""Student 2 — Subscriber MQTT: Controler Irigare & Electrovalve (Efectuarea irigarii)."""

from __future__ import annotations

import tkinter as tk
from datetime import datetime
from tkinter import ttk
from typing import Any

from common.domain_logic import IrrigationControllerState, safe_float
from common.mqtt_config import (
    CROP_PROFILES,
    CROPS,
    DEFAULT_SUBSCRIBE_TOPIC,
    PARCELS,
    matches_filter,
)
from common.ui_helpers import (
    HeaderBanner,
    MqttConnectionBar,
    MqttSubscriberSession,
    configure_style,
)


class IrrigationControllerApp:
    """Aplicatie Subscriber pentru controlul electrovalvelor si pompelor pe fiecare parcela."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Student 2 | Subscriber MQTT - Controler Irigare & Electrovalve")
        self.root.geometry("960x750")
        self.root.minsize(820, 660)
        configure_style(self.root)

        self.parcel_states: dict[str, IrrigationControllerState] = {
            parcel: IrrigationControllerState() for parcel in PARCELS
        }
        self.parcel_badges: dict[str, dict[str, tk.Label]] = {}
        self.manual_pump_var = tk.BooleanVar(value=False)

        self._build_ui()
        self.session = MqttSubscriberSession(
            root=self.root,
            client_prefix="sub_irigare_s2",
            conn_bar=self.conn_bar,
            on_message_cb=self._on_mqtt_message,
            on_status_cb=self._append_log,
        )
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        HeaderBanner(
            self.root,
            title="SUBSCRIBER 1 — Controler Irigare & Electrovalve (Student 2)",
            subtitle="Sincronizat cu pragurile Publisher-ului sau cu override local; monitorizeaza fiecare electrovalva.",
            accent_color="#0284c7",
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

        body = ttk.Frame(main)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1, minsize=410, uniform="sub2cols")
        body.columnconfigure(1, weight=1, minsize=410, uniform="sub2cols")
        body.rowconfigure(2, weight=1)

        self._build_rules_panel(body)
        self._build_actuator_panel(body)
        self._build_parcel_strip(body)
        self._build_log_panel(body)

    def _build_rules_panel(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Specificul Interogarii & Reguli Irigare", padding=12)
        frame.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=(0, 10))
        frame.columnconfigure(1, weight=1)

        self.parcel_filter = tk.StringVar(value="Toate")
        self.crop_filter = tk.StringVar(value="Toate")
        self.follow_publisher_var = tk.BooleanVar(value=True)
        self.start_thresh = tk.StringVar(value="38.0")
        self.stop_thresh = tk.StringVar(value="65.0")
        self.flow_rate = tk.StringVar(value="25.0")
        self.mode_var = tk.StringVar(value="Automat")

        ttk.Label(frame, text="Filtru parcela:").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Combobox(frame, textvariable=self.parcel_filter, values=["Toate", *PARCELS], state="readonly").grid(
            row=0, column=1, sticky="ew", pady=3
        )

        ttk.Label(frame, text="Filtru cultura:").grid(row=1, column=0, sticky="w", pady=3)
        ttk.Combobox(frame, textvariable=self.crop_filter, values=["Toate", *CROPS], state="readonly").grid(
            row=1, column=1, sticky="ew", pady=3
        )

        ttk.Checkbutton(
            frame,
            text="Preia pragurile si modul din mesajul Publisher",
            variable=self.follow_publisher_var,
            command=self._sync_threshold_inputs,
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 4))

        ttk.Label(frame, text="Prag pornire local (%):").grid(row=3, column=0, sticky="w", pady=3)
        self.start_spin = ttk.Spinbox(frame, from_=5, to=80, increment=1, textvariable=self.start_thresh, width=10)
        self.start_spin.grid(row=3, column=1, sticky="w", pady=3)

        ttk.Label(frame, text="Prag oprire local (%):").grid(row=4, column=0, sticky="w", pady=3)
        self.stop_spin = ttk.Spinbox(frame, from_=20, to=98, increment=1, textvariable=self.stop_thresh, width=10)
        self.stop_spin.grid(row=4, column=1, sticky="w", pady=3)

        ttk.Label(frame, text="Debit local (L/min):").grid(row=5, column=0, sticky="w", pady=3)
        self.flow_spin = ttk.Spinbox(frame, from_=5, to=200, increment=5, textvariable=self.flow_rate, width=10)
        self.flow_spin.grid(row=5, column=1, sticky="w", pady=3)

        ttk.Button(
            frame,
            text="Incarca profil recomandat pentru cultura filtrata",
            style="Primary.TButton",
            command=self._load_crop_defaults,
        ).grid(row=6, column=0, columnspan=2, sticky="ew", pady=(6, 6))

        mode_box = ttk.Frame(frame)
        mode_box.grid(row=7, column=0, columnspan=2, sticky="ew", pady=3)
        ttk.Label(mode_box, text="Mod control:").pack(side="left", padx=(0, 8))
        ttk.Radiobutton(mode_box, text="Automat", variable=self.mode_var, value="Automat", command=self._sync_manual_btn).pack(
            side="left", padx=4
        )
        ttk.Radiobutton(mode_box, text="Manual", variable=self.mode_var, value="Manual", command=self._sync_manual_btn).pack(
            side="left", padx=4
        )

        self.manual_btn = ttk.Button(
            frame,
            text="Comuta Pompa Manual (PORNIT/OPRIT)",
            command=self._toggle_manual_pump,
            state="disabled",
        )
        self.manual_btn.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        self._sync_threshold_inputs()

    def _build_actuator_panel(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Stare Curenta Pompa & Electrovalva", padding=12)
        frame.grid(row=0, column=1, sticky="nsew", pady=(0, 10))

        self.pump_banner = tk.Label(
            frame,
            text="ELECTROVALVA: OPRITA",
            bg="#475569",
            fg="#ffffff",
            font=("Segoe UI", 12, "bold"),
            pady=12,
        )
        self.pump_banner.pack(fill="x", pady=(0, 10))

        self.last_source_var = tk.StringVar(value="Ultima citire: -")
        self.humidity_var = tk.StringVar(value="Umiditate sol: - %")
        self.tank_var = tk.StringVar(value="Rezervor apa: - %")
        self.liters_var = tk.StringVar(value="Consum total ferma: 0.00 L  |  Cicluri: 0")
        self.reason_var = tk.StringVar(value="Motiv: In asteptare date senzori...")

        ttk.Label(frame, textvariable=self.last_source_var, font=("Segoe UI", 9, "bold"), wraplength=410).pack(anchor="w", pady=2)
        ttk.Label(frame, textvariable=self.humidity_var).pack(anchor="w", pady=(6, 2))
        self.hum_progress = ttk.Progressbar(frame, maximum=100, value=0, style="Green.Horizontal.TProgressbar")
        self.hum_progress.pack(fill="x", pady=(0, 8))

        ttk.Label(frame, textvariable=self.tank_var).pack(anchor="w", pady=(4, 2))
        self.tank_progress = ttk.Progressbar(frame, maximum=100, value=0)
        self.tank_progress.pack(fill="x", pady=(0, 10))

        ttk.Label(frame, textvariable=self.liters_var, font=("Segoe UI", 9, "bold"), foreground="#0369a1").pack(
            anchor="w", pady=4
        )
        ttk.Label(frame, textvariable=self.reason_var, wraplength=410, foreground="#334155").pack(anchor="w", pady=(4, 0))

    def _build_parcel_strip(self, parent: ttk.Frame) -> None:
        strip = ttk.LabelFrame(parent, text="Stare Electrovalve per Parcela", padding=8)
        strip.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 10))

        for col, parcel in enumerate(PARCELS):
            strip.columnconfigure(col, weight=1, uniform="sub2strip")
            box = tk.Frame(strip, bg="#ffffff", highlightbackground="#cbd5e1", highlightthickness=1, padx=10, pady=7)
            box.grid(row=0, column=col, sticky="ew", padx=4)

            top = tk.Frame(box, bg="#ffffff")
            top.pack(fill="x")
            tk.Label(top, text=parcel, bg="#ffffff", fg="#0f172a", font=("Segoe UI", 9, "bold"), anchor="w").pack(side="left")
            badge = tk.Label(top, text="OPRITA", bg="#475569", fg="#ffffff", font=("Segoe UI", 8, "bold"), padx=6, pady=2)
            badge.pack(side="right")

            info = tk.Label(box, text="- % | 0.0 L", bg="#ffffff", fg="#475569", font=("Segoe UI", 8), anchor="w")
            info.pack(fill="x", pady=(4, 0))

            self.parcel_badges[parcel] = {"info": info, "badge": badge}

    def _build_log_panel(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Jurnal Comenzi & Evenimente Irigare", padding=8)
        frame.grid(row=2, column=0, columnspan=2, sticky="nsew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        self.log_text = tk.Text(
            frame, height=8, wrap="word", font=("Consolas", 9), state="disabled", bg="#0f172a", fg="#e2e8f0"
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.log_text.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=scroll.set)
        ttk.Button(frame, text="Curata jurnal", command=self._clear_log).grid(row=1, column=0, sticky="e", pady=(6, 0))

    def _sync_threshold_inputs(self) -> None:
        state = "disabled" if self.follow_publisher_var.get() else "normal"
        self.start_spin.config(state=state)
        self.stop_spin.config(state=state)
        self.flow_spin.config(state=state)

    def _load_crop_defaults(self) -> None:
        self.follow_publisher_var.set(False)
        self._sync_threshold_inputs()
        crop = self.crop_filter.get()
        if crop in CROP_PROFILES:
            prof = CROP_PROFILES[crop]
            self.start_thresh.set(f"{prof['min_humidity']:.1f}")
            self.stop_thresh.set(f"{prof['max_humidity']:.1f}")
            self._append_log(f"Praguri locale incarcate pentru {crop}: {prof['min_humidity']}% - {prof['max_humidity']}%.")
        else:
            self.start_thresh.set("38.0")
            self.stop_thresh.set("65.0")
            self._append_log("Aplicate praguri locale standard (38% - 65%).")

    def _sync_manual_btn(self) -> None:
        state = "normal" if self.mode_var.get() == "Manual" else "disabled"
        self.manual_btn.config(state=state)

    def _toggle_manual_pump(self) -> None:
        self.manual_pump_var.set(not self.manual_pump_var.get())
        target = self.parcel_filter.get() if self.parcel_filter.get() in self.parcel_states else PARCELS[0]
        ctrl = self.parcel_states[target]
        start_t = safe_float(self.start_thresh.get(), 38.0, 5.0, 80.0)
        stop_t = safe_float(self.stop_thresh.get(), 65.0, 15.0, 98.0)
        flow = safe_float(self.flow_rate.get(), 25.0, 5.0, 200.0)
        decision = ctrl.evaluate(
            soil_humidity=self.hum_progress["value"],
            tank_level=self.tank_progress["value"] or 50.0,
            start_threshold=start_t,
            stop_threshold=stop_t,
            mode="Manual",
            flow_rate_lpm=flow,
            manual_pump_on=self.manual_pump_var.get(),
        )
        self._render_decision(target, decision.pump_on, decision.reason)
        self._append_log(f"[{target}] Comanda manuala -> {decision.reason}")

    def _on_mqtt_message(self, topic: str, payload: dict[str, Any]) -> None:
        if not matches_filter(payload, self.parcel_filter.get(), self.crop_filter.get()):
            return

        parcel = payload["parcel"]
        ctrl = self.parcel_states.setdefault(parcel, IrrigationControllerState())

        if self.follow_publisher_var.get():
            start_t = float(payload["humidity_threshold_min"])
            stop_t = float(payload["humidity_threshold_max"])
            flow = float(payload["flow_rate_lpm"])
            mode = "Manual" if self.mode_var.get() == "Manual" else str(payload.get("irrigation_mode", "Automat"))
            if self.parcel_filter.get() == parcel or self.parcel_filter.get() == "Toate":
                self.start_thresh.set(f"{start_t:.1f}")
                self.stop_thresh.set(f"{stop_t:.1f}")
                self.flow_rate.set(f"{flow:.1f}")
        else:
            start_t = safe_float(self.start_thresh.get(), 38.0, 5.0, 80.0)
            stop_t = safe_float(self.stop_thresh.get(), 65.0, 15.0, 98.0)
            flow = safe_float(self.flow_rate.get(), 25.0, 5.0, 200.0)
            mode = self.mode_var.get()

        humidity = float(payload["soil_humidity"])
        tank = float(payload["tank_level"])

        decision = ctrl.evaluate(
            soil_humidity=humidity,
            tank_level=tank,
            start_threshold=start_t,
            stop_threshold=stop_t,
            mode=mode,
            flow_rate_lpm=flow,
            interval_sec=2.0,
            manual_pump_on=self.manual_pump_var.get(),
        )

        self.last_source_var.set(
            f"Ultima citire #{payload['seq']}: {parcel} ({payload['crop']} - {payload.get('plant_stage', '-')}, sol {payload['soil_type']}) | Trend: {ctrl.humidity_trend}"
        )
        self.humidity_var.set(
            f"Umiditate sol: {humidity:.1f}% (Prag pornire {start_t:.1f}% / oprire {stop_t:.1f}%)"
        )
        self.hum_progress["value"] = max(0.0, min(100.0, humidity))
        self.tank_var.set(f"Rezervor apa: {tank:.1f}%")
        self.tank_progress["value"] = max(0.0, min(100.0, tank))
        self._render_decision(parcel, decision.pump_on, decision.reason)

        if parcel in self.parcel_badges:
            self.parcel_badges[parcel]["info"].config(
                text=f"{humidity:.1f}% (Prag {start_t:.0f}-{stop_t:.0f}%) | {ctrl.total_liters:.1f} L"
            )
            if decision.pump_on:
                self.parcel_badges[parcel]["badge"].config(text="PORNITA", bg="#16a34a")
            else:
                self.parcel_badges[parcel]["badge"].config(text="OPRITA", bg="#475569")

        prefix = "[SCHIMBARE STARE] " if decision.action_changed else ""
        self._append_log(f"{prefix}{parcel} ({payload['crop']}) | Umid={humidity:.1f}% [{ctrl.humidity_trend}] -> {decision.reason}")

    def _render_decision(self, parcel: str, pump_on: bool, reason: str) -> None:
        if pump_on:
            self.pump_banner.config(text=f"{parcel}: ELECTROVALVA PORNITA (IRIGARE)", bg="#16a34a")
        else:
            self.pump_banner.config(text=f"{parcel}: ELECTROVALVA OPRITA", bg="#475569")

        total_liters = round(sum(s.total_liters for s in self.parcel_states.values()), 2)
        total_cycles = sum(s.cycles_count for s in self.parcel_states.values())
        self.liters_var.set(f"Consum total ferma: {total_liters:.2f} L  |  Cicluri pornire: {total_cycles}")
        self.reason_var.set(f"Motiv: {reason}")

    def _append_log(self, text: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("1.0", f"{ts} | {text}\n")
        lines = int(self.log_text.index("end-1c").split(".")[0])
        if lines > 120:
            self.log_text.delete("121.0", "end")
        self.log_text.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _on_close(self) -> None:
        self.session.disconnect(silent=True)
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    IrrigationControllerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
