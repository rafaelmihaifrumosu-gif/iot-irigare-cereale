"""Lansator rapid pentru testare locala: porneste brokerul (daca portul 1883 e liber) si cele 4 aplicatii GUI."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

GUI_SCRIPTS = [
    "student1_publisher_senzori.py",
    "student2_sub_irigare.py",
    "student3_sub_monitor.py",
    "student4_sub_istoric.py",
]


def is_port_open(host: str, port: int) -> bool:
    """Verifica daca un broker MQTT asculta deja pe host:port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def main() -> None:
    procs: list[subprocess.Popen] = []
    python_exe = sys.executable

    try:
        if not is_port_open("127.0.0.1", 1883):
            print("Pornesc brokerul MQTT local (broker_local.py)...")
            procs.append(subprocess.Popen([python_exe, "broker_local.py"], cwd=BASE_DIR))
            time.sleep(0.8)
        else:
            print("Portul 1883 este deja activ; folosesc brokerul existent.")

        for script in GUI_SCRIPTS:
            print(f"Pornesc {script}...")
            procs.append(subprocess.Popen([python_exe, script], cwd=BASE_DIR))
            time.sleep(0.3)

        print("Toate aplicatiile au fost pornite. Inchideti ferestrele sau apasati Ctrl+C pentru oprire.")
        while any(proc.poll() is None for proc in procs):
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("Opresc procesele pornite...")
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.terminate()


if __name__ == "__main__":
    main()
