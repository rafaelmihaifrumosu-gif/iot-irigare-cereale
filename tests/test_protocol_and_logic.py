"""Teste unitare si de integrare MQTT end-to-end pentru proiectul de irigare cereale."""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import threading
import time
import unittest

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC_DIR = os.path.join(_PROJECT_ROOT, "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from broker_local import EmbeddedBrokerRunner, LocalMqttBroker, topic_matches
from common.domain_logic import (
    IrrigationControllerState,
    ParcelSimulationState,
    TelemetryHistoryStore,
    evaluate_crop_status,
    monotone_cubic_interpolate,
    safe_float,
)
from common.mqtt_config import (
    build_telemetry_payload,
    create_mqtt_client,
    get_optimal_thresholds,
    make_topic,
    matches_filter,
    parse_telemetry_payload,
    serialize_payload,
)


class ProtocolAndDomainTests(unittest.TestCase):
    """Verifica serializarea JSON, filtrarea si logica fiecarui subscriber."""

    def test_topic_and_payload_roundtrip(self) -> None:
        topic = make_topic("Parcela B")
        self.assertEqual(topic, "ferma/cereale/parcela_b/telemetrie")

        payload = build_telemetry_payload(
            parcel="Parcela B",
            crop="Porumb",
            soil_humidity=41.56,
            air_temp=27.34,
            rain_mm=1.2,
            tank_level=72.0,
            query_mode="automat",
            sample_seq=7,
        )
        raw = serialize_payload(payload)
        parsed = parse_telemetry_payload(raw)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["parcel"], "Parcela B")
        self.assertEqual(parsed["crop"], "Porumb")
        self.assertEqual(parsed["soil_humidity"], 41.6)
        self.assertEqual(parsed["seq"], 7)

        self.assertTrue(matches_filter(parsed, "Toate", "Porumb"))
        self.assertFalse(matches_filter(parsed, "Parcela A", "Toate"))
        self.assertIsNone(parse_telemetry_payload("{json_invalid"))

    def test_wildcard_topic_matching(self) -> None:
        self.assertTrue(topic_matches("ferma/cereale/#", "ferma/cereale/parcela_a/telemetrie"))
        self.assertTrue(topic_matches("ferma/cereale/+/telemetrie", "ferma/cereale/parcela_a/telemetrie"))
        self.assertFalse(topic_matches("ferma/cereale/+/telemetrie", "ferma/altceva/parcela_a/telemetrie"))

    def test_irrigation_hysteresis_and_tank_protection(self) -> None:
        ctrl = IrrigationControllerState()
        d1 = ctrl.evaluate(28.0, tank_level=80.0, start_threshold=35.0, stop_threshold=65.0, mode="Automat", flow_rate_lpm=30.0, interval_sec=2.0)
        self.assertTrue(d1.pump_on)
        self.assertTrue(d1.action_changed)
        self.assertEqual(ctrl.cycles_count, 1)
        self.assertEqual(d1.liters_added, 1.0)

        # In zona de histerezis (45% intre 35% si 65%), pompa ramane pornita
        d2 = ctrl.evaluate(45.0, tank_level=78.0, start_threshold=35.0, stop_threshold=65.0, mode="Automat", flow_rate_lpm=30.0, interval_sec=2.0)
        self.assertTrue(d2.pump_on)
        self.assertFalse(d2.action_changed)

        # La atingerea pragului de oprire, pompa se opreste
        d3 = ctrl.evaluate(66.0, tank_level=76.0, start_threshold=35.0, stop_threshold=65.0, mode="Automat", flow_rate_lpm=30.0, interval_sec=2.0)
        self.assertFalse(d3.pump_on)
        self.assertTrue(d3.action_changed)

        # Protectie rezervor gol
        ctrl.evaluate(20.0, tank_level=3.0, start_threshold=35.0, stop_threshold=65.0, mode="Automat", flow_rate_lpm=30.0)
        self.assertFalse(ctrl.pump_on)

    def test_field_physics_humidity_rises_when_valve_is_on(self) -> None:
        parcel = ParcelSimulationState(
            parcel="Parcela A",
            crop="Grau",
            soil_humidity=25.0,
            humidity_threshold_min=40.0,
            humidity_threshold_max=65.0,
            air_temp=30.0,
            tank_level=90.0,
            flow_rate_lpm=30.0,
        )
        parcel.step(dt_seconds=2.0)
        self.assertTrue(parcel.valve_open)
        self.assertGreater(parcel.soil_humidity, 25.0)
        prev = parcel.soil_humidity
        parcel.step(dt_seconds=2.0)
        self.assertGreater(parcel.soil_humidity, prev)
        self.assertLess(parcel.tank_level, 90.0)

    def test_rain_refills_tank_and_crop_stage_optimal_thresholds(self) -> None:
        parcel = ParcelSimulationState(
            parcel="Parcela C",
            crop="Orz",
            plant_stage="Inspicare / Inflorire",
            soil_humidity=55.0,
            humidity_threshold_min=40.0,
            humidity_threshold_max=68.0,
            rain_mm=16.0,
            tank_level=40.0,
        )
        parcel.step(dt_seconds=2.0)
        self.assertGreater(parcel.tank_level, 40.0)
        self.assertLessEqual(parcel.tank_level, 41.0)
        self.assertGreater(parcel.soil_humidity, 55.0)

        flowering = get_optimal_thresholds("Grau", "Inspicare / Inflorire")
        maturity = get_optimal_thresholds("Grau", "Coacere / Maturitate")
        self.assertGreater(flowering["min_humidity"], maturity["min_humidity"])
        self.assertLess(flowering["max_temp"], maturity["max_temp"])

    def test_safe_float_and_monotone_interpolation(self) -> None:
        self.assertEqual(safe_float("42,5", 10.0, 5.0, 80.0), 42.5)
        self.assertEqual(safe_float("", 38.0, 5.0, 80.0), 38.0)
        self.assertEqual(safe_float("120", 38.0, 5.0, 80.0), 80.0)

        xs = [1.0, 2.0, 3.0, 4.0]
        ys = [20.0, 35.0, 50.0, 48.0]
        sx, sy = monotone_cubic_interpolate(xs, ys, samples_per_segment=5)
        self.assertGreater(len(sx), len(xs))
        self.assertEqual(sx[0], 1.0)
        self.assertEqual(sx[-1], 4.0)
        self.assertAlmostEqual(sy[0], 20.0)
        self.assertAlmostEqual(sy[-1], 48.0)

    def test_crop_health_assessment(self) -> None:
        crit = evaluate_crop_status(soil_humidity=20.0, air_temp=34.0, rain_mm=0.0)
        self.assertEqual(crit.level, "CRITIC")

        opt = evaluate_crop_status(soil_humidity=55.0, air_temp=22.0, rain_mm=0.0)
        self.assertEqual(opt.level, "OPTIM")

        exc = evaluate_crop_status(soil_humidity=88.0, air_temp=18.0, rain_mm=12.0)
        self.assertEqual(exc.level, "EXCES")

    def test_history_store_stats_and_csv_export(self) -> None:
        store = TelemetryHistoryStore(maxlen=10)
        store.add(build_telemetry_payload("Parcela A", "Grau", 30.0, 20.0, sample_seq=1))
        store.add(build_telemetry_payload("Parcela A", "Grau", 50.0, 26.0, sample_seq=2))
        store.add(build_telemetry_payload("Parcela B", "Porumb", 70.0, 28.0, sample_seq=3))

        filtered = store.query(parcel_filter="Parcela A", crop_filter="Toate", limit=10)
        self.assertEqual(len(filtered), 2)
        stats = store.compute_stats(filtered)
        self.assertEqual(stats["hum_min"], 30.0)
        self.assertEqual(stats["hum_max"], 50.0)
        self.assertEqual(stats["hum_avg"], 40.0)

        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, "export.csv")
            written = store.export_csv(csv_path, filtered)
            self.assertEqual(written, 2)
            with open(csv_path, encoding="utf-8") as fh:
                lines = fh.read().strip().splitlines()
            self.assertEqual(len(lines), 3)  # header + 2 rows


