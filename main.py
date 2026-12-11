import copy
import io
import numpy as np
import pandas as pd
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core.solver import cargar_parametros_defecto, resolver_planta_paneton
from core.control_pid import simular_dinamica_batch

app = FastAPI(
    title="Simulador HYSYS Panetón - Método Indirecto",
    description="Motor fenomenológico secuencial modular (Choi & Okos + Control PID + Reología/Shelf-Life)",
    version="1.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class IngredientesOverride(BaseModel):
    parte_1: dict[str, float] | None = None
    parte_2: dict[str, float] | None = None


class ParametrosSimulacion(BaseModel):
    base_premezcla_kg: float = Field(default=25.0, ge=5.0, le=1000.0)
    peso_pieza_g: float = Field(default=950.0, ge=80.0, le=1500.0)
    T_ambiente_C: float = Field(default=25.0, ge=10.0, le=45.0)
    T_fermentacion_1_C: float = Field(default=31.0, ge=28.0, le=35.0)
    tiempo_fermentacion_1_min: float = Field(default=60.0, ge=45.0, le=120.0)
    T_fermentacion_2_C: float = Field(default=31.0, ge=28.0, le=35.0)
    HR_fermentacion_2_pct: float = Field(default=80.0, ge=60.0, le=95.0)
    T_horno_C: float = Field(default=160.0, ge=150.0, le=185.0)
    tiempo_horneado_min: float | None = Field(default=None, ge=15.0, le=90.0)
    ingredientes_override: IngredientesOverride | None = None


def _construir_config(params: ParametrosSimulacion | None) -> dict:
    cfg = copy.deepcopy(cargar_parametros_defecto())
    if params is None:
        cfg["operacion"]["enfriado"]["T_ambiente_C"] = cfg["operacion"]["T_ambiente_C"]
        return cfg

    cfg["harina_total_kg"] = params.base_premezcla_kg
    cfg["operacion"]["T_ambiente_C"] = params.T_ambiente_C
    cfg["operacion"]["enfriado"]["T_ambiente_C"] = params.T_ambiente_C
    cfg["operacion"]["fermentacion_1"]["T_C"] = params.T_fermentacion_1_C
    cfg["operacion"]["fermentacion_1"]["tiempo_min"] = params.tiempo_fermentacion_1_min
    cfg["operacion"]["fermentacion_2"]["T_C"] = params.T_fermentacion_2_C
    cfg["operacion"]["fermentacion_2"]["HR_pct"] = params.HR_fermentacion_2_pct
    cfg["operacion"]["horneado"]["T_horno_C"] = params.T_horno_C

    # Escalado de formato (SKU) por similitud geométrica y Número de Fourier (Fo = alfa*t/R^2)
    factor_masa = params.peso_pieza_g / 950.0
    factor_superficie = factor_masa ** (2.0 / 3.0)
    cfg["operacion"]["corte"]["peso_pieza_g"] = params.peso_pieza_g
    cfg["operacion"]["moldeado"]["peso_pirotin_g"] = round(24.0 * factor_superficie, 2)
    cfg["operacion"]["embolsado"]["peso_bolsa_g"] = round(12.0 * factor_superficie, 2)

    tiempo_fourier = round(60.0 * factor_superficie, 1)
    cfg["operacion"]["horneado"]["tiempo_fourier_sugerido_min"] = tiempo_fourier
    cfg["operacion"]["horneado"]["tiempo_min"] = (
        params.tiempo_horneado_min if params.tiempo_horneado_min is not None else tiempo_fourier
    )

    if params.ingredientes_override is not None:
        cfg["ingredientes_kg_override"] = {
            "parte_1": params.ingredientes_override.parte_1 or {},
            "parte_2": params.ingredientes_override.parte_2 or {},
        }
    return cfg


def _calcular_formulacion_actual(cfg: dict) -> dict:
    """Devuelve los kilos exactos de cada insumo usado en Parte I y Parte II."""
    override = cfg.get("ingredientes_kg_override")
    if override and (override.get("parte_1") or override.get("parte_2")):
        p1 = {k: round(float(v), 4) for k, v in override.get("parte_1", {}).items()}
        p2 = {k: round(float(v), 4) for k, v in override.get("parte_2", {}).items()}
        return {"modo": "personalizado", "parte_1_kg": p1, "parte_2_kg": p2}

    base_total = float(cfg["harina_total_kg"])
    frac_esp = float(cfg["fraccion_harina_esponja"])

    p1 = {"tegral_paneton": round(base_total * frac_esp, 4)}
    for ing, pct in cfg["formulacion_parte_1_pct_harina_total"].items():
        p1[ing] = round(base_total * (pct / 100.0), 4)

    p2 = {"tegral_paneton": round(base_total * (1.0 - frac_esp), 4)}
    for ing, pct in cfg["formulacion_parte_2_pct_harina_total"].items():
        p2[ing] = round(base_total * (pct / 100.0), 4)

    return {"modo": "premezcla_base", "parte_1_kg": p1, "parte_2_kg": p2}


def _evaluar_reologia_y_vida_util(cfg: dict, res: dict, form: dict) -> dict:
    """Evalúa viabilidad reológica de la fórmula, escalado Fourier y días de vida útil."""
    tot_ing: dict[str, float] = {}
    for p in (form["parte_1_kg"], form["parte_2_kg"]):
        for k, v in p.items():
            tot_ing[k] = tot_ing.get(k, 0.0) + float(v)

    harina_base = max(
        tot_ing.get("tegral_paneton", 0.0) + tot_ing.get("harina_panetonera", 0.0),
        1e-6,
    )
    agua_tot = tot_ing.get("agua", 0.0)
    azucar_tot = tot_ing.get("azucar", 0.0) + tot_ing.get("azucar_invertida", 0.0)
    grasa_tot = tot_ing.get("manteca", 0.0) + tot_ing.get("margarina", 0.0)
    frutas_tot = tot_ing.get("frutos_secos", 0.0) + tot_ing.get("pasas", 0.0) + tot_ing.get("frutas_confitadas", 0.0)

    masa_sin_frutas = max(sum(tot_ing.values()) - frutas_tot, 1e-6)

    hidratacion_pct = round((agua_tot / harina_base) * 100.0, 1)
    carga_osmotica_pct = round(((azucar_tot + grasa_tot) / harina_base) * 100.0, 1)
    carga_inclusiones_pct = round((frutas_tot / masa_sin_frutas) * 100.0, 1)

    alertas = []
    if hidratacion_pct < 45.0:
        alertas.append(f"Hidratación baja ({hidratacion_pct}% < 45%): masa rígida y miga seca")
    elif hidratacion_pct > 58.0:
        alertas.append(f"Hidratación alta ({hidratacion_pct}% > 58%): masa pegajosa, riesgo de colapso")

    if carga_osmotica_pct > 65.0:
        alertas.append(f"Alta carga osmótica ({carga_osmotica_pct}% > 65%): inhibición de levadura")

    if carga_inclusiones_pct > 40.0:
        alertas.append(f"Exceso de frutas/pasas ({carga_inclusiones_pct}% > 40%): ruptura de red de gluten")

    # Predicción de vida útil en anaquel (modelo tipo Labuza en función de aw y T_ambiente)
    aw_final = float(res["resumen"]["actividad_agua_final"])
    t_amb = float(cfg["operacion"]["T_ambiente_C"])
    dias_base = 90.0 * np.exp(-18.5 * (aw_final - 0.818)) * np.exp(-0.045 * (t_amb - 25.0))
    if aw_final > 0.85:
        dias_base *= 0.45  # Penalización severa por riesgo fúngico (Aspergillus/Penicillium)
        alertas.append(f"aw crítica ({aw_final:.4f} > 0.85): vida útil reducida por riesgo de mohos")

    vida_util_dias = int(np.clip(round(dias_base), 5, 150))

    return {
        "hidratacion_panadera_pct": hidratacion_pct,
        "carga_osmotica_pct": carga_osmotica_pct,
        "carga_inclusiones_pct": carga_inclusiones_pct,
        "reologia_viable": len(alertas) == 0,
        "alertas_formulacion": alertas if alertas else ["Formulación equilibrada (ventana reológica óptima)"],
        "peso_corte_g": float(cfg["operacion"]["corte"]["peso_pieza_g"]),
        "tiempo_horno_fourier_min": float(cfg["operacion"]["horneado"]["tiempo_fourier_sugerido_min"]),
        "tiempo_horno_aplicado_min": float(cfg["operacion"]["horneado"]["tiempo_min"]),
        "vida_util_estimada_dias": vida_util_dias,
    }


def _calcular_kpis_eficiencia(cfg: dict, res: dict) -> dict:
    """Calcula indicadores de eficiencia másica, corte, energía específica y cascada."""
    streams = {c["tag"]: c for c in res["workbook"]}
    m_s01 = float(streams["S-01"]["masa_kg"])
    m_s02 = float(streams["S-02"]["masa_kg"])
    m_entrada = m_s01 + m_s02
    m_s05 = float(streams["S-05"]["masa_kg"])
    m_s06 = float(streams["S-06"]["masa_kg"])
    m_s11 = float(streams["S-11"]["masa_kg"])

    v101 = float(streams["V-101"]["masa_kg"])
    s_rec = float(streams["S-REC"]["masa_kg"])
    v102 = float(streams["V-102"]["masa_kg"])
    v103 = float(streams["V-103"]["masa_kg"])
    v104 = float(streams["V-104"]["masa_kg"])

    rendimiento_masico_pct = round((m_s11 / m_entrada) * 100.0, 2) if m_entrada > 0 else 0.0
    eficiencia_corte_pct = round((m_s06 / m_s05) * 100.0, 2) if m_s05 > 0 else 0.0

    energia_abs_total_kJ = sum(abs(float(e["energia_kJ"])) for e in res["energia"])
    consumo_especifico_kJ_kg = round(energia_abs_total_kJ / m_s11, 1) if m_s11 > 0 else 0.0

    hr_f2 = float(cfg["operacion"]["fermentacion_2"]["HR_pct"])
    if hr_f2 < 75.0:
        alerta_hr = "Baja HR (<75%): riesgo de encostramiento superficial"
    elif hr_f2 > 88.0:
        alerta_hr = "Alta HR (>88%): riesgo de condensación en pirotín"
    else:
        alerta_hr = "HR óptima (75%–85%)"

    t_amb = float(cfg["operacion"]["T_ambiente_C"])
    t_s11 = float(streams["S-11"]["temperatura_C"])
    requiere_tunel_frio = t_amb > 28.0

    return {
        "rendimiento_masico_pct": rendimiento_masico_pct,
        "eficiencia_corte_pct": eficiencia_corte_pct,
        "consumo_especifico_kJ_kg": consumo_especifico_kJ_kg,
        "energia_total_abs_kJ": round(energia_abs_total_kJ, 1),
        "alerta_hr_ferm2": alerta_hr,
        "requiere_tunel_frio": requiere_tunel_frio,
        "temp_salida_enfriado_C": t_s11,
        "cascada_masa": [
            {"etapa": "Entrada Total", "tag": "S-01+02", "valor_kg": round(m_entrada, 3), "tipo": "total"},
            {"etapa": "Ferm. I", "tag": "V-101", "valor_kg": round(-v101, 3), "tipo": "merma"},
            {"etapa": "Recorte", "tag": "S-REC", "valor_kg": round(-s_rec, 3), "tipo": "merma"},
            {"etapa": "Ferm. II", "tag": "V-102", "valor_kg": round(-v102, 3), "tipo": "merma"},
            {"etapa": "Horneado", "tag": "V-103", "valor_kg": round(-v103, 3), "tipo": "merma"},
            {"etapa": "Enfriado", "tag": "V-104", "valor_kg": round(-v104, 3), "tipo": "merma"},
            {"etapa": "Producto Neto", "tag": "S-11", "valor_kg": round(m_s11, 3), "tipo": "total"},
        ],
    }


def _ejecutar_case_study(cfg_base: dict) -> list[dict]:
    """Barrido paramétrico estilo HYSYS Case Study sobre T_horno (160-180 °C)."""
    casos = []
    for t_horno in [160.0, 170.0, 180.0]:
        cfg_caso = copy.deepcopy(cfg_base)
        cfg_caso["operacion"]["horneado"]["T_horno_C"] = t_horno
        res = resolver_planta_paneton(cfg_caso)
        q_horno = next((e["energia_kJ"] for e in res["energia"] if e["tag"] == "Q-105"), 0.0)
        casos.append({
            "T_horno_C": t_horno,
            "unidades": res["resumen"]["unidades_producidas"],
            "peso_final_neto_g": res["resumen"]["peso_final_sin_bolsa_g"],
            "merma_horno_kg": res["balance_global"]["merma_horneado_kg"],
            "actividad_agua_aw": res["resumen"]["actividad_agua_final"],
            "energia_horno_kJ": q_horno,
            "aprobado_qc": res["resumen"]["aprobado_qc"],
        })
    return casos


@app.get("/api/estado")
def estado_servidor():
    return {
        "status": "online",
        "motor": "Python Secuencial Modular (Choi & Okos + Control PID + Reología/Shelf-Life)",
        "metodo": "Indirecto (Esponja 40% + Refuerzo 60%)",
    }


@app.post("/api/simular")
def ejecutar_simulacion(params: ParametrosSimulacion | None = None):
    cfg = _construir_config(params)
    resultado = resolver_planta_paneton(cfg)
    form = _calcular_formulacion_actual(cfg)
    resultado["formulacion_actual"] = form
    resultado["calidad_reologia"] = _evaluar_reologia_y_vida_util(cfg, resultado, form)
    resultado["eficiencia"] = _calcular_kpis_eficiencia(cfg, resultado)
    resultado["dinamica"] = simular_dinamica_batch(cfg)
    resultado["case_study"] = _ejecutar_case_study(cfg)
    return resultado


@app.get("/api/workbook-excel")
def exportar_workbook_excel(
    base_premezcla_kg: float = 25.0,
    peso_pieza_g: float = 950.0,
    T_ambiente_C: float = 25.0,
    T_horno_C: float = 160.0,
    tiempo_fermentacion_1_min: float = 60.0,
):
    params = ParametrosSimulacion(
        base_premezcla_kg=base_premezcla_kg,
        peso_pieza_g=peso_pieza_g,
        T_ambiente_C=T_ambiente_C,
        T_horno_C=T_horno_C,
        tiempo_fermentacion_1_min=tiempo_fermentacion_1_min,
    )
    cfg = _construir_config(params)
    res = resolver_planta_paneton(cfg)
    form = _calcular_formulacion_actual(cfg)
    reol = _evaluar_reologia_y_vida_util(cfg, res, form)
    efic = _calcular_kpis_eficiencia(cfg, res)
    casos = _ejecutar_case_study(cfg)

    df_corrientes = pd.DataFrame([
        {
            "TAG": c["tag"],
            "Corriente": c["nombre"],
            "Temperatura (°C)": c["temperatura_C"],
            "Presión (kPa)": c["presion_kPa"],
            "Masa Total (kg)": c["masa_kg"],
            "Unidades": c["unidades"] if c["unidades"] is not None else "-",
            "Peso Unitario (g)": c["peso_unitario_g"] if c["peso_unitario_g"] is not None else "-",
            "Humedad (%)": c["humedad_pct"],
            "Actividad Agua (aw)": c["actividad_agua"] if c["actividad_agua"] is not None else "-",
            "Cp (kJ/kg·°C)": c["cp_kJ_kgC"],
            "Entalpía Total (kJ)": c["entalpia_total_kJ"],
        }
        for c in res["workbook"]
    ])
    df_energia = pd.DataFrame(res["energia"])
    df_casos = pd.DataFrame(casos)
    df_eficiencia = pd.DataFrame(efic["cascada_masa"])
    df_reologia = pd.DataFrame([{k: str(v) if isinstance(v, list) else v for k, v in reol.items()}])

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        df_corrientes.to_excel(writer, sheet_name="Workbook_Corrientes", index=False)
        df_energia.to_excel(writer, sheet_name="Balances_Energia", index=False)
        df_eficiencia.to_excel(writer, sheet_name="Eficiencia_Cascada", index=False)
        df_reologia.to_excel(writer, sheet_name="Reologia_VidaUtil", index=False)
        df_casos.to_excel(writer, sheet_name="Case_Study_Horno", index=False)
    buffer.seek(0)

    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=Workbook_HYSYS_Paneton.xlsx"},
    )