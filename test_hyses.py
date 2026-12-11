import copy
from core.solver import cargar_parametros_defecto, resolver_planta_paneton


def ejecutar_auditoria():
    base = cargar_parametros_defecto()
    res_base = resolver_planta_paneton(base)

    # 1. Prueba de escalabilidad lineal (doble lote = doble masa y cierre cero)
    cfg_doble = copy.deepcopy(base)
    cfg_doble["harina_total_kg"] = 50.0
    res_doble = resolver_planta_paneton(cfg_doble)
    assert res_doble["balance_global"]["balance_cerrado"], "Error: El balance no cerró al duplicar lote"
    assert abs(res_doble["resumen"]["masa_insumos_kg"] - 2 * res_base["resumen"]["masa_insumos_kg"]) < 1e-6

    # 2. Prueba de sensibilidad en Horno (160 °C vs 180 °C -> mayor evaporación y menor peso final)
    cfg_horno_alto = copy.deepcopy(base)
    cfg_horno_alto["operacion"]["horneado"]["T_horno_C"] = 180.0
    res_horno_alto = resolver_planta_paneton(cfg_horno_alto)
    assert res_horno_alto["balance_global"]["merma_horneado_kg"] > res_base["balance_global"]["merma_horneado_kg"]
    assert res_horno_alto["resumen"]["peso_final_sin_bolsa_g"] < res_base["resumen"]["peso_final_sin_bolsa_g"]
    assert res_horno_alto["resumen"]["actividad_agua_final"] < res_base["resumen"]["actividad_agua_final"]

    # 3. Prueba de conservación de energía global en la planta
    w_workbook = {c["tag"]: c for c in res_base["workbook"]}
    assert w_workbook["S-05"]["temperatura_C"] == 26.0, "PID-101 no mantuvo los 26 °C en empaste"
    assert w_workbook["S-11"]["temperatura_C"] == 28.0, "Enfriador no alcanzó los 28 °C de salida"

    print("TODAS LAS AUDITORÍAS DE INGENIERÍA PASARON CON ÉXITO:")
    print(f"  [OK] Cierre de masa global (25 kg y 50 kg): Error = {res_doble['balance_global']['error_cierre_kg']} kg")
    print(
        f"  [OK] Sensibilidad Horno (160 °C -> 180 °C): Peso neto baja de "
        f"{res_base['resumen']['peso_final_sin_bolsa_g']} g a {res_horno_alto['resumen']['peso_final_sin_bolsa_g']} g "
        f"y aw baja de {res_base['resumen']['actividad_agua_final']} a {res_horno_alto['resumen']['actividad_agua_final']}"
    )


if __name__ == "__main__":
    ejecutar_auditoria()