class EndToEndMqttFlowTests(unittest.TestCase):
    """Verifica fluxul unidirectional 1 Publisher -> LocalBroker -> 3 Subscribers prin paho-mqtt."""

    def test_unidirectional_fanout_to_three_subscribers(self) -> None:
        port = 18883
        loop = asyncio.new_event_loop()
        broker = LocalMqttBroker(host="127.0.0.1", port=port)
        ready = threading.Event()

        def run_broker() -> None:
            asyncio.set_event_loop(loop)
            loop.run_until_complete(broker.start())
            ready.set()
            loop.run_forever()

        thread = threading.Thread(target=run_broker, daemon=True)
        thread.start()
        self.assertTrue(ready.wait(timeout=3.0))

        received: dict[str, list[dict]] = {"s2": [], "s3": [], "s4": []}
        sub_ready = {k: threading.Event() for k in received}
        msg_events = {k: threading.Event() for k in received}

        subs = []
        for name in ("s2", "s3", "s4"):
            client = create_mqtt_client(f"test_{name}")

            def make_on_connect(key: str):
                def _on_connect(c, _ud, _fl, rc, _pr=None):
                    if rc == 0:
                        c.subscribe("ferma/cereale/#", qos=0)
                        sub_ready[key].set()
                return _on_connect

            def make_on_message(key: str):
                def _on_message(_c, _ud, msg):
                    parsed = parse_telemetry_payload(msg.payload)
                    if parsed:
                        received[key].append(parsed)
                        msg_events[key].set()
                return _on_message

            client.on_connect = make_on_connect(name)
            client.on_message = make_on_message(name)
            client.connect("127.0.0.1", port, keepalive=30)
            client.loop_start()
            subs.append(client)

        for key in ("s2", "s3", "s4"):
            self.assertTrue(sub_ready[key].wait(timeout=3.0), f"Subscriber {key} nu s-a conectat")

        # Mic ragaz pentru procesarea pachetelor SUBSCRIBE pe broker
        time.sleep(0.15)

        pub = create_mqtt_client("test_pub_s1")
        pub_connected = threading.Event()
        pub.on_connect = lambda _c, _ud, _fl, rc, _pr=None: pub_connected.set() if rc == 0 else None
        pub.connect("127.0.0.1", port, keepalive=30)
        pub.loop_start()
        self.assertTrue(pub_connected.wait(timeout=3.0))

        payload = build_telemetry_payload("Parcela A", "Grau", 24.5, 31.0, rain_mm=0.0, tank_level=88.0, sample_seq=1)
        pub.publish(make_topic("Parcela A"), serialize_payload(payload), qos=1).wait_for_publish(timeout=3.0)

        for key in ("s2", "s3", "s4"):
            self.assertTrue(msg_events[key].wait(timeout=3.0), f"Subscriber {key} nu a primit mesajul")
            self.assertEqual(received[key][0]["soil_humidity"], 24.5)
            self.assertEqual(received[key][0]["crop"], "Grau")

        pub.loop_stop()
        pub.disconnect()
        for client in subs:
            client.loop_stop()
            client.disconnect()

        asyncio.run_coroutine_threadsafe(broker.stop(), loop).result(timeout=2.0)
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=2.0)
        loop.close()

    def test_embedded_broker_runner_start_existing_and_stop(self) -> None:
        port = 18884
        runner1 = EmbeddedBrokerRunner()
        runner2 = EmbeddedBrokerRunner()
        try:
            status1, _msg1 = runner1.start(port=port, host="127.0.0.1")
            self.assertEqual(status1, "started")
            self.assertTrue(runner1.is_running)

            # Al doilea runner pe acelasi port detecteaza brokerul existent fara conflict
            status2, _msg2 = runner2.start(port=port, host="127.0.0.1")
            self.assertEqual(status2, "existing")
            self.assertFalse(runner2.is_running)
        finally:
            runner2.stop()
            runner1.stop()
        self.assertFalse(runner1.is_running)


