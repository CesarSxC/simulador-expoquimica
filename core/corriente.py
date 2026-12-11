from dataclasses import dataclass, field
from typing import Dict
from core.propiedades import (
    cp_choi_okos,
    entalpia_especifica_kJ_kg,
    calcular_composicion_proximal,
    estimar_actividad_agua,
)


@dataclass
class EnergyStream:
    tag: str
    nombre: str
    energia_kJ: float = 0.0
    potencia_kW: float = 0.0


@dataclass
class Stream:
    tag: str
    nombre: str
    T_C: float = 25.0
    P_kPa: float = 101.325
    HR_pct: float | None = None
    fase_gas: bool = False
    unidades: int | None = None
    masas_kg: Dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.masas_kg = {k: float(v) for k, v in self.masas_kg.items() if v > 1e-12}

    @property
    def masa_total_kg(self) -> float:
        return sum(self.masas_kg.values())

    @property
    def fracciones_masicas(self) -> Dict[str, float]:
        m = self.masa_total_kg
        if m <= 1e-12:
            return {}
        return {k: v / m for k, v in self.masas_kg.items()}

    @property
    def humedad_pct(self) -> float:
        if self.masa_total_kg <= 1e-12:
            return 0.0
        prox = calcular_composicion_proximal(self.fracciones_masicas)
        return round(prox["agua"] * 100.0, 2)

    @property
    def cp_kJ_kgC(self) -> float:
        return 1.88 if self.fase_gas else cp_choi_okos(self.T_C, self.fracciones_masicas)

    @property
    def entalpia_especifica_kJ_kg(self) -> float:
        return entalpia_especifica_kJ_kg(self.T_C, self.fracciones_masicas, self.fase_gas)

    @property
    def entalpia_total_kJ(self) -> float:
        return round(self.masa_total_kg * self.entalpia_especifica_kJ_kg, 2)

    @property
    def actividad_agua(self) -> float | None:
        if self.fase_gas or self.masa_total_kg <= 1e-12:
            return None
        return estimar_actividad_agua(self.fracciones_masicas)

    def clonar(self, nuevo_tag: str, nuevo_nombre: str) -> "Stream":
        return Stream(
            tag=nuevo_tag,
            nombre=nuevo_nombre,
            T_C=self.T_C,
            P_kPa=self.P_kPa,
            HR_pct=self.HR_pct,
            fase_gas=self.fase_gas,
            unidades=self.unidades,
            masas_kg=dict(self.masas_kg),
        )

    def to_workbook_dict(self) -> dict:
        m = self.masa_total_kg
        peso_unit_g = round((m * 1000.0) / self.unidades, 1) if (self.unidades and self.unidades > 0) else None
        return {
            "tag": self.tag,
            "nombre": self.nombre,
            "temperatura_C": round(self.T_C, 2),
            "presion_kPa": round(self.P_kPa, 2),
            "masa_kg": round(m, 3),
            "unidades": self.unidades,
            "peso_unitario_g": peso_unit_g,
            "humedad_pct": self.humedad_pct,
            "actividad_agua": self.actividad_agua,
            "cp_kJ_kgC": self.cp_kJ_kgC,
            "entalpia_total_kJ": self.entalpia_total_kJ,
            "fase_gas": self.fase_gas,
            "composicion_kg": {k: round(v, 3) for k, v in self.masas_kg.items()},
        }