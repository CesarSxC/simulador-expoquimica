import numpy as np
from core.corriente import Stream, EnergyStream
from core.propiedades import calor_latente_vaporizacion


def _sumar_masas(*diccionarios: dict[str, float]) -> dict[str, float]:
    total: dict[str, float] = {}
    for d in diccionarios:
        for k, v in d.items():
            total[k] = total.get(k, 0.0) + v
    return total


def etapa_1_pesado_ingredientes(cfg: dict) -> tuple[Stream, Stream]:
    """Etapa 1: Pesado de ingredientes separado en Parte I (Esponja) y Parte II (Refuerzo/Empaste)."""
    base_total = float(cfg["harina_total_kg"])
    frac_esp = float(cfg["fraccion_harina_esponja"])
    T_amb = float(cfg["operacion"]["T_ambiente_C"])
    T_agua = float(cfg["operacion"]["T_agua_proceso_C"])

    override = cfg.get("ingredientes_kg_override")
    if override and (override.get("parte_1") or override.get("parte_2")):
        masas_1 = {k: max(0.0, float(v)) for k, v in override.get("parte_1", {}).items() if float(v) > 0}
        masas_2 = {k: max(0.0, float(v)) for k, v in override.get("parte_2", {}).items() if float(v) > 0}
    else:
        masas_1 = {"tegral_paneton": base_total * frac_esp}
        for ing, pct in cfg["formulacion_parte_1_pct_harina_total"].items():
            masas_1[ing] = base_total * (pct / 100.0)

        masas_2 = {"tegral_paneton": base_total * (1.0 - frac_esp)}
        for ing, pct in cfg["formulacion_parte_2_pct_harina_total"].items():
            masas_2[ing] = base_total * (pct / 100.0)

    m_agua_1 = masas_1.get("agua", 0.0)
    m_tot_1 = max(sum(masas_1.values()), 1e-6)
    T_1 = ((m_tot_1 - m_agua_1) * T_amb + m_agua_1 * T_agua) / m_tot_1

    s01 = Stream(tag="S-01", nombre="Ingredientes Parte I (Esponja)", T_C=T_1, masas_kg=masas_1)

    m_agua_2 = masas_2.get("agua", 0.0)
    m_tot_2 = max(sum(masas_2.values()), 1e-6)
    T_2 = ((m_tot_2 - m_agua_2) * T_amb + m_agua_2 * T_agua) / m_tot_2

    s02 = Stream(tag="S-02", nombre="Ingredientes Parte II (Refuerzo)", T_C=T_2, masas_kg=masas_2)
    return s01, s02


def etapa_2_mezclado_1(s01: Stream) -> tuple[Stream, EnergyStream]:
    """Etapa 2: Mezclado I Parte (1 min secos + 5 min desarrollo esponja)."""
    tiempo_s = 6.0 * 60.0
    potencia_kW = round(max(1.5, s01.masa_total_kg * 0.12), 2)
    w_mec_kJ = potencia_kW * tiempo_s * 0.70

    delta_T = w_mec_kJ / (s01.masa_total_kg * s01.cp_kJ_kgC)
    s03 = s01.clonar("S-03", "Masa Esponja Cruda")
    s03.T_C = round(s01.T_C + delta_T, 2)

    q101 = EnergyStream(tag="Q-101", nombre="Trabajo Mecánico Mezclado I", energia_kJ=round(w_mec_kJ, 2), potencia_kW=potencia_kW)
    return s03, q101


