"""Logica de domeniu testabila: simulare camp (Publisher) si prelucrare (Subscriberi 2-4)."""

from __future__ import annotations

import csv
import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from common.mqtt_config import (
    DEFAULT_PARCEL_CROPS,
    DEFAULT_PARCEL_STAGES,
    get_optimal_thresholds,
)


def safe_float(value: Any, default: float, min_val: float | None = None, max_val: float | None = None) -> float:
    """Converteste sigur o valoare text/Tk in float, aplicand limite optionale."""
    try:
        parsed = float(str(value).strip().replace(",", "."))
        if math.isnan(parsed) or math.isinf(parsed):
            return default
    except (ValueError, TypeError):
        return default
    if min_val is not None:
        parsed = max(min_val, parsed)
    if max_val is not None:
        parsed = min(max_val, parsed)
    return parsed


def monotone_cubic_interpolate(
    xs: list[float],
    ys: list[float],
    samples_per_segment: int = 10,
) -> tuple[list[float], list[float]]:
    """Interpolare cubica monotona (Fritsch-Carlson) pentru curbe fluide fara overshoot."""
    n = len(xs)
    if n <= 2 or len(ys) != n:
        return list(xs), list(ys)

    secants = [
        (ys[i + 1] - ys[i]) / max(xs[i + 1] - xs[i], 1e-9)
        for i in range(n - 1)
    ]
    tangents = [0.0] * n
    tangents[0] = secants[0]
    tangents[-1] = secants[-1]
    for i in range(1, n - 1):
        if secants[i - 1] * secants[i] <= 0.0:
            tangents[i] = 0.0
        else:
            tangents[i] = (secants[i - 1] + secants[i]) / 2.0

    for i in range(n - 1):
        if abs(secants[i]) < 1e-9:
            tangents[i] = 0.0
            tangents[i + 1] = 0.0
        else:
            a = tangents[i] / secants[i]
            b = tangents[i + 1] / secants[i]
            sq = a * a + b * b
            if sq > 9.0:
                tau = 3.0 / math.sqrt(sq)
                tangents[i] = tau * a * secants[i]
                tangents[i + 1] = tau * b * secants[i]

    out_x: list[float] = []
    out_y: list[float] = []
    for i in range(n - 1):
        h = xs[i + 1] - xs[i]
        for s in range(samples_per_segment):
            t = s / samples_per_segment
            t2 = t * t
            t3 = t2 * t
            h00 = 2 * t3 - 3 * t2 + 1
            h10 = t3 - 2 * t2 + t
            h01 = -2 * t3 + 3 * t2
            h11 = t3 - t2
            out_x.append(xs[i] + t * h)
            out_y.append(h00 * ys[i] + h10 * h * tangents[i] + h01 * ys[i + 1] + h11 * h * tangents[i + 1])

    out_x.append(xs[-1])
    out_y.append(ys[-1])
    return out_x, out_y


SOIL_EVAPORATION_FACTOR: dict[str, float] = {
    "Argilos": 0.75,
    "Lutos": 1.0,
    "Nisipos": 1.35,
}


