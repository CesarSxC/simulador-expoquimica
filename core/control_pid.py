import numpy as np


class ControladorPID:
    def __init__(self, kp: float, ki: float, kd: float, setpoint: float, u_min: float = 0.0, u_max: float = 100.0):
        self.kp = kp
        self.ki = ki
        self.kd = kd
        self.setpoint = setpoint
        self.u_min = u_min
        self.u_max = u_max
        self.integral = 0.0
        self.error_prev = 0.0

    def paso(self, pv: float, dt: float) -> float:
        error = self.setpoint - pv
        self.integral += error * dt
        derivada = (error - self.error_prev) / dt if dt > 0 else 0.0
        u_raw = self.kp * error + self.ki * self.integral + self.kd * derivada
        u = float(np.clip(u_raw, self.u_min, self.u_max))

        # Anti-windup si la válvula satura
        if u != u_raw and self.ki != 0.0:
            self.integral -= error * dt

        self.error_prev = error
        return round(u, 2)


def simular_dinamica_batch(cfg: dict) -> dict:
    """Genera las curvas temporales de control PID y transferencia térmica para las gráficas."""
    op = cfg["operacion"]

    # 1. Dinámica Mezclado II (25 min -> 26 °C con chaqueta PID-101)
    t_m2 = int(op["mezclado_2"]["tiempo_min"])
    sp_m2 = float(op["mezclado_2"]["T_objetivo_masa_C"])
    pid_m2 = ControladorPID(kp=-14.0, ki=-1.8, kd=-0.5, setpoint=sp_m2)
    T_masa = 23.5
    curva_m2 = []
    for t in range(t_m2 + 1):
        valvula = pid_m2.paso(T_masa, dt=1.0)
        # Ganancia térmica por fricción (+0.42 °C/min) - enfriamiento por chaqueta
        dT = 0.42 - 0.0068 * valvula * (T_masa - 6.0) * 0.04
        T_masa += dT
        curva_m2.append({"t_min": t, "T_masa_C": round(T_masa, 2), "setpoint_C": sp_m2, "valvula_pct": valvula})

    # 2. Dinámica Fermentación II (180 min -> 30-32 °C, HR 75-85% con PID-201/202)
    t_f2 = int(op["fermentacion_2"]["tiempo_min"])
    sp_Tf2 = float(op["fermentacion_2"]["T_C"])
    sp_HRf2 = float(op["fermentacion_2"]["HR_pct"])
    pid_Tf2 = ControladorPID(kp=12.0, ki=0.9, kd=0.4, setpoint=sp_Tf2)
    pid_HRf2 = ControladorPID(kp=3.5, ki=0.35, kd=0.1, setpoint=sp_HRf2)
    T_cam, HR_cam = 26.5, 68.0
    curva_f2 = []
    for t in range(0, t_f2 + 1, 5):
        v_calor = pid_Tf2.paso(T_cam, dt=5.0)
        v_vapor = pid_HRf2.paso(HR_cam, dt=5.0)
        T_cam += (0.012 * v_calor - 0.045 * (T_cam - 24.0)) * 1.2
        HR_cam += (0.048 * v_vapor - 0.032 * (HR_cam - 62.0)) * 1.2
        curva_f2.append({
            "t_min": t,
            "T_camara_C": round(T_cam, 2),
            "HR_pct": round(HR_cam, 2),
            "valvula_calor_pct": v_calor,
            "valvula_vapor_pct": v_vapor,
        })

    # 3. Dinámica Horneado (60 min -> Horno 160-180 °C, Miga -> 93 °C con PID-301)
    t_h = int(op["horneado"]["tiempo_min"])
    sp_Th = float(op["horneado"]["T_horno_C"])
    pid_h = ControladorPID(kp=2.4, ki=0.25, kd=0.1, setpoint=sp_Th)
    T_horno, T_miga = 148.0, 31.0
    curva_horno = []
    for t in range(0, t_h + 1, 2):
        quemador = pid_h.paso(T_horno, dt=2.0)
        T_horno += (0.14 * quemador - 0.055 * (T_horno - 25.0)) * 0.8
        # Transferencia de calor al centro térmico frenada por meseta de evaporación a 93 °C
        gradiente = max(0.0, 94.5 - T_miga)
        T_miga += 0.058 * (T_horno / sp_Th) * gradiente * 2.0
        curva_horno.append({
            "t_min": t,
            "T_horno_C": round(T_horno, 1),
            "T_miga_C": round(T_miga, 2),
            "quemador_pct": quemador,
        })

    # 4. Dinámica Enfriado (300 min / 5 h -> 28 °C por Ley de Newton)
    t_enf = int(op["enfriado"]["tiempo_min"])
    T_amb = float(op["T_ambiente_C"])
    T_0 = float(op["horneado"]["T_objetivo_miga_C"])
    # Constante de enfriamiento k ajustada para alcanzar ~28 °C en 300 min
    T_meta_enf = max(28.0, T_amb + 0.5)
    k_newton = -np.log((T_meta_enf - T_amb) / max(T_0 - T_amb, 1.0)) / t_enf
    curva_enf = []
    for t in range(0, t_enf + 1, 10):
        T_pan = T_amb + (T_0 - T_amb) * np.exp(-k_newton * t)
        curva_enf.append({"t_min": t, "t_horas": round(t / 60.0, 2), "T_paneton_C": round(float(T_pan), 2)})

    return {
        "mezclado_2": curva_m2,
        "fermentacion_2": curva_f2,
        "horneado": curva_horno,
        "enfriado": curva_enf,
    }