def etapa_3_fermentacion_1(s03: Stream, cfg_f1: dict) -> tuple[Stream, Stream, EnergyStream]:
    """
    Etapa 3: Fermentación I (Esponja) [60-90 min, 30-32 °C, HR 75-85%].
    Estequiometría: C6H12O6 (180.16) -> 2 C2H5OH (92.14) + 2 CO2 (88.02).
    """
    t_min = float(cfg_f1["tiempo_min"])
    T_camara = float(cfg_f1["T_C"])
    HR = float(cfg_f1["HR_pct"])
    harina_1 = max(s03.masas_kg.get("tegral_paneton", 0.0) + s03.masas_kg.get("harina_panetonera", 0.0), 1e-6)
    pct_lev_1 = (s03.masas_kg.get("levadura_fresca", 0.0) / (harina_1 / 0.40)) * 100.0
    factor_lev = float(np.clip(pct_lev_1 / 1.6, 0.0, 3.0))
    k_T = 0.0028 * factor_lev * np.exp(0.065 * (T_camara - 31.0))
    
    azucar_disp = s03.masas_kg.get("azucar", 0.0)
    if azucar_disp <= 1e-6:
        base_harina = s03.masas_kg.get("tegral_paneton", 0.0) + s03.masas_kg.get("harina_panetonera", 0.0)
        azucar_disp = base_harina * 0.04
        fuente = "tegral_paneton" if s03.masas_kg.get("tegral_paneton", 0.0) > 0 else "harina_panetonera"
    else:
        fuente = "azucar"

    azucar_consumida = azucar_disp * (1.0 - np.exp(-k_T * t_min))
    co2_generado = azucar_consumida * (88.02 / 180.16)
    etanol_generado = azucar_consumida * (92.14 / 180.16)
    etanol_evaporado = etanol_generado * 0.25

    masas_s04 = dict(s03.masas_kg)
    if fuente in masas_s04:
        masas_s04[fuente] = max(0.0, masas_s04[fuente] - azucar_consumida)
    masas_s04["etanol_vapor"] = masas_s04.get("etanol_vapor", 0.0) + (etanol_generado - etanol_evaporado)

    s04 = Stream(tag="S-04", nombre="Esponja Fermentada", T_C=T_camara, HR_pct=HR, masas_kg=masas_s04)
    v101 = Stream(
        tag="V-101",
        nombre="Gases Fermentación I (CO2/Etanol)",
        T_C=T_camara,
        fase_gas=True,
        masas_kg={"co2_gas": co2_generado, "etanol_vapor": etanol_evaporado},
    )

    q_sensible = s03.masa_total_kg * s03.cp_kJ_kgC * (T_camara - s03.T_C)
    q102 = EnergyStream(tag="Q-102", nombre="Calor Cámara Fermentación I", energia_kJ=round(q_sensible, 2))
    return s04, v101, q102


def etapa_4_mezclado_2(s04: Stream, s02: Stream, cfg_m2: dict) -> tuple[Stream, EnergyStream]:
    """
    Etapa 4: Mezclado II Parte (Empaste final) [25 min, T_masa = 26 °C].
    Balance de energía entre fricción mecánica y chaqueta de enfriamiento (PID-101).
    """
    t_min = float(cfg_m2["tiempo_min"])
    T_obj = float(cfg_m2["T_objetivo_masa_C"])
    P_kW = float(cfg_m2["potencia_motor_kW"])

    masas_tot = _sumar_masas(s04.masas_kg, s02.masas_kg)
    m_tot = sum(masas_tot.values())
    T_mezcla_adiab = (
        s04.masa_total_kg * s04.cp_kJ_kgC * s04.T_C + s02.masa_total_kg * s02.cp_kJ_kgC * s02.T_C
    ) / (m_tot * s04.cp_kJ_kgC)

    s05 = Stream(tag="S-05", nombre="Masa Homogénea Empaste (26 °C)", T_C=T_obj, masas_kg=masas_tot)

    w_mec_kJ = P_kW * (t_min * 60.0) * 0.78
    q_chaqueta_kJ = m_tot * s05.cp_kJ_kgC * (T_obj - T_mezcla_adiab) - w_mec_kJ
    q103 = EnergyStream(
        tag="Q-103",
        nombre="Remoción Calor Chaqueta PID-101 (M-101)",
        energia_kJ=round(q_chaqueta_kJ, 2),
        potencia_kW=round(q_chaqueta_kJ / (t_min * 60.0), 2),
    )
    return s05, q103