@dataclass
class ParcelSimulationState:
    """Starea persistenta a unei parcele in aplicatia Publisher."""

    parcel: str
    crop: str
    plant_stage: str = "Infratire / Crestere"
    soil_type: str = "Lutos"
    soil_humidity: float = 46.0
    humidity_threshold_min: float = 38.0
    humidity_threshold_max: float = 65.0
    heat_threshold: float = 32.0
    air_temp: float = 24.0
    rain_mm: float = 0.0
    tank_level: float = 85.0
    flow_rate_lpm: float = 25.0
    irrigation_mode: str = "Automat"
    valve_open: bool = False

    @classmethod
    def create_default(cls, parcel: str) -> "ParcelSimulationState":
        crop = DEFAULT_PARCEL_CROPS.get(parcel, "Grau")
        stage = DEFAULT_PARCEL_STAGES.get(parcel, "Infratire / Crestere")
        profile = get_optimal_thresholds(crop, stage)
        initial_hum = {
            "Parcela A": 44.0,
            "Parcela B": 36.0,
            "Parcela C": 54.0,
        }.get(parcel, 45.0)
        return cls(
            parcel=parcel,
            crop=crop,
            plant_stage=stage,
            soil_humidity=initial_hum,
            humidity_threshold_min=profile["min_humidity"],
            humidity_threshold_max=profile["max_humidity"],
            heat_threshold=profile["max_temp"],
        )

    def apply_crop_defaults(self, crop: str, plant_stage: str | None = None) -> None:
        """Actualizeaza cultura/maturitatea si incarca pragurile optime corespunzatoare."""
        self.crop = crop
        if plant_stage is not None:
            self.plant_stage = plant_stage
        self.apply_optimal_thresholds()

    def apply_optimal_thresholds(self) -> dict[str, float]:
        """Seteaza automat pragurile cele mai optime pentru cultura si maturitatea curenta."""
        profile = get_optimal_thresholds(self.crop, self.plant_stage)
        self.humidity_threshold_min = profile["min_humidity"]
        self.humidity_threshold_max = profile["max_humidity"]
        self.heat_threshold = profile["max_temp"]
        return profile

    def step(self, dt_seconds: float = 2.0) -> None:
        """Simuleaza un pas fizic: ploaia umple rezervorul, decide valva si actualizeaza umiditatea."""
        scale = max(dt_seconds, 0.5) / 2.0

        # Colectarea apei de ploaie umple rezervorul gradual cu debitul precipitatiilor
        if self.rain_mm > 0.0:
            tank_gain = (self.rain_mm * 0.04) * scale
            self.tank_level = round(min(100.0, self.tank_level + tank_gain), 1)

        effective_max = max(self.humidity_threshold_max, self.humidity_threshold_min + 2.0)

        if self.tank_level <= 5.0:
            self.valve_open = False
        elif self.irrigation_mode == "Fortat PORNIT":
            self.valve_open = True
        elif self.irrigation_mode == "Fortat OPRIT":
            self.valve_open = False
        else:
            if not self.valve_open and self.soil_humidity < self.humidity_threshold_min:
                self.valve_open = True
            elif self.valve_open and self.soil_humidity >= effective_max:
                self.valve_open = False

        soil_factor = SOIL_EVAPORATION_FACTOR.get(self.soil_type, 1.0)
        evaporation = (0.25 + max(0.0, self.air_temp - 18.0) * 0.045) * soil_factor * scale
        rain_gain = (self.rain_mm * 0.22) * scale

        irrigation_gain = 0.0
        if self.valve_open:
            irrigation_gain = (1.6 + (self.flow_rate_lpm / 25.0) * 1.4) * scale
            tank_drop = (0.35 + (self.flow_rate_lpm / 60.0) * 0.35) * scale
            self.tank_level = round(max(0.0, self.tank_level - tank_drop), 1)
            if self.tank_level <= 5.0:
                self.valve_open = False

        next_humidity = self.soil_humidity - evaporation + rain_gain + irrigation_gain
        self.soil_humidity = round(max(0.0, min(100.0, next_humidity)), 1)


@dataclass
class IrrigationDecision:
    """Rezultatul evaluarii unei citiri de umiditate de catre controlerul de irigare."""

    pump_on: bool
    valve_open: bool
    action_changed: bool
    reason: str
    liters_added: float


