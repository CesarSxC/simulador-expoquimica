import json
from pathlib import Path
from core.operaciones import (
    etapa_1_pesado_ingredientes,
    etapa_2_mezclado_1,
    etapa_3_fermentacion_1,
    etapa_4_mezclado_2,
    etapa_5_pesado_corte,
    etapa_6_boleado_moldeado,
    etapa_7_fermentacion_2,
    etapa_8_corte_cruz,
    etapa_9_horneado,
    etapa_10_enfriado,
    etapa_11_embolsado,
)


def cargar_parametros_defecto() -> dict:
    ruta = Path(__file__).resolve().parent.parent / "data" / "parametros_lote.json"
    with open(ruta, "r", encoding="utf-8") as f:
        return json.load(f)


def resolver_planta_paneton(parametros: dict | None = None) -> dict:
    cfg = parametros if parametros is not None else cargar_parametros_defecto()
    op = cfg["operacion"]

    # Resolución secuencial modular de las 11 etapas
    s01, s02 = etapa_1_pesado_ingredientes(cfg)
    s03, q101 = etapa_2_mezclado_1(s01)
    s04, v101, q102 = etapa_3_fermentacion_1(s03, op["fermentacion_1"])
    s05, q103 = etapa_4_mezclado_2(s04, s02, op["mezclado_2"])
    s06, s_rec = etapa_5_pesado_corte(s05, op["corte"])
    s_pir, s07 = etapa_6_boleado_moldeado(s06, op["moldeado"])
    s08, v102, q104 = etapa_7_fermentacion_2(s07, op["fermentacion_2"])
    s09 = etapa_8_corte_cruz(s08)
    s10, v103, q105 = etapa_9_horneado(s09, op["horneado"])
    s11, v104, q106 = etapa_10_enfriado(s10, op["enfriado"])
    s_bol, s12 = etapa_11_embolsado(s11, op["embolsado"])

    corrientes_materia = [
        s01, s02, s03, s04, s05, s06, s_rec,
        s_pir, s07, s08, s09, s10, s11, s_bol, s12,
        v101, v102, v103, v104,
    ]
    corrientes_energia = [q101, q102, q103, q104, q105, q106]

    # Auditoría de conservación global de masa
    masa_entradas = s01.masa_total_kg + s02.masa_total_kg + s_pir.masa_total_kg + s_bol.masa_total_kg
    masa_salidas = (
        s12.masa_total_kg
        + s_rec.masa_total_kg
        + v101.masa_total_kg
        + v102.masa_total_kg
        + v103.masa_total_kg
        + v104.masa_total_kg
    )
    error_balance_kg = abs(masa_entradas - masa_salidas)

    masa_insumos_netos = s01.masa_total_kg + s02.masa_total_kg
    masa_paneton_neto = s11.masa_total_kg - s_pir.masa_total_kg
    rendimiento_proceso_pct = round((masa_paneton_neto / masa_insumos_netos) * 100.0, 2)

    return {
        "resumen": {
            "base_premezcla_kg": cfg["harina_total_kg"],
            "masa_insumos_kg": round(masa_insumos_netos, 2),
            "unidades_producidas": s12.unidades,
            "peso_corte_crudo_g": op["corte"]["peso_pieza_g"],
            "peso_final_sin_bolsa_g": round((s11.masa_total_kg * 1000.0) / s11.unidades, 1),
            "peso_final_embolsado_g": round((s12.masa_total_kg * 1000.0) / s12.unidades, 1),
            "rendimiento_neto_pct": rendimiento_proceso_pct,
            "actividad_agua_final": s11.actividad_agua,
            "aprobado_qc": bool((s11.actividad_agua or 1.0) < 0.85 and s11.T_C <= 28.5),
        },
        "balance_global": {
            "entradas_totales_kg": round(masa_entradas, 4),
            "salidas_totales_kg": round(masa_salidas, 4),
            "error_cierre_kg": round(error_balance_kg, 9),
            "balance_cerrado": error_balance_kg < 1e-6,
            "merma_fermentacion_1_kg": round(v101.masa_total_kg, 3),
            "merma_fermentacion_2_kg": round(v102.masa_total_kg, 3),
            "merma_horneado_kg": round(v103.masa_total_kg, 3),
            "merma_enfriamiento_kg": round(v104.masa_total_kg, 3),
        },
        "workbook": [c.to_workbook_dict() for c in corrientes_materia],
        "energia": [
            {"tag": q.tag, "nombre": q.nombre, "energia_kJ": q.energia_kJ, "potencia_kW": q.potencia_kW}
            for q in corrientes_energia
        ],
    }