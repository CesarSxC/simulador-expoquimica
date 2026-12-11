import numpy as np

T_REF_C = 25.0

# Composición proximal por componente: (agua, carbohidratos, proteinas, lipidos, cenizas)
COMPOSICION_PROXIMAL: dict[str, tuple[float, float, float, float, float]] = {
    "tegral_paneton":    (0.120, 0.665, 0.145, 0.045, 0.025),
    "harina_panetonera": (0.135, 0.720, 0.130, 0.010, 0.005),
    "agua":              (1.000, 0.000, 0.000, 0.000, 0.000),
    "levadura_fresca":   (0.700, 0.120, 0.150, 0.010, 0.020),
    "azucar":            (0.002, 0.998, 0.000, 0.000, 0.000),
    "manteca":           (0.005, 0.000, 0.000, 0.995, 0.000),
    "gluten_trigo":      (0.080, 0.140, 0.760, 0.012, 0.008),
    "mejorador":         (0.060, 0.750, 0.100, 0.040, 0.050),
    "leche_polvo":       (0.035, 0.510, 0.360, 0.015, 0.080),
    "antimoho":          (0.020, 0.000, 0.000, 0.000, 0.980),
    "sal":               (0.005, 0.000, 0.000, 0.000, 0.995),
    "yema_huevo":        (0.510, 0.036, 0.160, 0.275, 0.019),
    "emulsificantes":    (0.020, 0.180, 0.000, 0.800, 0.000),
    "azucar_invertida":  (0.220, 0.780, 0.000, 0.000, 0.000),
    "margarina":         (0.160, 0.005, 0.005, 0.810, 0.020),
    "esencias":          (0.300, 0.500, 0.000, 0.200, 0.000),
    "frutos_secos":      (0.045, 0.180, 0.180, 0.565, 0.030),
    "pirotin":           (0.050, 0.940, 0.000, 0.000, 0.010),
    "bolsa_empaque":     (0.000, 0.000, 0.000, 1.000, 0.000),
    "co2_gas":           (0.000, 0.000, 0.000, 0.000, 1.000),
    "etanol_vapor":      (0.000, 1.000, 0.000, 0.000, 0.000),
    "vapor_agua":        (1.000, 0.000, 0.000, 0.000, 0.000),
}


def calcular_composicion_proximal(fracciones_masicas: dict[str, float]) -> dict[str, float]:
    agua = carb = prot = lip = cen = 0.0
    for comp, w in fracciones_masicas.items():
        if w <= 0.0:
            continue
        p = COMPOSICION_PROXIMAL.get(comp, (0.0, 1.0, 0.0, 0.0, 0.0))
        agua += w * p[0]
        carb += w * p[1]
        prot += w * p[2]
        lip  += w * p[3]
        cen  += w * p[4]
    return {
        "agua": agua,
        "carbohidratos": carb,
        "proteinas": prot,
        "lipidos": lip,
        "cenizas": cen,
    }


def cp_choi_okos(T_C: float, fracciones_masicas: dict[str, float]) -> float:
    """
    Calcula el calor específico (kJ / kg·°C) de una mezcla alimentaria
    mediante las correlaciones polinómicas de Choi & Okos (1986).
    """
    if not fracciones_masicas:
        return 0.0
    prox = calcular_composicion_proximal(fracciones_masicas)
    T = float(T_C)

    cp_w = 4.1762 - 9.0864e-5 * T + 5.4731e-6 * (T ** 2)
    cp_c = 1.5488 + 1.9625e-3 * T - 5.9399e-6 * (T ** 2)
    cp_p = 2.0082 + 1.2089e-3 * T - 1.3129e-6 * (T ** 2)
    cp_f = 1.9842 + 1.4733e-3 * T - 4.8008e-6 * (T ** 2)
    cp_a = 1.0926 + 1.8896e-3 * T - 3.6817e-6 * (T ** 2)

    cp_mezcla = (
        prox["agua"] * cp_w
        + prox["carbohidratos"] * cp_c
        + prox["proteinas"] * cp_p
        + prox["lipidos"] * cp_f
        + prox["cenizas"] * cp_a
    )
    return round(float(cp_mezcla), 4)


def calor_latente_vaporizacion(T_C: float) -> float:
    """Calor latente de vaporización del agua (kJ/kg) en función de T (°C)."""
    return 2501.0 - 2.369 * T_C


def entalpia_especifica_kJ_kg(T_C: float, fracciones_masicas: dict[str, float], fase_gas: bool = False) -> float:
    """Entalpía específica (kJ/kg) respecto a T_ref = 25 °C."""
    cp = 1.88 if fase_gas else cp_choi_okos(T_C, fracciones_masicas)
    h_sensible = cp * (T_C - T_REF_C)
    if fase_gas:
        w_agua = fracciones_masicas.get("vapor_agua", 0.0)
        return round(h_sensible + w_agua * calor_latente_vaporizacion(T_REF_C), 3)
    return round(h_sensible, 3)


def estimar_actividad_agua(fracciones_masicas: dict[str, float]) -> float:
    """Estima la actividad de agua (aw) de la masa/panetón (ecuación tipo Ross/Norrish)."""
    prox = calcular_composicion_proximal(fracciones_masicas)
    w_agua = max(prox["agua"], 1e-6)
    w_solutos = prox["carbohidratos"] * 0.78 + prox["cenizas"] * 3.2 + prox["lipidos"] * 0.25
    moles_agua = w_agua / 0.018015
    moles_soluto = w_solutos / 0.180
    x_agua = moles_agua / (moles_agua + moles_soluto)
    aw = float(np.clip(x_agua * np.exp(-0.55 * (1.0 - x_agua) ** 2), 0.50, 0.995))
    return round(aw, 4)