@dataclass
class IrrigationControllerState:
    """Masina de stari cu histerezis pentru pornirea/oprirea pompei si electrovalvei."""

    pump_on: bool = False
    total_liters: float = 0.0
    cycles_count: int = 0
    last_humidity: float | None = None
    humidity_trend: str = "stabil"
    last_reason: str = "In asteptare date senzori"

    def evaluate(
        self,
        soil_humidity: float,
        tank_level: float,
        start_threshold: float,
        stop_threshold: float,
        mode: str,
        flow_rate_lpm: float,
        interval_sec: float = 2.0,
        manual_pump_on: bool = False,
    ) -> IrrigationDecision:
        """Actualizeaza starea pompei pe baza modului de lucru si a pragurilor setate."""
        previous = self.pump_on
        effective_stop = max(stop_threshold, start_threshold + 1.0)

        if self.last_humidity is not None:
            diff = soil_humidity - self.last_humidity
            if diff > 0.15:
                self.humidity_trend = f"creste (+{diff:.1f}%)"
            elif diff < -0.15:
                self.humidity_trend = f"scade ({diff:.1f}%)"
            else:
                self.humidity_trend = "stabil"
        self.last_humidity = soil_humidity

        if tank_level <= 5.0:
            self.pump_on = False
            reason = f"OPRIRE PROTECTIE: nivel rezervor critic ({tank_level:.1f}%)"
        elif mode == "Manual":
            self.pump_on = bool(manual_pump_on)
            reason = "Mod MANUAL: pompa PORNITA de operator" if self.pump_on else "Mod MANUAL: pompa OPRITA"
        elif mode == "Fortat OPRIT":
            self.pump_on = False
            reason = "Publisher: mod FORTAT OPRIT"
        elif mode == "Fortat PORNIT":
            self.pump_on = True
            reason = "Publisher: mod FORTAT PORNIT"
        else:
            if not self.pump_on and soil_humidity < start_threshold:
                self.pump_on = True
                reason = f"PORNIRE AUTO: umiditate {soil_humidity:.1f}% < prag {start_threshold:.1f}%"
            elif self.pump_on and soil_humidity >= effective_stop:
                self.pump_on = False
                reason = f"OPRIRE AUTO: umiditate {soil_humidity:.1f}% >= tinta {effective_stop:.1f}%"
            elif self.pump_on:
                reason = f"Irigare activa ({soil_humidity:.1f}% -> tinta {effective_stop:.1f}%)"
            else:
                reason = f"Sol adecvat ({soil_humidity:.1f}% >= prag {start_threshold:.1f}%)"

        action_changed = self.pump_on != previous
        if action_changed and self.pump_on:
            self.cycles_count += 1

        liters_added = 0.0
        if self.pump_on:
            liters_added = round((flow_rate_lpm / 60.0) * max(interval_sec, 0.5), 2)
            self.total_liters = round(self.total_liters + liters_added, 2)

        self.last_reason = reason
        return IrrigationDecision(
            pump_on=self.pump_on,
            valve_open=self.pump_on,
            action_changed=action_changed,
            reason=reason,
            liters_added=liters_added,
        )


@dataclass
class CropHealthAssessment:
    """Evaluarea gradului de irigare si a stresului termic/hidric pentru o parcela."""

    level: str  # CRITIC | AVERTIZARE | OPTIM | EXCES
    title: str
    recommendation: str
    color: str
    stress_index: int  # 0..100


