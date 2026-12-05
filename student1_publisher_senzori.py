"""Student 1 — Aplicatie Publisher MQTT: Control Praguri, Conditii Camp & Simulator Senzori."""

from __future__ import annotations

import queue
import random
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

from common.domain_logic import ParcelSimulationState, safe_float
from common.mqtt_config import (
    BASE_TOPIC,
    CROPS,
    IRRIGATION_MODES,
    PARCELS,
    PLANT_STAGES,
    SOIL_TYPES,
    build_telemetry_payload,
    create_mqtt_client,
    make_topic,
    serialize_payload,
)
from common.ui_helpers import HeaderBanner, MqttConnectionBar, configure_style


class SensorPublisherApp:
    """Interfata grafica pentru Publisher: controleaza pragurile si simuleaza fizica parcelelor."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Student 1 | Publisher MQTT - Control Praguri & Camp Cereale")
        self.root.geometry("1080x810")
        self.root.minsize(960, 720)
        configure_style(self.root)

        self.client = None
        self.connected = False
        self.seq = 0
        self.auto_job: str | None = None
        self.auto_running = False
        self.ui_queue: queue.Queue[tuple[str, str]] = queue.Queue()

        self.parcel_states: dict[str, ParcelSimulationState] = {
            parcel: ParcelSimulationState.create_default(parcel) for parcel in PARCELS
        }
        self.active_parcel = PARCELS[0]
        self._loading_parcel = False
        self._entry_updaters: list[tuple[tk.DoubleVar, tk.StringVar]] = []
        self._overview_badges: dict[str, tk.Label] = {}

        self._build_ui()
        self._load_parcel_to_ui(self.active_parcel)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(150, self._poll_ui_queue)

    def _build_ui(self) -> None:
        HeaderBanner(
            self.root,
            title="PUBLISHER MQTT — Control Praguri & Camp Cereale (Student 1)",
            subtitle="Seteaza pragurile optime per planta si maturitate, controleaza meteo si publica unidirectional.",
            accent_color="#16a34a",
        ).pack(fill="x")

        main = ttk.Frame(self.root, padding=12)
        main.pack(fill="both", expand=True)

        self.conn_bar = MqttConnectionBar(
            main,
            default_topic=BASE_TOPIC,
            topic_label="Topic baza:",
            on_connect_click=self._connect_mqtt,
            on_disconnect_click=self._disconnect_mqtt,
            default_host_broker=True,
        )
        self.conn_bar.pack(fill="x", pady=(0, 10))

        body = ttk.Frame(main)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=11, minsize=510, uniform="pubcols")
        body.columnconfigure(1, weight=9, minsize=400, uniform="pubcols")
        body.rowconfigure(2, weight=1)

        self._build_parcel_and_thresholds(body)
        self._build_environment_and_tx(body)
        self._build_overview_strip(body)
        self._build_log_panel(body)

    def _build_parcel_and_thresholds(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Configurare Parcela, Cultura & Praguri Irigare", padding=12)
        frame.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=(0, 8))
        frame.columnconfigure(1, weight=1)

        self.parcel_var = tk.StringVar(value=self.active_parcel)
        self.crop_var = tk.StringVar()
        self.stage_var = tk.StringVar()
        self.soil_type_var = tk.StringVar()
        self.auto_crop_profile_var = tk.BooleanVar(value=True)

        self.thresh_min_var = tk.DoubleVar()
        self.thresh_max_var = tk.DoubleVar()
        self.heat_thresh_var = tk.DoubleVar()
        self.flow_rate_var = tk.DoubleVar()
        self.irrigation_mode_var = tk.StringVar()

        self.live_title_var = tk.StringVar(value="Parcela A • Grau (Infratire / Crestere)")
        self.live_humidity_var = tk.StringVar(value="Umiditate sol: 44.0%  •  Evaporare / repaus")
        self.live_valve_var = tk.StringVar(value="ELECTROVALVA: OPRITA")
        self.topic_preview_var = tk.StringVar()

        ttk.Label(frame, text="Parcela selectata:").grid(row=0, column=0, sticky="w", pady=3)
        parcel_cb = ttk.Combobox(frame, textvariable=self.parcel_var, values=PARCELS, state="readonly", width=18)
        parcel_cb.grid(row=0, column=1, sticky="w", pady=3, padx=(6, 0))
        parcel_cb.bind("<<ComboboxSelected>>", self._on_parcel_changed)

        ttk.Label(frame, text="Planta / Cultura:").grid(row=1, column=0, sticky="w", pady=3)
        crop_row = ttk.Frame(frame)
        crop_row.grid(row=1, column=1, columnspan=3, sticky="ew", pady=3, padx=(6, 0))
        crop_cb = ttk.Combobox(crop_row, textvariable=self.crop_var, values=CROPS, state="readonly", width=12)
        crop_cb.pack(side="left")
        crop_cb.bind("<<ComboboxSelected>>", self._on_crop_or_stage_changed)
        ttk.Checkbutton(
            crop_row,
            text="Auto prag optim la schimbare",
            variable=self.auto_crop_profile_var,
        ).pack(side="left", padx=(10, 0))

        ttk.Label(frame, text="Maturitate planta:").grid(row=2, column=0, sticky="w", pady=3)
        stage_cb = ttk.Combobox(frame, textvariable=self.stage_var, values=PLANT_STAGES, state="readonly", width=22)
        stage_cb.grid(row=2, column=1, columnspan=3, sticky="w", pady=3, padx=(6, 0))
        stage_cb.bind("<<ComboboxSelected>>", self._on_crop_or_stage_changed)

        ttk.Button(
            frame,
            text="Prag optim automat (planta + maturitate)",
            style="Primary.TButton",
            command=self._apply_optimal_button,
        ).grid(row=3, column=0, columnspan=4, sticky="ew", pady=(4, 6))

        ttk.Label(frame, text="Tip sol:").grid(row=4, column=0, sticky="w", pady=3)
        soil_cb = ttk.Combobox(frame, textvariable=self.soil_type_var, values=SOIL_TYPES, state="readonly", width=14)
        soil_cb.grid(row=4, column=1, sticky="w", pady=3, padx=(6, 0))
        soil_cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_ui_to_active_parcel())

        self._add_slider_with_entry(frame, 5, "Prag minim umiditate:", self.thresh_min_var, 5, 80, 1.0, "%")
        self._add_slider_with_entry(frame, 6, "Prag tinta / oprire:", self.thresh_max_var, 15, 95, 1.0, "%")
        self._add_slider_with_entry(frame, 7, "Prag alerta canicula:", self.heat_thresh_var, 20, 45, 0.5, "°C")
        self._add_slider_with_entry(frame, 8, "Debit electrovalva:", self.flow_rate_var, 5, 100, 5.0, "L/m")

        ttk.Label(frame, text="Mod control irigare:").grid(row=9, column=0, sticky="w", pady=4)
        mode_cb = ttk.Combobox(
            frame, textvariable=self.irrigation_mode_var, values=IRRIGATION_MODES, state="readonly", width=18
        )
        mode_cb.grid(row=9, column=1, sticky="w", pady=4, padx=(6, 0))
        mode_cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_ui_to_active_parcel())

        live_box = tk.Frame(frame, bg="#ffffff", highlightbackground="#cbd5e1", highlightthickness=1, padx=12, pady=10)
        live_box.grid(row=10, column=0, columnspan=4, sticky="ew", pady=(8, 4))

        top_live = tk.Frame(live_box, bg="#ffffff")
        top_live.pack(fill="x")
        tk.Label(
            top_live,
            textvariable=self.live_title_var,
            bg="#ffffff",
            fg="#334155",
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        ).pack(side="left")
        self.valve_badge = tk.Label(
            top_live,
            textvariable=self.live_valve_var,
            bg="#475569",
            fg="#ffffff",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=2,
        )
        self.valve_badge.pack(side="right")

        tk.Label(
            live_box,
            textvariable=self.live_humidity_var,
            bg="#ffffff",
            fg="#0f172a",
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(4, 4))

        self.humidity_bar = ttk.Progressbar(live_box, maximum=100, value=0, style="Green.Horizontal.TProgressbar")
        self.humidity_bar.pack(fill="x", pady=(0, 8))

        btn_row = tk.Frame(live_box, bg="#ffffff")
        btn_row.pack(fill="x")
        ttk.Button(btn_row, text="Seceta (-15%)", command=lambda: self._perturb_humidity(-15.0)).pack(side="left", padx=(0, 4))
        ttk.Button(btn_row, text="Uda (+15%)", command=lambda: self._perturb_humidity(15.0)).pack(side="left", padx=4)
        ttk.Button(btn_row, text="Reumple rezervor 100%", command=self._refill_tank).pack(side="right")

        ttk.Label(frame, textvariable=self.topic_preview_var, foreground="#0369a1").grid(
            row=11, column=0, columnspan=4, sticky="w", pady=(6, 0)
        )

    def _add_slider_with_entry(
        self,
        parent: ttk.LabelFrame,
        row: int,
        label: str,
        var: tk.DoubleVar,
        frm: float,
        to: float,
        inc: float,
        unit: str,
    ) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        text_var = tk.StringVar(value=f"{var.get():.1f}")
        self._entry_updaters.append((var, text_var))

        def _on_scale(_val: str) -> None:
            if self._loading_parcel:
                return
            rounded = round(var.get(), 1)
            var.set(rounded)
            text_var.set(f"{rounded:.1f}")
            self._sync_ui_to_active_parcel(normalize_bounds=True)

        def _on_key(_event=None) -> None:
            if self._loading_parcel:
                return
            raw = text_var.get().strip().replace(",", ".")
            if raw in ("", "-", "."):
                return
            parsed = safe_float(raw, var.get(), frm, to)
            var.set(round(parsed, 1))
            self._sync_ui_to_active_parcel(normalize_bounds=False)

        def _on_commit(_event=None) -> None:
            if self._loading_parcel:
                return
            parsed = round(safe_float(text_var.get(), var.get(), frm, to), 1)
            var.set(parsed)
            self._sync_ui_to_active_parcel(normalize_bounds=True)
            text_var.set(f"{var.get():.1f}")

        scale = ttk.Scale(parent, from_=frm, to=to, variable=var, orient="horizontal", command=_on_scale)
        scale.grid(row=row, column=1, sticky="ew", padx=6)

        spin = ttk.Spinbox(
            parent,
            from_=frm,
            to=to,
            increment=inc,
            textvariable=text_var,
            width=7,
            command=_on_commit,
        )
        spin.grid(row=row, column=2, sticky="e", padx=(4, 2))
        spin.bind("<KeyRelease>", _on_key)
        spin.bind("<Return>", _on_commit)
        spin.bind("<FocusOut>", _on_commit)

        ttk.Label(parent, text=unit, width=4, anchor="w").grid(row=row, column=3, sticky="w")

    def _build_environment_and_tx(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Conditii Meteo & Specific Transmisie", padding=12)
        frame.grid(row=0, column=1, sticky="nsew", pady=(0, 8))
        frame.columnconfigure(1, weight=1)

        self.temp_var = tk.DoubleVar()
        self.rain_var = tk.DoubleVar()
        self.tank_var = tk.DoubleVar()

        self._add_slider_with_entry(frame, 0, "Temperatura aer:", self.temp_var, -5, 45, 0.5, "°C")
        self._add_slider_with_entry(frame, 1, "Precipitatii:", self.rain_var, 0, 30, 0.5, "mm")
        self._add_slider_with_entry(frame, 2, "Rezervor apa:", self.tank_var, 0, 100, 1.0, "%")

        self.rain_hint_var = tk.StringVar(value="Ploaia reumple treptat rezervorul si umezeste solul.")
        ttk.Label(frame, textvariable=self.rain_hint_var, foreground="#475569", font=("Segoe UI", 8)).grid(
            row=3, column=0, columnspan=4, sticky="w", pady=(2, 6)
        )

        ttk.Separator(frame, orient="horizontal").grid(row=4, column=0, columnspan=4, sticky="ew", pady=8)

        self.interval_var = tk.DoubleVar(value=1.0)
        self.qos_var = tk.IntVar(value=0)
        self.publish_all_parcels_var = tk.BooleanVar(value=True)

        ttk.Label(frame, text="Interval auto (sec):").grid(row=5, column=0, sticky="w", pady=4)
        ttk.Spinbox(frame, from_=0.5, to=30.0, increment=0.5, textvariable=self.interval_var, width=7).grid(
            row=5, column=1, sticky="w", pady=4
        )

        ttk.Label(frame, text="Nivel QoS MQTT:").grid(row=6, column=0, sticky="w", pady=4)
        qos_row = ttk.Frame(frame)
        qos_row.grid(row=6, column=1, columnspan=3, sticky="w", pady=4)
        ttk.Radiobutton(qos_row, text="QoS 0", variable=self.qos_var, value=0).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(qos_row, text="QoS 1", variable=self.qos_var, value=1).pack(side="left")

        ttk.Checkbutton(
            frame,
            text="Simuleaza si publica toate cele 3 parcele (in auto)",
            variable=self.publish_all_parcels_var,
        ).grid(row=7, column=0, columnspan=4, sticky="w", pady=(8, 12))

        self.send_once_btn = ttk.Button(
            frame,
            text="Simuleaza pas & Trimite parcela curenta",
            style="Primary.TButton",
            command=self._publish_manual,
        )
        self.send_once_btn.grid(row=8, column=0, columnspan=4, sticky="ew", pady=4)

        self.auto_btn = ttk.Button(
            frame,
            text="Porneste simulare + transmisie auto",
            style="Success.TButton",
            command=self._toggle_auto,
        )
        self.auto_btn.grid(row=9, column=0, columnspan=4, sticky="ew", pady=4)

        self.stats_var = tk.StringVar(value="Mesaje publicate: 0")
        ttk.Label(frame, textvariable=self.stats_var, font=("Segoe UI", 9, "bold"), foreground="#0f172a").grid(
            row=10, column=0, columnspan=4, sticky="w", pady=(12, 0)
        )

    def _build_overview_strip(self, parent: ttk.Frame) -> None:
        strip = ttk.LabelFrame(parent, text="Rezumat Rapid Toate Parcelele", padding=(10, 6))
        strip.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        for col, parcel in enumerate(PARCELS):
            strip.columnconfigure(col, weight=1)
            card = tk.Frame(strip, bg="#ffffff", highlightbackground="#cbd5e1", highlightthickness=1, padx=8, pady=5)
            card.grid(row=0, column=col, sticky="ew", padx=4)
            lbl = tk.Label(card, text=f"{parcel}: -", bg="#ffffff", fg="#1e293b", font=("Segoe UI", 8, "bold"), anchor="w")
            lbl.pack(fill="x")
            self._overview_badges[parcel] = lbl

    def _build_log_panel(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Jurnal Telemetrie Publicata (Unidirectional -> Broker)", padding=8)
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

    def _on_parcel_changed(self, _event=None) -> None:
        self._sync_ui_to_active_parcel(normalize_bounds=True)
        self.active_parcel = self.parcel_var.get()
        self._load_parcel_to_ui(self.active_parcel)

    def _on_crop_or_stage_changed(self, _event=None) -> None:
        if self._loading_parcel:
            return
        state = self.parcel_states[self.active_parcel]
        new_crop = self.crop_var.get()
        new_stage = self.stage_var.get()
        if self.auto_crop_profile_var.get():
            state.apply_crop_defaults(new_crop, new_stage)
            self._load_parcel_to_ui(self.active_parcel)
            self._append_log(
                f"Profil optim automat [{state.parcel}]: {state.crop} ({state.plant_stage}) -> "
                f"Prag {state.humidity_threshold_min:.1f}%–{state.humidity_threshold_max:.1f}%, Canicula {state.heat_threshold:.1f}°C"
            )
        else:
            state.crop = new_crop
            state.plant_stage = new_stage
            self._refresh_live_parcel_panel()

    def _apply_optimal_button(self) -> None:
        state = self.parcel_states[self.active_parcel]
        state.crop = self.crop_var.get()
        state.plant_stage = self.stage_var.get()
        prof = state.apply_optimal_thresholds()
        self._load_parcel_to_ui(self.active_parcel)
        self._append_log(
            f"Prag optim aplicat [{state.parcel} | {state.crop} - {state.plant_stage}]: "
            f"{prof['min_humidity']:.1f}%–{prof['max_humidity']:.1f}%, Canicula {prof['max_temp']:.1f}°C"
        )

    def _sync_ui_to_active_parcel(self, normalize_bounds: bool = True) -> None:
        if self._loading_parcel:
            return
        state = self.parcel_states[self.active_parcel]
        state.crop = self.crop_var.get()
        state.plant_stage = self.stage_var.get()
        state.soil_type = self.soil_type_var.get()

        t_min = round(self.thresh_min_var.get(), 1)
        t_max = round(self.thresh_max_var.get(), 1)
        if normalize_bounds and t_max < t_min + 2.0:
            t_max = round(min(95.0, t_min + 2.0), 1)
            self._loading_parcel = True
            self.thresh_max_var.set(t_max)
            for d_var, txt_var in self._entry_updaters:
                if d_var is self.thresh_max_var:
                    txt_var.set(f"{t_max:.1f}")
            self._loading_parcel = False

        state.humidity_threshold_min = t_min
        state.humidity_threshold_max = max(t_max, t_min + 2.0)
        state.heat_threshold = round(self.heat_thresh_var.get(), 1)
        state.flow_rate_lpm = round(self.flow_rate_var.get(), 1)
        state.irrigation_mode = self.irrigation_mode_var.get()
        state.air_temp = round(self.temp_var.get(), 1)
        state.rain_mm = round(self.rain_var.get(), 1)
        state.tank_level = round(self.tank_var.get(), 1)
        self._refresh_live_parcel_panel()

    def _load_parcel_to_ui(self, parcel: str) -> None:
        state = self.parcel_states[parcel]
        self._loading_parcel = True
        try:
            self.crop_var.set(state.crop)
            self.stage_var.set(state.plant_stage)
            self.soil_type_var.set(state.soil_type)
            self.thresh_min_var.set(state.humidity_threshold_min)
            self.thresh_max_var.set(state.humidity_threshold_max)
            self.heat_thresh_var.set(state.heat_threshold)
            self.flow_rate_var.set(state.flow_rate_lpm)
            self.irrigation_mode_var.set(state.irrigation_mode)
            self.temp_var.set(state.air_temp)
            self.rain_var.set(state.rain_mm)
            self.tank_var.set(state.tank_level)
            for d_var, txt_var in self._entry_updaters:
                txt_var.set(f"{d_var.get():.1f}")
        finally:
            self._loading_parcel = False
        self._refresh_live_parcel_panel()

    def _refresh_live_parcel_panel(self) -> None:
        state = self.parcel_states[self.active_parcel]
        if state.valve_open:
            trend = "Irigare activa (creste)"
        elif state.rain_mm > 0.0:
            trend = "Ploaie (reumple rezervor)"
        else:
            trend = "Evaporare / repaus"

        self.live_title_var.set(f"{state.parcel}  •  {state.crop} ({state.plant_stage})")
        self.live_humidity_var.set(f"Umiditate sol: {state.soil_humidity:.1f}%   |   {trend}")
        self.humidity_bar["value"] = state.soil_humidity
        if state.valve_open:
            self.live_valve_var.set("ELECTROVALVA: PORNITA")
            self.valve_badge.config(bg="#16a34a")
        else:
            self.live_valve_var.set("ELECTROVALVA: OPRITA")
            self.valve_badge.config(bg="#475569")

        if not self._loading_parcel:
            self._loading_parcel = True
            self.tank_var.set(state.tank_level)
            for d_var, txt_var in self._entry_updaters:
                if d_var is self.tank_var:
                    txt_var.set(f"{state.tank_level:.1f}")
            self._loading_parcel = False

        for p_name, p_state in self.parcel_states.items():
            if p_name in self._overview_badges:
                v_txt = "IRIGA" if p_state.valve_open else "OPRIT"
                self._overview_badges[p_name].config(
                    text=f"{p_name}: {p_state.crop} ({p_state.soil_humidity:.1f}% / prag {p_state.humidity_threshold_min:.0f}%) [{v_txt}]",
                    fg="#15803d" if p_state.valve_open else "#1e293b",
                )

        base = self.conn_bar.topic_var.get().strip() or BASE_TOPIC
        self.topic_preview_var.set(f"Topic tinta curent: {make_topic(self.active_parcel, base)}")

    def _perturb_humidity(self, delta: float) -> None:
        self._sync_ui_to_active_parcel()
        state = self.parcel_states[self.active_parcel]
        state.soil_humidity = round(max(0.0, min(100.0, state.soil_humidity + delta)), 1)
        self._refresh_live_parcel_panel()

    def _refill_tank(self) -> None:
        state = self.parcel_states[self.active_parcel]
        state.tank_level = 100.0
        self._refresh_live_parcel_panel()

    def _connect_mqtt(self, host: str, port: int, _topic: str) -> None:
        self._refresh_live_parcel_panel()
        if not self.conn_bar.ensure_broker_if_requested(port):
            self.conn_bar.set_connected(False)
            return
        if self.conn_bar.host_broker_var.get():
            self._append_log(self.conn_bar.broker_info_var.get())

        client_id = f"pub_senzori_s1_{random.randint(1000, 9999)}"
        self.client = create_mqtt_client(client_id)

        def on_connect(_client, _userdata, _flags, reason_code, _props=None) -> None:
            if reason_code == 0:
                self.ui_queue.put(("connected", "CONECTAT"))
            else:
                self.ui_queue.put(("error", f"Conexiune refuzata (cod {reason_code})"))

        def on_disconnect(_client, _userdata, _flags, reason_code, _props=None) -> None:
            self.ui_queue.put(("disconnected", f"DECONECTAT ({reason_code})"))

        self.client.on_connect = on_connect
        self.client.on_disconnect = on_disconnect

        try:
            self.client.connect(host, port, keepalive=60)
            self.client.loop_start()
        except OSError as exc:
            messagebox.showerror("Eroare conexiune", f"Nu ma pot conecta la {host}:{port}\n{exc}")
            self.conn_bar.set_connected(False)

    def _disconnect_mqtt(self) -> None:
        self._stop_auto()
        if self.client is not None:
            try:
                self.client.loop_stop()
                self.client.disconnect()
            except Exception:
                pass
            self.client = None
        self.connected = False
        self.conn_bar.stop_embedded_broker()
        self.conn_bar.set_connected(False)
        self._append_log("Deconectat de la brokerul MQTT.")

    def _publish_manual(self) -> None:
        if not self.connected or self.client is None:
            messagebox.showwarning("Neconectat", "Conectati-va mai intai la brokerul MQTT.")
            return
        self._sync_ui_to_active_parcel(normalize_bounds=True)
        dt = safe_float(self.interval_var.get(), 1.0, 0.5, 30.0)
        state = self.parcel_states[self.active_parcel]
        state.step(dt_seconds=dt)
        self._refresh_live_parcel_panel()
        self._publish_parcel_state(state, query_mode="manual")

    def _toggle_auto(self) -> None:
        if self.auto_running:
            self._stop_auto()
        else:
            if not self.connected:
                messagebox.showwarning("Neconectat", "Conectati-va mai intai la brokerul MQTT.")
                return
            self.auto_running = True
            self.auto_btn.config(text="Opreste simulare + transmisie auto", style="Danger.TButton")
            self._auto_step()

    def _stop_auto(self) -> None:
        self.auto_running = False
        if self.auto_job is not None:
            self.root.after_cancel(self.auto_job)
            self.auto_job = None
        self.auto_btn.config(text="Porneste simulare + transmisie auto", style="Success.TButton")

    def _auto_step(self) -> None:
        if not self.auto_running or not self.connected:
            self._stop_auto()
            return
        self._sync_ui_to_active_parcel(normalize_bounds=False)
        dt = safe_float(self.interval_var.get(), 1.0, 0.5, 30.0)

        targets = PARCELS if self.publish_all_parcels_var.get() else [self.active_parcel]
        for parcel in targets:
            state = self.parcel_states[parcel]
            state.step(dt_seconds=dt)
            self._publish_parcel_state(state, query_mode="automat")

        self._refresh_live_parcel_panel()
        self.auto_job = self.root.after(int(dt * 1000), self._auto_step)

    def _publish_parcel_state(self, state: ParcelSimulationState, query_mode: str) -> None:
        if self.client is None:
            return
        self.seq += 1
        base = self.conn_bar.topic_var.get().strip() or BASE_TOPIC
        topic = make_topic(state.parcel, base)

        payload = build_telemetry_payload(
            parcel=state.parcel,
            crop=state.crop,
            soil_humidity=state.soil_humidity,
            air_temp=state.air_temp,
            rain_mm=state.rain_mm,
            tank_level=state.tank_level,
            query_mode=query_mode,
            sample_seq=self.seq,
            humidity_threshold_min=state.humidity_threshold_min,
            humidity_threshold_max=state.humidity_threshold_max,
            heat_threshold=state.heat_threshold,
            flow_rate_lpm=state.flow_rate_lpm,
            soil_type=state.soil_type,
            irrigation_mode=state.irrigation_mode,
            valve_open=state.valve_open,
            plant_stage=state.plant_stage,
        )
        raw = serialize_payload(payload)
        result = self.client.publish(topic, raw, qos=int(self.qos_var.get()))
        if result.rc == 0:
            self.stats_var.set(f"Mesaje publicate: {self.seq}")
            valve_txt = "PORNITA" if state.valve_open else "OPRITA"
            self._append_log(
                f"[{state.parcel} | {state.crop}] Umid={state.soil_humidity:.1f}% "
                f"(Prag {state.humidity_threshold_min:.1f}-{state.humidity_threshold_max:.1f}%) "
                f"| Rezervor={state.tank_level:.1f}% | Valva={valve_txt}"
            )
        else:
            self._append_log(f"Eroare publicare (rc={result.rc}) pe {topic}")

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

    def _poll_ui_queue(self) -> None:
        while not self.ui_queue.empty():
            kind, msg = self.ui_queue.get_nowait()
            if kind == "connected":
                self.connected = True
                self.conn_bar.set_connected(True, msg)
                self._append_log("Conectat cu succes la brokerul MQTT.")
            elif kind == "disconnected":
                self.connected = False
                self._stop_auto()
                self.conn_bar.set_connected(False, "DECONECTAT")
                self._append_log(f"Conexiune inchisa: {msg}")
            elif kind == "error":
                self.connected = False
                self.conn_bar.set_connected(False, "EROARE")
                self._append_log(f"Eroare MQTT: {msg}")
        self.root.after(150, self._poll_ui_queue)

    def _on_close(self) -> None:
        self._disconnect_mqtt()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    SensorPublisherApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