class GuiSmokeTests(unittest.TestCase):
    """Verifica instantierea fara erori a celor 4 interfete grafice Tkinter."""

    def test_instantiate_all_four_guis_and_process_message(self) -> None:
        import tkinter as tk
        from student1_publisher_senzori import SensorPublisherApp
        from student2_sub_irigare import IrrigationControllerApp
        from student3_sub_monitor import CropMonitorApp
        from student4_sub_istoric import HistoryAnalyticsApp

        root = tk.Tk()
        root.withdraw()
        try:
            sample = build_telemetry_payload("Parcela A", "Grau", 26.0, 30.5, rain_mm=0.0, tank_level=90.0, sample_seq=1)
            for app_cls in (SensorPublisherApp, IrrigationControllerApp, CropMonitorApp, HistoryAnalyticsApp):
                win = tk.Toplevel(root)
                win.withdraw()
                app = app_cls(win)
                win.update_idletasks()
                if app_cls is SensorPublisherApp:
                    self.assertTrue(app.conn_bar.host_broker_var.get())
                else:
                    self.assertFalse(app.conn_bar.host_broker_var.get())
                if hasattr(app, "_on_mqtt_message"):
                    app._on_mqtt_message("ferma/cereale/parcela_a/telemetrie", sample)
                    win.update_idletasks()
                if hasattr(app, "_on_close"):
                    app._on_close()
                else:
                    win.destroy()
        finally:
            root.destroy()

    def test_publisher_remembers_crop_per_parcel_when_switching(self) -> None:
        import tkinter as tk
        from student1_publisher_senzori import SensorPublisherApp

        root = tk.Tk()
        root.withdraw()
        try:
            win = tk.Toplevel(root)
            win.withdraw()
            app = SensorPublisherApp(win)

            self.assertEqual(app.parcel_var.get(), "Parcela A")
            self.assertEqual(app.crop_var.get(), "Grau")

            # Schimbam pe Parcela B si setam cultura Ovaz
            app.parcel_var.set("Parcela B")
            app._on_parcel_changed()
            app.crop_var.set("Ovaz")
            app._on_crop_or_stage_changed()

            # Revenim pe Parcela A -> trebuie sa ramana Grau
            app.parcel_var.set("Parcela A")
            app._on_parcel_changed()
            self.assertEqual(app.crop_var.get(), "Grau")

            # Revenim pe Parcela B -> trebuie sa ramana Ovaz
            app.parcel_var.set("Parcela B")
            app._on_parcel_changed()
            self.assertEqual(app.crop_var.get(), "Ovaz")

            # Test setare prag minim de la tastatura (Spinbox StringVar)
            d_var, txt_var = app._entry_updaters[0]
            self.assertIs(d_var, app.thresh_min_var)
            txt_var.set("52.5")
            parsed = safe_float(txt_var.get(), d_var.get(), 5, 80)
            d_var.set(parsed)
            app._sync_ui_to_active_parcel(normalize_bounds=True)
            self.assertEqual(app.parcel_states["Parcela B"].humidity_threshold_min, 52.5)

            # Test buton prag optim automat pentru maturitate + planta
            app.stage_var.set("Coacere / Maturitate")
            app._apply_optimal_button()
            expected = get_optimal_thresholds("Ovaz", "Coacere / Maturitate")
            self.assertEqual(app.thresh_min_var.get(), expected["min_humidity"])
            self.assertEqual(app.parcel_states["Parcela B"].plant_stage, "Coacere / Maturitate")

            # Verificam ca precipitatiile maxime nu imping panoul meteo in afara ferestrei
            win.update_idletasks()
            req_before = win.winfo_reqwidth()
            app.rain_var.set(30.0)
            app._sync_ui_to_active_parcel(normalize_bounds=True)
            win.update_idletasks()
            self.assertEqual(win.winfo_reqwidth(), req_before)

            app._on_close()
        finally:
            root.destroy()

    def test_student4_chart_redraw_and_keyboard_threshold(self) -> None:
        import tkinter as tk
        from student4_sub_istoric import HistoryAnalyticsApp

        root = tk.Tk()
        root.withdraw()
        try:
            win = tk.Toplevel(root)
            win.withdraw()
            app = HistoryAnalyticsApp(win)
            for idx in range(1, 5):
                for parcel in ("Parcela A", "Parcela B"):
                    msg = build_telemetry_payload(
                        parcel,
                        "Grau" if parcel == "Parcela A" else "Porumb",
                        30.0 + idx * 4.0,
                        24.0 + idx,
                        humidity_threshold_min=42.0 if parcel == "Parcela A" else 50.0,
                        sample_seq=idx,
                    )
                    app._on_mqtt_message("ferma/cereale/test", msg)
            app.use_pub_ref_var.set(False)
            app.ref_threshold.set("47.5")
            app._refresh_views()
            self.assertGreater(len(app.tree.get_children()), 0)
            app._on_close()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
