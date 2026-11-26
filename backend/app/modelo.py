"""Modelo predictivo de la práctica: carga checkpoints, escalador y contrato de variables.

Las variables se calculan con las MISMAS funciones del entrenamiento (`dlf_comun.py`), así no hay
diferencias entre cómo se entrenó y cómo se usa en vivo.

Archivos esperados en backend/modelos/ (cópialos desde Drive → DL_Finanzas_BTCUSDT/modelos/):
  contrato_variables.json, escalador_final_*.joblib y los checkpoints *.keras que lista el contrato.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from .errores import ErrorModelo

RAIZ_BACKEND = Path(__file__).resolve().parents[1]
if str(RAIZ_BACKEND) not in sys.path:
    sys.path.insert(0, str(RAIZ_BACKEND))       # el escalador se guardó como dlf_comun.EscaladorXY
import dlf_comun as dlf  # noqa: E402


def velas_a_precios(velas: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(velas)
    df["fecha"] = pd.to_datetime(df["open_time"], unit="ms", utc=True).dt.tz_localize(None).dt.normalize()
    return df[["fecha", "open", "high", "low", "close", "volume"]].reset_index(drop=True)


def resumen_indicadores(precios: pd.DataFrame) -> dict:
    ind = dlf.indicadores(precios).iloc[-1]
    salida = {}
    for k in ["sma20", "dist_sma20", "vol20", "rsi14", "macd_rel", "bollinger_pctb", "atr14_rel"]:
        v = float(ind.get(k, float("nan")))
        salida[k] = v if math.isfinite(v) else None
    return salida


def _inferir(red, Z: np.ndarray) -> np.ndarray:
    """Inferencia directa (red(Z)): mismo resultado que predict() pero sin su sobrecarga (~50 ms por llamada en CPU),
    lo que hace viable el replay rápido de cientos de días. Los dobles de prueba sin layers usan predict()."""
    if hasattr(red, "layers") and callable(red):
        return np.asarray(red(np.asarray(Z, dtype=np.float32), training=False)).reshape(-1)
    return np.asarray(red.predict(Z, verbose=0)).reshape(-1)


class ModeloPredictivo:
    def __init__(self, ruta_modelos: Path, cargar_red=None):
        ruta_modelos = Path(ruta_modelos)
        ruta_contrato = ruta_modelos / "contrato_variables.json"
        if not ruta_contrato.exists():
            raise ErrorModelo(f"No existe {ruta_contrato}. Copia la carpeta 'modelos' de Drive "
                              "(generada por el capítulo 11) a backend/modelos/.")
        self.contrato = json.loads(ruta_contrato.read_text(encoding="utf-8"))
        self.version = self.contrato["version_modelo"]
        self.tipo = self.contrato["entrada"]["tipo"]
        columnas = self.contrato["entrada"]["orden_columnas"]
        self.pasos = 20
        self.grupos = [columnas[i:i + self.pasos] for i in range(0, len(columnas), self.pasos)]
        self.indicadores_entrada = [g[0].rsplit("_t", 1)[0] for g in self.grupos[1:]]
        self.regla = self.contrato["regla"]
        import joblib
        try:
            self.escalador = joblib.load(ruta_modelos / Path(self.contrato["escalador"]).name)
        except (FileNotFoundError, ModuleNotFoundError, EOFError) as exc:
            raise ErrorModelo(f"No se pudo cargar el escalador: {exc}") from exc
        if cargar_red is None:
            import keras
            cargar_red = keras.models.load_model
        self.redes = []
        for ruta in self.contrato["checkpoints"]:
            archivo = ruta_modelos / Path(ruta).name
            if not archivo.exists():
                raise ErrorModelo(f"Falta el checkpoint {archivo.name} en backend/modelos/.")
            self.redes.append(cargar_red(str(archivo)))

    def predecir(self, velas: list[dict]) -> dict:
        precios = velas_a_precios(velas)
        try:
            _, fila = dlf.construir_dataset(precios, self.pasos)
            if self.indicadores_entrada:
                fila = fila.join(dlf.secuencias(dlf.indicadores(precios), self.indicadores_entrada, self.pasos))
            if len(fila) != 1:
                raise ErrorModelo("No hay una fila completa para pronosticar (faltan velas).")
            X3 = dlf.armar_X3(fila, self.grupos)
            Z = self.escalador.tx(X3, self.tipo)
            preds = [self.escalador.inv_y(_inferir(r, Z))[0] for r in self.redes]
        except dlf.ErrorProyecto as exc:
            raise ErrorModelo(f"Entrada inválida para el modelo: {exc}") from exc
        pron = float(np.mean(preds))
        if not math.isfinite(pron):
            raise ErrorModelo("El modelo devolvió una predicción no finita.")
        ind = resumen_indicadores(precios)
        cierre = float(precios["close"].iloc[-1])
        filtro_ok = (not self.regla.get("filtro_sma20")) or (ind["sma20"] is not None and cierre > ind["sma20"])
        senal = "COMPRAR" if pron > self.regla["delta"] and filtro_ok else "EFECTIVO"
        return {"pronostico": pron, "senal_modelo": senal, "indicadores": ind, "cierre": cierre,
                "fecha_vela": str(precios["fecha"].iloc[-1])[:10], "version_modelo": self.version,
                "delta": self.regla["delta"], "filtro_sma20": bool(self.regla.get("filtro_sma20"))}


def predecir_lote(modelo: "ModeloPredictivo", velas: list[dict]) -> dict[str, dict]:
    """Pronóstico de TODAS las velas en un solo lote (para la prueba histórica sin LLM).

    Equivale a llamar predecir(velas[:i+1]) para cada i: cada fila solo usa rendimientos e indicadores calculados con
    datos hasta su fecha, así que no hay información futura; solo se evita recalcular el dataset día por día.
    """
    if modelo.indicadores_entrada:
        raise ErrorModelo("El lote solo aplica a modelos de rezagos (versión A).")
    precios = velas_a_precios(velas)
    ds, futura = dlf.construir_dataset(precios, modelo.pasos)
    filas = pd.concat([ds, futura]) if len(futura) else ds
    if not len(filas):
        return {}
    Z = modelo.escalador.tx(dlf.armar_X3(filas, modelo.grupos), modelo.tipo)
    pron = np.mean([modelo.escalador.inv_y(_inferir(r, Z)) for r in modelo.redes], axis=0)
    ind = dlf.indicadores(precios).set_index(precios["fecha"])
    delta = modelo.regla["delta"]
    salida = {}
    for fecha, p, cierre in zip(filas.index, pron, filas["cierre_t"]):
        clave = str(fecha)[:10]
        fila_ind = ind.loc[fecha] if fecha in ind.index else None
        indic = {}
        for k in ["sma20", "dist_sma20", "vol20", "rsi14", "macd_rel", "bollinger_pctb", "atr14_rel"]:
            v = float(fila_ind.get(k, float("nan"))) if fila_ind is not None else float("nan")
            indic[k] = v if math.isfinite(v) else None
        salida[clave] = {"pronostico": float(p), "senal_modelo": "COMPRAR" if p > delta else "EFECTIVO", "indicadores": indic,
                         "cierre": float(cierre), "fecha_vela": clave, "version_modelo": modelo.version, "delta": delta,
                         "filtro_sma20": False}
    return salida


def _sigmoide(x):
    return 1.0 / (1.0 + np.exp(-x))


def recorrer_red(red, Z: np.ndarray) -> dict:
    """Activaciones reales capa por capa de una red LSTM → Dense → Dense para UN ejemplo (Z: 1 × pasos × variables).

    La LSTM se recorre paso a paso con sus propios pesos (puertas i, f, c, o en el orden de Keras) para mostrar cómo
    evoluciona su memoria h_t a lo largo de los 20 días; se comprueba que el último h_t coincide con la salida de Keras.
    """
    capas = list(red.layers)
    lstm = next(c for c in capas if type(c).__name__ == "LSTM")
    W, U, b = (np.asarray(w, dtype=np.float64) for w in lstm.get_weights())
    u = U.shape[0]
    h, c = np.zeros(u), np.zeros(u)
    secuencia = []
    for x_t in np.asarray(Z, dtype=np.float64)[0]:
        z = x_t @ W + h @ U + b
        i, f, g, o = _sigmoide(z[:u]), _sigmoide(z[u:2 * u]), np.tanh(z[2 * u:3 * u]), _sigmoide(z[3 * u:])
        c = f * c + i * g
        h = o * np.tanh(c)
        secuencia.append(h.copy())
    h_keras = np.asarray(lstm(np.asarray(Z, dtype=np.float32))).reshape(-1)
    densas, x = [], h_keras.reshape(1, -1)
    for capa in capas[capas.index(lstm) + 1:]:
        x = np.asarray(capa(x.astype(np.float32)))
        densas.append({"capa": type(capa).__name__, "unidades": int(x.shape[-1]), "valores": x.reshape(-1).round(5).tolist(),
                       "parametros": int(capa.count_params())})
    return {"lstm": {"unidades": u, "parametros": int(lstm.count_params()),
                     "memoria": np.round(np.array(secuencia), 5).tolist(), "salida": h_keras.round(5).tolist(),
                     "coincide_con_keras": bool(np.allclose(secuencia[-1], h_keras, atol=1e-4))},
            "densas": densas, "salida_escalada": float(x.reshape(-1)[0])}


def explicar(modelo: "ModeloPredictivo", velas: list[dict]) -> dict:
    """Todo lo que la red «ve» y calcula con la última vela cerrada, para dibujarla en el panel."""
    precios = velas_a_precios(velas)
    _, fila = dlf.construir_dataset(precios, modelo.pasos)
    if len(fila) != 1:
        raise ErrorModelo("No hay una fila completa para explicar (faltan velas).")
    X3 = dlf.armar_X3(fila, modelo.grupos)
    Z = modelo.escalador.tx(X3, modelo.tipo)
    semillas = []
    for k, red in enumerate(modelo.redes, start=1):
        r = recorrer_red(red, Z)
        r["semilla"] = k
        r["pronostico"] = float(modelo.escalador.inv_y([r["salida_escalada"]])[0])
        semillas.append(r)
    pron = float(np.mean([s["pronostico"] for s in semillas]))
    return {"version_modelo": modelo.version, "fecha_vela": str(precios["fecha"].iloc[-1])[:10],
            "entradas": {"columnas": modelo.grupos[0], "rendimientos": np.asarray(X3[0, :, 0], dtype=float).round(6).tolist(),
                         "escaladas": np.asarray(Z[0, :, 0], dtype=float).round(4).tolist()},
            "semillas": semillas, "pronostico": pron, "delta": modelo.regla["delta"],
            "senal_modelo": "COMPRAR" if pron > modelo.regla["delta"] else "EFECTIVO",
            "parametros_totales": int(modelo.redes[0].count_params()) if modelo.redes else None}
