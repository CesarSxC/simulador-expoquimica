# Simulador Fenomenológico de Producción de Panetón (Backend)

Motor modular secuencial en Python (FastAPI) para el balance de materia, energía, cinética de fermentación y control PID en líneas industriales de panificación.

## Instalación y ejecución
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload
python test_simulacion.py