def evaluate_crop_status(
    soil_humidity: float,
    air_temp: float,
    rain_mm: float,
    drought_threshold: float = 30.0,
    optimal_min: float = 40.0,
    excess_threshold: float = 80.0,
    heat_threshold: float = 33.0,
) -> CropHealthAssessment:
    """Clasifica starea culturii de cereale pe baza pragurilor configurate."""
    if soil_humidity < drought_threshold:
        stress = min(100, int(65 + (drought_threshold - soil_humidity) * 1.5 + max(0.0, air_temp - 25.0)))
        return CropHealthAssessment(
            level="CRITIC",
            title="Seceta critica",
            recommendation="Porniti irigarea de urgenta; risc de ofilire.",
            color="#dc2626",
            stress_index=stress,
        )

    if soil_humidity > excess_threshold:
        stress = min(100, int(50 + (soil_humidity - excess_threshold) * 2.0))
        return CropHealthAssessment(
            level="EXCES",
            title="Supra-irigare",
            recommendation="Opriti irigarea; verificati drenajul parcelei.",
            color="#2563eb",
            stress_index=stress,
        )

    if soil_humidity < optimal_min or (air_temp >= heat_threshold and rain_mm < 1.0):
        stress = min(85, int(35 + max(0.0, optimal_min - soil_humidity) * 1.5 + max(0.0, air_temp - heat_threshold) * 4))
        details = []
        if soil_humidity < optimal_min:
            details.append("umiditate sub prag")
        if air_temp >= heat_threshold:
            details.append(f"canicula ({air_temp:.1f}°C)")
        return CropHealthAssessment(
            level="AVERTIZARE",
            title="Necesita atentie",
            recommendation=f"Irigare recomandata ({', '.join(details)}).",
            color="#d97706",
            stress_index=stress,
        )

    stress = max(0, min(25, int(abs(soil_humidity - ((optimal_min + excess_threshold) / 2.0)) * 0.5)))
    return CropHealthAssessment(
        level="OPTIM",
        title="Grad optim de irigare",
        recommendation="Cultura se dezvolta in parametri normali.",
        color="#16a34a",
        stress_index=stress,
    )


@dataclass
class TelemetryHistoryStore:
    """Stocheaza istoricul citirilor, calculeaza statistici si exporta CSV."""

    maxlen: int = 500
    records: deque[dict[str, Any]] = field(init=False)

    def __post_init__(self) -> None:
        self.records = deque(maxlen=self.maxlen)

    def add(self, payload: dict[str, Any]) -> None:
        """Adauga o citire valida in istoric."""
        self.records.append(dict(payload))

    def clear(self) -> None:
        """Goleste istoricul inregistrat."""
        self.records.clear()

    def query(
        self,
        parcel_filter: str = "Toate",
        crop_filter: str = "Toate",
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Returneaza ultimele `limit` inregistrari filtrate dupa parcela si cultura."""
        filtered = [
            rec
            for rec in self.records
            if (parcel_filter == "Toate" or rec["parcel"] == parcel_filter)
            and (crop_filter == "Toate" or rec["crop"] == crop_filter)
        ]
        if limit > 0:
            return filtered[-limit:]
        return filtered

    def compute_stats(self, items: list[dict[str, Any]]) -> dict[str, float | int]:
        """Calculeaza statisticile de baza pentru setul filtrat."""
        if not items:
            return {
                "count": 0,
                "hum_min": 0.0,
                "hum_max": 0.0,
                "hum_avg": 0.0,
                "temp_min": 0.0,
                "temp_max": 0.0,
                "temp_avg": 0.0,
            }
        hums = [float(item["soil_humidity"]) for item in items]
        temps = [float(item["air_temp"]) for item in items]
        return {
            "count": len(items),
            "hum_min": round(min(hums), 1),
            "hum_max": round(max(hums), 1),
            "hum_avg": round(sum(hums) / len(hums), 1),
            "temp_min": round(min(temps), 1),
            "temp_max": round(max(temps), 1),
            "temp_avg": round(sum(temps) / len(temps), 1),
        }

    def export_csv(self, filepath: str, items: list[dict[str, Any]] | None = None) -> int:
        """Exporta inregistrarile intr-un fisier CSV si returneaza numarul de randuri scrise."""
        rows = list(self.records) if items is None else items
        fieldnames = [
            "timestamp",
            "seq",
            "parcel",
            "crop",
            "plant_stage",
            "soil_type",
            "soil_humidity",
            "humidity_threshold_min",
            "humidity_threshold_max",
            "air_temp",
            "rain_mm",
            "tank_level",
            "flow_rate_lpm",
            "irrigation_mode",
            "valve_open",
            "query_mode",
        ]
        with open(filepath, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow({key: row.get(key, "") for key in fieldnames})
        return len(rows)