def etapa_5_pesado_corte(s05: Stream, cfg_corte: dict) -> tuple[Stream, Stream]:
    """Etapa 5: Pesado y corte de la masa en porciones exactas de 950 g."""
    peso_pieza_kg = float(cfg_corte["peso_pieza_g"]) / 1000.0
    m_total = s05.masa_total_kg
    n_piezas = int(m_total // peso_pieza_kg)
    m_cortada = n_piezas * peso_pieza_kg
    factor = m_cortada / m_total

    masas_s06 = {k: v * factor for k, v in s05.masas_kg.items()}
    masas_rec = {k: v * (1.0 - factor) for k, v in s05.masas_kg.items()}

    s06 = Stream(tag="S-06", nombre="Porciones Cortadas (950 g)", T_C=s05.T_C, unidades=n_piezas, masas_kg=masas_s06)
    s_rec = Stream(tag="S-REC", nombre="Recorte Residual de Masa", T_C=s05.T_C, masas_kg=masas_rec)
    return s06, s_rec


def etapa_6_boleado_moldeado(s06: Stream, cfg_molde: dict) -> tuple[Stream, Stream]:
    """Etapa 6: Boleado y moldeado en pirotines."""
    n_piezas = s06.unidades or 0
    masa_pirotines_kg = n_piezas * (float(cfg_molde["peso_pirotin_g"]) / 1000.0)

    s_pir = Stream(tag="S-PIR", nombre="Pirotines Alimentados", T_C=s06.T_C, unidades=n_piezas, masas_kg={"pirotin": masa_pirotines_kg})

    masas_s07 = dict(s06.masas_kg)
    masas_s07["pirotin"] = masa_pirotines_kg
    s07 = Stream(tag="S-07", nombre="Masa Moldeada en Pirotines", T_C=s06.T_C, unidades=n_piezas, masas_kg=masas_s07)
    return s_pir, s07


def etapa_7_fermentacion_2(s07: Stream, cfg_f2: dict) -> tuple[Stream, Stream, EnergyStream]:
    """
    Etapa 7: Fermentación II [3 h (180 min), 30-32 °C, HR 75-85%].
    Incluye cinética de CO2/Etanol y transferencia superficial de agua según HR.
    """
    t_min = float(cfg_f2["tiempo_min"])
    T_camara = float(cfg_f2["T_C"])
    HR = float(cfg_f2["HR_pct"])

    # Actividad fermentativa modulada por T y HR
    harina_tot = max(s07.masas_kg.get("tegral_paneton", 0.0) + s07.masas_kg.get("harina_panetonera", 0.0), 1e-6)
    pct_lev_tot = (s07.masas_kg.get("levadura_fresca", 0.0) / harina_tot) * 100.0
    pct_azucar = (s07.masas_kg.get("azucar", 0.0) / harina_tot) * 100.0
    factor_lev = float(np.clip(pct_lev_tot / 1.6, 0.0, 3.0))
    factor_osm = float(np.clip(1.0 - 0.008 * max(0.0, pct_azucar - 24.0), 0.4, 1.15))
    factor_hr = float(np.clip(HR / 80.0, 0.85, 1.12))
    k_T = 0.00145 * factor_lev * factor_osm * np.exp(0.065 * (T_camara - 31.0)) * factor_hr 
    azucar_disp = s07.masas_kg.get("azucar", 0.0)
    azucar_consumida = azucar_disp * (1.0 - np.exp(-k_T * t_min))

    co2_generado = azucar_consumida * (88.02 / 180.16)
    etanol_generado = azucar_consumida * (92.14 / 180.16)
    etanol_evaporado = etanol_generado * 0.35

    # Evaporación superficial de agua por déficit de humedad relativa (1 - HR/100)
    agua_disp = s07.masas_kg.get("agua", 0.0)
    deficit_hr = max(0.0, (92.0 - HR) / 100.0)
    agua_evap_camara = min(agua_disp * 0.08 * deficit_hr * (t_min / 180.0), agua_disp * 0.05)

    masas_s08 = dict(s07.masas_kg)
    masas_s08["azucar"] = azucar_disp - azucar_consumida
    masas_s08["agua"] = agua_disp - agua_evap_camara
    masas_s08["etanol_vapor"] = masas_s08.get("etanol_vapor", 0.0) + (etanol_generado - etanol_evaporado)

    s08 = Stream(tag="S-08", nombre="Masa Fermentada Lista para Corte", T_C=T_camara, HR_pct=HR, unidades=s07.unidades, masas_kg=masas_s08)
    v102 = Stream(
        tag="V-102",
        nombre="Gases Fermentación II (CO2/Etanol/H2O)",
        T_C=T_camara,
        fase_gas=True,
        masas_kg={"co2_gas": co2_generado, "etanol_vapor": etanol_evaporado, "vapor_agua": agua_evap_camara},
    )

    q_sensible = s07.masa_total_kg * s07.cp_kJ_kgC * (T_camara - s07.T_C)
    q_latente_cam = agua_evap_camara * calor_latente_vaporizacion(T_camara)
    q104 = EnergyStream(
        tag="Q-104",
        nombre="Calor Cámara Fermentación II (PID-201)",
        energia_kJ=round(q_sensible + q_latente_cam, 2),
    )
    return s08, v102, q104


def etapa_8_corte_cruz(s08: Stream) -> Stream:
    """Etapa 8: Corte superior en forma de cruz (greñado)."""
    return s08.clonar("S-09", "Masa Greñada en Cruz")


def etapa_9_horneado(s09: Stream, cfg_horno: dict) -> tuple[Stream, Stream, EnergyStream]:
    """
    Etapa 9: Horneado [T = 160-180 °C, tiempo = 60 min].
    Evaporación de agua libre y etanol residual + cocción hasta 93 °C en centro de miga.
    """
    T_horno = float(cfg_horno["T_horno_C"])
    t_min = float(cfg_horno["tiempo_min"])
    T_miga = float(cfg_horno["T_objetivo_miga_C"])

    frac_evap_agua = np.clip(0.245 * (T_horno / 170.0) * (t_min / 60.0), 0.15, 0.35)
    agua_inicial = s09.masas_kg.get("agua", 0.0)
    agua_evaporada = agua_inicial * frac_evap_agua
    etanol_evaporado = s09.masas_kg.get("etanol_vapor", 0.0) * 0.92

    masas_s10 = dict(s09.masas_kg)
    masas_s10["agua"] = agua_inicial - agua_evaporada
    masas_s10["etanol_vapor"] = masas_s10.get("etanol_vapor", 0.0) - etanol_evaporado

    s10 = Stream(tag="S-10", nombre="Panetón Horneado (Miga 93 °C)", T_C=T_miga, unidades=s09.unidades, masas_kg=masas_s10)
    v103 = Stream(
        tag="V-103",
        nombre="Vahos de Horneado (Vapor H2O/Etanol)",
        T_C=T_horno * 0.85,
        fase_gas=True,
        masas_kg={"vapor_agua": agua_evaporada, "etanol_vapor": etanol_evaporado},
    )

    q_sensible = s09.masa_total_kg * s09.cp_kJ_kgC * (T_miga - s09.T_C)
    q_latente = agua_evaporada * calor_latente_vaporizacion(100.0)
    q_total = q_sensible + q_latente
    q105 = EnergyStream(
        tag="Q-105",
        nombre="Energía Térmica Horno (PID-301)",
        energia_kJ=round(q_total, 2),
        potencia_kW=round(q_total / (t_min * 60.0), 2),
    )
    return s10, v103, q105


def etapa_10_enfriado(s10: Stream, cfg_enf: dict) -> tuple[Stream, Stream, EnergyStream]:
    """
    Etapa 10: Enfriado invertido [5 h (300 min)].
    Por Ley de Newton, la temperatura final por convección natural no puede bajar de T_ambiente_C.
    """
    t_min = float(cfg_enf["tiempo_min"])
    T_obj = float(cfg_enf["T_objetivo_salida_C"])
    T_amb = float(cfg_enf.get("T_ambiente_C", 25.0))
    T_salida = max(T_obj, T_amb)

    agua_disp = s10.masas_kg.get("agua", 0.0)
    factor_evap = max(0.015, 0.042 * ((s10.T_C - T_salida) / max(s10.T_C - 28.0, 1.0)))
    agua_evap_enf = min(agua_disp * factor_evap, s10.masa_total_kg * 0.010)

    masas_s11 = dict(s10.masas_kg)
    masas_s11["agua"] = agua_disp - agua_evap_enf

    s11 = Stream(tag="S-11", nombre=f"Panetón Enfriado ({T_salida:.1f} °C)", T_C=T_salida, unidades=s10.unidades, masas_kg=masas_s11)
    v104 = Stream(
        tag="V-104",
        nombre="Evaporación Residual Enfriamiento",
        T_C=(s10.T_C + T_salida) / 2.0,
        fase_gas=True,
        masas_kg={"vapor_agua": agua_evap_enf},
    )

    q_enf = s10.masa_total_kg * s10.cp_kJ_kgC * (T_salida - s10.T_C)
    q106 = EnergyStream(
        tag="Q-106",
        nombre="Calor Removido Túnel Enfriamiento",
        energia_kJ=round(q_enf, 2),
        potencia_kW=round(q_enf / (t_min * 60.0), 2),
    )
    return s11, v104, q106


def etapa_11_embolsado(s11: Stream, cfg_emb: dict) -> tuple[Stream, Stream]:
    """Etapa 11: Embolsado y sellado hermético."""
    n_piezas = s11.unidades or 0
    masa_bolsas_kg = n_piezas * (float(cfg_emb["peso_bolsa_g"]) / 1000.0)

    s_bol = Stream(
        tag="S-BOL",
        nombre="Bolsas Polipropileno 12x18x2 + Conservador",
        T_C=s11.T_C,
        unidades=n_piezas,
        masas_kg={"bolsa_empaque": masa_bolsas_kg},
    )

    masas_s12 = dict(s11.masas_kg)
    masas_s12["bolsa_empaque"] = masa_bolsas_kg
    s12 = Stream(
        tag="S-12",
        nombre="Panetón 900g Embolsado (Producto Terminado)",
        T_C=s11.T_C,
        unidades=n_piezas,
        masas_kg=masas_s12,
    )
    return s_bol, s12