from main import ParametrosSimulacion, ejecutar_simulacion


def imprimir_workbook(resultado: dict, titulo: str):
    print(f"\n=== {titulo} ===")
    for k, v in resultado["resumen"].items():
        print(f"  {k}: {v}")

    print("\n=== AUDITORÍA DE BALANCE DE MATERIA (HYSYS CHECK) ===")
    for k, v in resultado["balance_global"].items():
        print(f"  {k}: {v}")

    print("\n=== INDICADORES DE EFICIENCIA ===")
    for k, v in resultado["eficiencia"].items():
        if k != "cascada_masa":
            print(f"  {k}: {v}")

    print("\n=== WORKBOOK DE CORRIENTES ===")
    print(f"{'TAG':<7} | {'CORRIENTE':<38} | {'T (°C)':>7} | {'MASA (kg)':>10} | {'HUM (%)':>7} | {'Cp':>6} | {'H (kJ)':>11}")
    print("-" * 98)
    for row in resultado["workbook"]:
        print(
            f"{row['tag']:<7} | {row['nombre']:<38} | {row['temperatura_C']:>7.1f} | "
            f"{row['masa_kg']:>10.3f} | {row['humedad_pct']:>7.2f} | {row['cp_kJ_kgC']:>6.3f} | {row['entalpia_total_kJ']:>11.1f}"
        )


if __name__ == "__main__":
    # 1. Caso base (25 kg premezcla, 25 °C ambiente, 80% HR)
    res_base = ejecutar_simulacion(ParametrosSimulacion())
    imprimir_workbook(res_base, "CASO BASE (MÉTODO INDIRECTO - TEGRAL)")

    # 2. Prueba de temperatura ambiente alta (34 °C)
    res_calor = ejecutar_simulacion(ParametrosSimulacion(T_ambiente_C=34.0))
    s11_calor = next(c for c in res_calor["workbook"] if c["tag"] == "S-11")
    assert s11_calor["temperatura_C"] == 34.0
    assert res_calor["eficiencia"]["requiere_tunel_frio"] is True

    # 3. Prueba de sensibilidad de Humedad Relativa (65% vs 80%)
    res_hr_baja = ejecutar_simulacion(ParametrosSimulacion(HR_fermentacion_2_pct=65.0))
    v102_base = next(c["masa_kg"] for c in res_base["workbook"] if c["tag"] == "V-102")
    v102_baja = next(c["masa_kg"] for c in res_hr_baja["workbook"] if c["tag"] == "V-102")
    assert v102_baja > v102_base

    # 4. Prueba de receta personalizada (ingredientes_override)
    res_custom = ejecutar_simulacion(
        ParametrosSimulacion(
            ingredientes_override={
                "parte_1": {"harina_panetonera": 10.0, "levadura_fresca": 0.4, "agua": 6.25},
                "parte_2": {
                    "harina_panetonera": 15.0,
                    "agua": 6.0,
                    "azucar": 6.0,
                    "margarina": 3.25,
                    "manteca": 3.25,
                    "esencias": 0.1,
                    "frutos_secos": 14.5,
                },
            }
        )
    )
    assert res_custom["formulacion_actual"]["modo"] == "personalizado"

    print("\n=== VALIDACIONES V1.1 ===")
    print(f"  [OK] T_amb 34 °C -> S-11 sale a {s11_calor['temperatura_C']} °C (Túnel frío: {res_calor['eficiencia']['requiere_tunel_frio']})")
    print(f"  [OK] HR 65% -> Merma V-102 sube de {v102_base:.3f} kg a {v102_baja:.3f} kg ({res_hr_baja['eficiencia']['alerta_hr_ferm2']})")
    print(f"  [OK] Receta propia -> {res_custom['resumen']['unidades_producidas']} uds | aw final: {res_custom['resumen']['actividad_agua_final']}")
    # 5. Prueba de escalado de formato SKU (500 g) por Número de Fourier y Vida Útil
    res_500g = ejecutar_simulacion(ParametrosSimulacion(peso_pieza_g=500.0))
    print("\n=== REOLOGÍA, ESCALADO FOURIER Y VIDA ÚTIL ===")
    print(f"  [OK] Formato 950 g -> Hidratación: {res_base['calidad_reologia']['hidratacion_panadera_pct']}% | Vida útil: {res_base['calidad_reologia']['vida_util_estimada_dias']} días")
    print(f"  [OK] Formato 500 g -> {res_500g['resumen']['unidades_producidas']} uds | Horno Fourier: {res_500g['calidad_reologia']['tiempo_horno_fourier_min']} min")