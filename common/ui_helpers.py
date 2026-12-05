"""Componente Tkinter reutilizabile pentru conexiunea MQTT si stilizare uniforma."""

from __future__ import annotations

import queue
import random
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable

from common.mqtt_config import (
    DEFAULT_BROKER_HOST,
    DEFAULT_BROKER_PORT,
    create_mqtt_client,
    parse_telemetry_payload,
)


def configure_style(root: tk.Tk) -> ttk.Style:
    """Configureaza o tema moderna, aerisita si unitara pentru toate cele 4 aplicatii GUI."""
    style = ttk.Style(root)
    for theme in ("clam", "vista", "default"):
        if theme in style.theme_names():
            style.theme_use(theme)
            break

    bg = "#eef2f6"
    card_bg = "#ffffff"
    border = "#cbd5e1"
    dark = "#0f172a"
    text = "#1e293b"

    root.configure(bg=bg)
    style.configure("TFrame", background=bg)
    style.configure("Card.TFrame", background=card_bg, relief="solid", borderwidth=1)
    style.configure("TLabelframe", background=bg, bordercolor=border, borderwidth=1, relief="groove")
    style.configure("TLabelframe.Label", background=bg, foreground=dark, font=("Segoe UI", 10, "bold"))
    style.configure("TLabel", background=bg, foreground=text, font=("Segoe UI", 9))
    style.configure("TCheckbutton", background=bg, foreground=text, font=("Segoe UI", 9))
    style.configure("TRadiobutton", background=bg, foreground=text, font=("Segoe UI", 9))
    style.configure("TScale", background=bg, troughcolor="#cbd5e1")
    style.configure("TEntry", fieldbackground=card_bg, padding=4)
    style.configure("TSpinbox", fieldbackground=card_bg, padding=3)
    style.configure("TCombobox", fieldbackground=card_bg, padding=3)

    style.configure("TButton", font=("Segoe UI", 9, "bold"), padding=(10, 6), background="#e2e8f0", foreground=dark)
    style.map("TButton", background=[("active", "#cbd5e1"), ("disabled", "#e2e8f0")])

    style.configure("Primary.TButton", font=("Segoe UI", 9, "bold"), padding=(12, 7), background="#0284c7", foreground="#ffffff")
    style.map("Primary.TButton", background=[("active", "#0369a1"), ("disabled", "#94a3b8")])

    style.configure("Success.TButton", font=("Segoe UI", 9, "bold"), padding=(12, 7), background="#16a34a", foreground="#ffffff")
    style.map("Success.TButton", background=[("active", "#15803d"), ("disabled", "#94a3b8")])

    style.configure("Danger.TButton", font=("Segoe UI", 9, "bold"), padding=(10, 6), background="#dc2626", foreground="#ffffff")
    style.map("Danger.TButton", background=[("active", "#b91c1c"), ("disabled", "#94a3b8")])

    style.configure("Horizontal.TProgressbar", troughcolor="#e2e8f0", background="#0284c7", thickness=14, borderwidth=0)
    style.configure("Green.Horizontal.TProgressbar", troughcolor="#e2e8f0", background="#16a34a", thickness=14, borderwidth=0)

    style.configure("Treeview", background=card_bg, fieldbackground=card_bg, foreground=text, rowheight=24, font=("Segoe UI", 9))
    style.configure("Treeview.Heading", background="#e2e8f0", foreground=dark, font=("Segoe UI", 9, "bold"), padding=(4, 5))
    return style


class HeaderBanner(tk.Frame):
    """Bara de titlu superioara care identifica aplicatia si rolul studentului."""

    def __init__(self, parent: tk.Misc, title: str, subtitle: str, accent_color: str) -> None:
        super().__init__(parent, bg="#0f172a", padx=16, pady=12)
        bar = tk.Frame(self, bg=accent_color, width=6)
        bar.pack(side="left", fill="y", padx=(0, 12))

        text_box = tk.Frame(self, bg="#0f172a")
        text_box.pack(side="left", fill="x", expand=True)
        tk.Label(
            text_box,
            text=title,
            bg="#0f172a",
            fg="#ffffff",
            font=("Segoe UI", 13, "bold"),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            text_box,
            text=subtitle,
            bg="#0f172a",
            fg="#cbd5e1",
            font=("Segoe UI", 9),
            anchor="w",
        ).pack(fill="x", pady=(2, 0))


