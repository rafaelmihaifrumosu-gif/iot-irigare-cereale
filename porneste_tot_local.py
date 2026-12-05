"""Lansator rapid pentru testare locala: porneste brokerul (daca portul 1883 e liber) si cele 4 aplicatii GUI."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time

IS_FROZEN = getattr(sys, "frozen", False)
BASE_DIR = os.path.dirname(sys.executable) if IS_FROZEN else os.path.dirname(os.path.abspath(__file__))

GUI_BASENAMES = [
    "student1_publisher_senzori",
    "student2_sub_irigare",
    "student3_sub_monitor",
    "student4_sub_istoric",
]


def is_port_open(host: str, port: int) -> bool:
    """Verifica daca un broker MQTT asculta deja pe host:port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def _launch_target(basename: str) -> subprocess.Popen:
    if IS_FROZEN:
        exe_path = os.path.join(BASE_DIR, f"{basename}.exe")
        if not os.path.exists(exe_path):
            raise FileNotFoundError(f"Lipseste executabilul: {exe_path}")
        return subprocess.Popen([exe_path], cwd=BASE_DIR)
    script_path = os.path.join(BASE_DIR, f"{basename}.py")
    return subprocess.Popen([sys.executable, script_path], cwd=BASE_DIR)


def main() -> None:
    procs: list[subprocess.Popen] = []

    try:
        if not is_port_open("127.0.0.1", 1883):
            broker_target = os.path.join(BASE_DIR, "broker_local.exe" if IS_FROZEN else "broker_local.py")
            if os.path.exists(broker_target):
                print("Pornesc brokerul MQTT local (broker_local)...")
                procs.append(_launch_target("broker_local"))
                time.sleep(0.8)
            else:
                print("Brokerul separat lipseste; Student 1 va gazdui brokerul integrat la conectare.")
        else:
            print("Portul 1883 este deja activ; folosesc brokerul existent.")

        for name in GUI_BASENAMES:
            print(f"Pornesc {name}...")
            procs.append(_launch_target(name))
            time.sleep(0.35)

        print("Toate aplicatiile au fost pornite. Inchideti ferestrele sau apasati Ctrl+C pentru oprire.")
        while any(proc.poll() is None for proc in procs):
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("Opresc procesele pornite...")
    except FileNotFoundError as exc:
        print(f"EROARE: {exc}")
        input("Apasati Enter pentru a inchide...")
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.terminate()


if __name__ == "__main__":
    main()
