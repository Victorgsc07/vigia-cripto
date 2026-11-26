"""Entrena el modelo del laboratorio para cada activo de activos.txt con el MISMO protocolo de la práctica.

Por activo:
  1. Descarga velas diarias de MEXC paginando (dlf_comun.descargar_mexc) y conserva solo velas que abren a 00:00 UTC.
  2. Dataset de 20 rezagos de rendimiento (versión A), y = rendimiento de t+1; TR/VA/TE 70/15/15 por fecha objetivo.
  3. Escalador ajustado SOLO con TR. Compara en VA: pronóstico cero, regresión lineal y LSTM(16) × 3 semillas.
  4. TE se evalúa UNA vez con los modelos ya fijados: RMSE y regla C (comprar si pronóstico > δ = 0.10 %) contra
     comprar y mantener, con costo de 0.10 % por lado (supuesto académico de la práctica).
  5. Guarda en backend/modelos/<ACTIVO>/ los 3 checkpoints, el escalador, contrato_variables.json y metricas.json.
Etiqueta «con ventaja» solo si en TE la LSTM tiene menor RMSE que el pronóstico cero Y la regla supera a comprar y mantener.

Uso:  python entrenar_activos.py            (todos los de activos.txt que aún no tengan modelo)
      python entrenar_activos.py --forzar   (reentrena todos)       python entrenar_activos.py ETHUSDT SOLUSDT
Entrenamiento en CPU: es evidencia de laboratorio; el modelo oficial con evidencia de T4 sigue siendo BTCUSDT.
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
for f in (sys.stdout, sys.stderr):
    try:
        f.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

import joblib  # noqa: E402
import numpy as np  # noqa: E402
from sklearn.linear_model import LinearRegression  # noqa: E402

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))
import dlf_comun as dlf  # noqa: E402

MODELOS = RAIZ / "modelos"
LISTA = RAIZ.parent / "activos.txt"
REZAGOS, SEMILLAS, NEURONAS, DELTA, COSTO = 20, (1, 2, 3), 16, 0.001, 0.001
MIN_EJEMPLOS = 700
MS_DIA = 86_400_000


def leer_lista() -> list[str]:
    return [l.strip().upper() for l in LISTA.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.strip().startswith("#")]


def simular_regla(y: np.ndarray, pred: np.ndarray) -> dict:
    """Regla C sobre TE: posición en t+1 si pron > δ; cobra COSTO solo al cambiar de posición; liquida al final."""
    pos_ant, valor, ops, entrada, ganadas = 0, 1.0, 0, None, 0
    for r, p in zip(y, pred):
        pos = 1 if p > DELTA else 0
        if pos != pos_ant:
            valor *= (1 - COSTO)
            if pos == 1:
                entrada = valor
            else:
                ops += 1
                ganadas += valor > entrada
        valor *= (1 + r) if pos else 1.0
        pos_ant = pos
    if pos_ant == 1:
        valor *= (1 - COSTO)
        ops += 1
        ganadas += valor > entrada
    byh = float(np.prod(1 + y)) * (1 - COSTO) ** 2
    return {"rendimiento_regla_%": round(100 * (valor - 1), 2), "rendimiento_byh_%": round(100 * (byh - 1), 2),
            "operaciones": ops, "win_rate_%": round(100 * ganadas / ops, 1) if ops else None,
            "dias_en_posicion_%": round(100 * float(np.mean(pred > DELTA)), 1)}


def entrenar(simbolo: str) -> dict:
    t0 = time.time()
    print(f"\n=== {simbolo} ===", flush=True)
    crudo = dlf.descargar_mexc(simbolo, "1d", "2018-01-01")
    crudo = crudo[crudo["open_time"] % MS_DIA == 0]            # incidente de 2018: solo velas que abren a 00:00 UTC
    precios = crudo[["fecha", "open", "high", "low", "close", "volume"]].drop_duplicates("fecha").sort_values("fecha")
    precios = precios.reset_index(drop=True)
    ds, futura = dlf.construir_dataset(precios, REZAGOS)
    if len(ds) < MIN_EJEMPLOS:
        raise dlf.DatosInvalidosError(f"Solo {len(ds)} ejemplos (< {MIN_EJEMPLOS}): historia insuficiente en MEXC.")
    partes, _, limites = dlf.particionar(ds)
    cols = [dlf.nombres_rezagos("r", REZAGOS)]
    X = {k: dlf.armar_X3(v, cols) for k, v in partes.items()}
    y = {k: v["y"].to_numpy() for k, v in partes.items()}
    esc = dlf.EscaladorXY().ajustar(X["TR"], y["TR"], "TR")
    Z = {k: esc.tx(v, "LSTM") for k, v in X.items()}
    m = lambda yr, ye: {k: (round(v, 6) if isinstance(v, float) else v) for k, v in dlf.metricas(yr, ye).items()}  # noqa: E731
    va = {"cero": m(y["VA"], np.zeros_like(y["VA"]))}
    lin = LinearRegression().fit(esc.tx(X["TR"], "MLP"), esc.ty(y["TR"]))
    pred_lin = {k: esc.inv_y(lin.predict(esc.tx(X[k], "MLP"))) for k in ("VA", "TE")}
    va["lineal"] = m(y["VA"], pred_lin["VA"])
    destino = MODELOS / simbolo
    destino.mkdir(parents=True, exist_ok=True)
    redes, pred_va, pred_te, info = [], [], [], []
    for s in SEMILLAS:
        res = dlf.entrenar_red("LSTM", NEURONAS, Z["TR"], esc.ty(y["TR"]), Z["VA"], esc.ty(y["VA"]), semilla=s,
                               dispositivo="/CPU:0")
        ruta = destino / f"cap11_A_LSTM_{NEURONAS}_s{s}.keras"
        res["modelo"].save(str(ruta))
        pred_va.append(esc.inv_y(res["modelo"].predict(Z["VA"], verbose=0)))
        pred_te.append(esc.inv_y(res["modelo"].predict(Z["TE"], verbose=0)))
        info.append({"semilla": s, "epocas": res["epocas"], "mejor_epoca": res["mejor_epoca"], "tiempo_s": res["tiempo_s"]})
        print(f"   LSTM semilla {s}: {res['epocas']} épocas en {res['tiempo_s']} s", flush=True)
    p_va, p_te = np.mean(pred_va, axis=0), np.mean(pred_te, axis=0)
    va["lstm"] = m(y["VA"], p_va)
    te = {"cero": m(y["TE"], np.zeros_like(y["TE"])), "lineal": m(y["TE"], pred_lin["TE"]), "lstm": m(y["TE"], p_te)}
    sim = simular_regla(y["TE"], p_te)
    ventaja = te["lstm"]["RMSE"] < te["cero"]["RMSE"] and sim["rendimiento_regla_%"] > sim["rendimiento_byh_%"]
    joblib.dump(esc, destino / "escalador_final_A.joblib")
    version = f"{simbolo}-LSTM16-A-{datetime.now(timezone.utc).strftime('%Y%m%d')}"
    contrato = {
        "version_modelo": version,
        "entrada": {"tipo": "LSTM", "forma": [None, REZAGOS, 1], "orden_columnas": cols[0],
                    "secuencia": "de la más antigua (t-19) a la más reciente (t)"},
        "definiciones": {"r_t": "cierre_t / cierre_(t-1) − 1"},
        "salida": "rendimiento estimado de t+1 (proporción); promedio de los checkpoints",
        "checkpoints": [f"cap11_A_LSTM_{NEURONAS}_s{s}.keras" for s in SEMILLAS],
        "escalador": "escalador_final_A.joblib",
        "regla": {"estrategia": "C: solo pronóstico", "delta": DELTA, "filtro_sma20": False},
        "velas": "diarias cerradas de MEXC (UTC); no usar la vela abierta",
        "entrenamiento": "laboratorio en CPU con el protocolo de la práctica",
    }
    (destino / "contrato_variables.json").write_text(json.dumps(contrato, indent=2, ensure_ascii=False), encoding="utf-8")
    met = {"simbolo": simbolo, "version_modelo": version, "entrenado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "dispositivo": "CPU", "velas": int(len(precios)), "desde": str(precios["fecha"].iloc[0])[:10],
           "hasta": str(precios["fecha"].iloc[-1])[:10], "particiones": {k: int(len(v)) for k, v in partes.items()},
           "limites": limites, "VA": va, "TE": te, "simulacion_TE": sim, "con_ventaja": bool(ventaja),
           "lstm_supera_lineal_en_VA": va["lstm"]["RMSE"] < va["lineal"]["RMSE"],
           "desviacion_pred_vs_y_TE": round(float(np.std(p_te) / np.std(y["TE"])), 4),
           "semillas": info, "tiempo_total_s": round(time.time() - t0, 1)}
    (destino / "metricas.json").write_text(json.dumps(met, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"   VA RMSE  cero {va['cero']['RMSE']:.5f} · lineal {va['lineal']['RMSE']:.5f} · LSTM {va['lstm']['RMSE']:.5f}")
    print(f"   TE RMSE  cero {te['cero']['RMSE']:.5f} · LSTM {te['lstm']['RMSE']:.5f} · regla {sim['rendimiento_regla_%']} % "
          f"vs comprar y mantener {sim['rendimiento_byh_%']} % → {'CON VENTAJA' if ventaja else 'sin ventaja'}", flush=True)
    return met


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    forzar = "--forzar" in sys.argv
    lista = [a.upper() for a in args] or leer_lista()
    resumen = []
    for s in lista:
        if s == "BTCUSDT":
            print("\n=== BTCUSDT === modelo oficial de la práctica (T4); no se reentrena.")
            continue
        if (MODELOS / s / "metricas.json").exists() and not forzar:
            print(f"\n=== {s} === ya tiene modelo (usa --forzar para reentrenar).")
            continue
        try:
            met = entrenar(s)
            resumen.append((s, "OK", met["con_ventaja"], met["simulacion_TE"]["rendimiento_regla_%"],
                            met["simulacion_TE"]["rendimiento_byh_%"]))
        except Exception as exc:  # noqa: BLE001 — un activo que falla no detiene a los demás
            print(f"   ERROR en {s}: {type(exc).__name__}: {exc}", flush=True)
            resumen.append((s, f"ERROR: {exc}"[:120], None, None, None))
    print("\n================ RESUMEN ================")
    for fila in resumen:
        print(" · ".join("—" if v is None else str(v) for v in fila))
    (RAIZ.parent / "evidencia" / "entrenamiento_activos.json").write_text(
        json.dumps(resumen, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