class MqttConnectionBar(ttk.LabelFrame):
    """Bara standard de configurare a conexiunii la brokerul MQTT (IP, Port, Topic)."""

    def __init__(
        self,
        parent: tk.Misc,
        default_topic: str,
        topic_label: str,
        on_connect_click: Callable[[str, int, str], None],
        on_disconnect_click: Callable[[], None],
    ) -> None:
        super().__init__(parent, text="Conexiune Broker MQTT (LAN)", padding=(12, 8))
        self._on_connect = on_connect_click
        self._on_disconnect = on_disconnect_click

        self.host_var = tk.StringVar(value=DEFAULT_BROKER_HOST)
        self.port_var = tk.StringVar(value=str(DEFAULT_BROKER_PORT))
        self.topic_var = tk.StringVar(value=default_topic)

        ttk.Label(self, text="IP Broker:").grid(row=0, column=0, sticky="w", padx=(0, 4))
        ttk.Entry(self, textvariable=self.host_var, width=16).grid(row=0, column=1, padx=(0, 10))

        ttk.Label(self, text="Port:").grid(row=0, column=2, sticky="w", padx=(0, 4))
        ttk.Entry(self, textvariable=self.port_var, width=6).grid(row=0, column=3, padx=(0, 10))

        ttk.Label(self, text=topic_label).grid(row=0, column=4, sticky="w", padx=(0, 4))
        ttk.Entry(self, textvariable=self.topic_var, width=26).grid(row=0, column=5, padx=(0, 10), sticky="ew")

        self.connect_btn = ttk.Button(self, text="Conecteaza", style="Primary.TButton", command=self._handle_connect)
        self.connect_btn.grid(row=0, column=6, padx=(0, 6))

        self.disconnect_btn = ttk.Button(self, text="Deconecteaza", command=self._on_disconnect, state="disabled")
        self.disconnect_btn.grid(row=0, column=7, padx=(0, 10))

        self.status_badge = tk.Label(
            self,
            text="DECONECTAT",
            bg="#dc2626",
            fg="#ffffff",
            font=("Segoe UI", 8, "bold"),
            padx=10,
            pady=4,
        )
        self.status_badge.grid(row=0, column=8, sticky="e")
        self.columnconfigure(5, weight=1)

    def _handle_connect(self) -> None:
        host = self.host_var.get().strip() or DEFAULT_BROKER_HOST
        try:
            port = int(self.port_var.get().strip())
        except ValueError:
            port = DEFAULT_BROKER_PORT
            self.port_var.set(str(port))
        topic = self.topic_var.get().strip()
        self._on_connect(host, port, topic)

    def set_connected(self, connected: bool, detail: str | None = None) -> None:
        """Actualizeaza starea vizuala a barei de conexiune."""
        if connected:
            self.status_badge.config(text=detail or "CONECTAT", bg="#16a34a")
            self.connect_btn.config(state="disabled")
            self.disconnect_btn.config(state="normal")
        else:
            self.status_badge.config(text=detail or "DECONECTAT", bg="#dc2626")
            self.connect_btn.config(state="normal")
            self.disconnect_btn.config(state="disabled")


class MqttSubscriberSession:
    """Gestioneaza conexiunea unidirectionala MQTT pentru aplicatiile de tip Subscriber."""

    def __init__(
        self,
        root: tk.Tk,
        client_prefix: str,
        conn_bar: MqttConnectionBar,
        on_message_cb: Callable[[str, dict[str, Any]], None],
        on_status_cb: Callable[[str], None] | None = None,
    ) -> None:
        self.root = root
        self.client_prefix = client_prefix
        self.conn_bar = conn_bar
        self.on_message_cb = on_message_cb
        self.on_status_cb = on_status_cb
        self.client = None
        self.connected = False
        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.root.after(150, self._poll)

    def connect(self, host: str, port: int, topic: str) -> None:
        """Conecteaza clientul la broker si se aboneaza la topicul specificat."""
        topic = topic.strip() or "ferma/cereale/#"
        self.disconnect(silent=True)

        client_id = f"{self.client_prefix}_{random.randint(1000, 9999)}"
        self.client = create_mqtt_client(client_id)

        def on_connect(client, _userdata, _flags, reason_code, _props=None) -> None:
            if reason_code == 0:
                client.subscribe(topic, qos=0)
                self.events.put(("connected", f"Abonat la {topic}"))
            else:
                self.events.put(("error", f"Conexiune refuzata (cod {reason_code})"))

        def on_disconnect(_client, _userdata, _flags, reason_code, _props=None) -> None:
            self.events.put(("disconnected", f"Cod {reason_code}"))

        def on_message(_client, _userdata, msg) -> None:
            parsed = parse_telemetry_payload(msg.payload)
            if parsed is not None:
                self.events.put(("message", (msg.topic, parsed)))
            else:
                self.events.put(("error", f"Payload invalid pe {msg.topic}"))

        self.client.on_connect = on_connect
        self.client.on_disconnect = on_disconnect
        self.client.on_message = on_message

        try:
            self.client.connect(host, port, keepalive=60)
            self.client.loop_start()
        except OSError as exc:
            messagebox.showerror("Eroare conexiune", f"Nu ma pot conecta la {host}:{port}\n{exc}")
            self.conn_bar.set_connected(False)

    def disconnect(self, silent: bool = False) -> None:
        """Inchide conexiunea MQTT in siguranta."""
        if self.client is not None:
            try:
                self.client.loop_stop()
                self.client.disconnect()
            except Exception:
                pass
            self.client = None
        self.connected = False
        self.conn_bar.set_connected(False)
        if not silent and self.on_status_cb:
            self.on_status_cb("Deconectat de la broker.")

    def _poll(self) -> None:
        while not self.events.empty():
            kind, data = self.events.get_nowait()
            if kind == "connected":
                self.connected = True
                self.conn_bar.set_connected(True, "ABONAT")
                if self.on_status_cb:
                    self.on_status_cb(str(data))
            elif kind == "disconnected":
                self.connected = False
                self.conn_bar.set_connected(False, "DECONECTAT")
                if self.on_status_cb:
                    self.on_status_cb(f"Deconectat ({data})")
            elif kind == "error":
                if self.on_status_cb:
                    self.on_status_cb(f"Eroare: {data}")
            elif kind == "message":
                topic, payload = data
                self.on_message_cb(topic, payload)
        self.root.after(150, self._poll)
