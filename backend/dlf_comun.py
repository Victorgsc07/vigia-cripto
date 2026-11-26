"""
dlf_comun.py — Utilidades compartidas de la práctica "Deep Learning para Finanzas".

Lo usan los notebooks de los capítulos 7 a 11, así todos los avances comparten
exactamente el mismo activo, los mismos datos, el mismo objetivo, las mismas
particiones, las mismas métricas y el mismo simulador.

Activo: BTCUSDT (Bitcoin cotizado en USDT) en MEXC, velas diarias.
Objetivo: y_t = P_{t+1} / P_t - 1   (rendimiento del siguiente periodo, emitido al cierre de t)

Reglas de diseño:
  * Nada se rellena hacia atrás ni se imputa con información futura.
  * Escaladores y modelos se ajustan solo con TR (o con el entrenamiento de cada ventana).
  * Los errores se señalan con excepciones específicas y mensajes que explican cómo resolverlos.
    No se usa `except: pass`.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import platform
import random
import subprocess
import time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

# ----------------------------------------------------------------------------
# Configuración general (se puede cambiar SIMBOLO para extender a otros activos)
# ----------------------------------------------------------------------------
CONFIG = {
    "SIMBOLO": "BTCUSDT",
    "MONEDA_BASE": "BTC",
    "MONEDA_COTIZADA": "USDT",
    "PLATAFORMA": "MEXC (API pública spot v3)",
    "URL_KLINES": "https://api.mexc.com/api/v3/klines",
    "INTERVALO": "1d",
    "INICIO": "2018-01-01",
    "REZAGOS": 20,
    "P_TR": 0.70,
    "P_VA": 0.15,
    "COSTO_POR_LADO": 0.0010,   # 0.10 % académico por compra y por venta (sección 9)
    "CAPITAL_INICIAL": 100_000.0,
    "SEMILLA": 42,
    "MIN_OBSERVACIONES": 1500,
}

COLS_REZAGOS: list[str] = []  # se llena en construir_dataset


def nombres_rezagos(nombre: str, pasos: int) -> list[str]:
    """Columnas de una secuencia ordenadas de la más antigua a la más reciente."""
    return [f"{nombre}_t-{k}" if k else f"{nombre}_t" for k in range(pasos - 1, -1, -1)]


# ----------------------------------------------------------------------------
# Excepciones específicas
# ----------------------------------------------------------------------------
class ErrorProyecto(Exception):
    """Base de los errores controlados del proyecto."""


class DescargaError(ErrorProyecto):
    """La fuente no respondió o devolvió datos vacíos."""


class DatosInvalidosError(ErrorProyecto):
    """Faltantes, infinitos, precios no positivos, fechas duplicadas o desordenadas."""


class FormaIncorrectaError(ErrorProyecto):
    """Dimensiones de las matrices distintas de las esperadas."""


class GPUError(ErrorProyecto):
    """No hay T4 o el framework no la utiliza."""


class FugaInformacionError(ErrorProyecto):
    """Se detectó uso de información no disponible al decidir."""


class EntrenamientoError(ErrorProyecto):
    """Pérdida o predicción no finita durante el entrenamiento."""


# ----------------------------------------------------------------------------
# Carpetas, bitácora y registro de experimentos
# ----------------------------------------------------------------------------
RUTAS: dict[str, str] = {}


def iniciar(base: str) -> dict:
    """Crea la estructura de carpetas del proyecto en `base` (p. ej. Google Drive)."""
    sub = {
        "base": "",
        "originales": "datos/originales",
        "procesados": "datos/procesados",
        "modelos": "modelos",
        "resultados": "resultados",
        "evidencia": "evidencia_T4",
        "figuras": "figuras",
    }
    RUTAS.clear()
    for k, v in sub.items():
        ruta = os.path.join(base, v)
        os.makedirs(ruta, exist_ok=True)
        RUTAS[k] = ruta
    RUTAS["bitacora"] = os.path.join(base, "bitacora_errores.csv")
    RUTAS["experimentos"] = os.path.join(RUTAS["resultados"], "experimentos.csv")
    return dict(RUTAS)


def _ruta(clave: str) -> str:
    if not RUTAS:
        raise RuntimeError("Primero ejecuta dlf.iniciar(BASE) para definir las carpetas del proyecto.")
    return RUTAS[clave]


def ahora_utc() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


COLUMNAS_BITACORA = ["fecha", "etapa", "error", "causa", "accion_correctiva", "verificacion"]


def registrar_bitacora(etapa: str, error: str, causa: str, accion: str, verificacion: str) -> pd.DataFrame:
    """Agrega una fila a bitacora_errores.csv: fecha | etapa | error | causa | acción | verificación."""
    fila = pd.DataFrame([[ahora_utc(), etapa, error, causa, accion, verificacion]], columns=COLUMNAS_BITACORA)
    ruta = _ruta("bitacora")
    fila.to_csv(ruta, mode="a", header=not os.path.exists(ruta), index=False, encoding="utf-8")
    return fila


COLUMNAS_EXPERIMENTOS = [
    "id", "fecha_registro", "capitulo", "modelo", "variables", "configuracion", "semilla",
    "conjunto", "dispositivo", "tiempo_s", "MAE", "RMSE", "precision_direccional", "n", "nota",
]


def registrar_experimento(**campos) -> None:
    """Agrega una fila a experimentos.csv con resultados reales de una ejecución."""
    fila = {c: campos.get(c, "") for c in COLUMNAS_EXPERIMENTOS}
    fila["fecha_registro"] = ahora_utc()
    if not fila["id"]:
        base = f"{fila['capitulo']}|{fila['modelo']}|{fila['configuracion']}|{fila['semilla']}|{fila['conjunto']}|{time.time()}"
        fila["id"] = hashlib.sha1(base.encode()).hexdigest()[:10]
    ruta = _ruta("experimentos")
    pd.DataFrame([fila]).to_csv(ruta, mode="a", header=not os.path.exists(ruta), index=False, encoding="utf-8")


def guardar_json(obj, ruta: str) -> str:
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, default=str)
    return ruta


def cargar_json(ruta: str):
    if not os.path.exists(ruta):
        raise FileNotFoundError(
            f"No existe {ruta}. Ejecuta primero el notebook del capítulo anterior, que genera este archivo."
        )
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def huella(obj) -> str:
    """SHA-256 de un diccionario: sirve para demostrar que la configuración no cambió."""
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def fijar_semillas(semilla: int) -> None:
    os.environ["PYTHONHASHSEED"] = str(semilla)
    random.seed(semilla)
    np.random.seed(semilla)
    try:
        import keras
        keras.utils.set_random_seed(int(semilla))
    except ImportError:
        pass


# ----------------------------------------------------------------------------
# Descarga desde MEXC
# ----------------------------------------------------------------------------
COLUMNAS_MEXC = ["open_time", "open", "high", "low", "close", "volume", "close_time", "quote_volume"]
MS_DIA = 86_400_000


def _get_con_reintentos(url: str, params: dict, reintentos: int = 4, espera: float = 1.0, timeout: int = 20):
    """GET con reintentos limitados y espera creciente (1, 2, 4, 8 s)."""
    import requests

    ultimo = None
    for intento in range(1, reintentos + 1):
        try:
            r = requests.get(url, params=params, timeout=timeout)
            if r.status_code == 429:
                pausa = float(r.headers.get("Retry-After", espera * 2 ** (intento - 1)))
                ultimo = f"HTTP 429 (límite de solicitudes); espera {pausa:.0f} s"
                time.sleep(pausa)
                continue
            if r.status_code >= 500:
                ultimo = f"HTTP {r.status_code} del servidor"
                time.sleep(espera * 2 ** (intento - 1))
                continue
            if r.status_code != 200:
                raise DescargaError(
                    f"MEXC respondió HTTP {r.status_code} para {params.get('symbol')}: {r.text[:200]}. "
                    "Revisa el símbolo y el intervalo."
                )
            datos = r.json()
            if isinstance(datos, dict):  # MEXC devuelve {'code':..,'msg':..} cuando hay error
                raise DescargaError(f"MEXC devolvió un error para {params.get('symbol')}: {datos}")
            return datos
        except (requests.Timeout, requests.ConnectionError) as exc:
            ultimo = f"{type(exc).__name__}: {exc}"
            time.sleep(espera * 2 ** (intento - 1))
    raise DescargaError(
        f"Descarga fallida desde MEXC tras {reintentos} intentos (activo {params.get('symbol')}). "
        f"Última causa: {ultimo}. Verifica la conexión de Colab y vuelve a ejecutar."
    )


LIMITE_VELAS_MEXC = 500   # MEXC devuelve como máximo 500 velas por solicitud, aunque se pida más


def descargar_mexc(simbolo: str = CONFIG["SIMBOLO"], intervalo: str = CONFIG["INTERVALO"],
                   inicio: str = CONFIG["INICIO"], fin: str | None = None) -> pd.DataFrame:
    """Descarga velas diarias de MEXC paginando por la última vela recibida.

    Cada solicitud pide un bloque de 500 días; la siguiente empieza el día posterior a la ÚLTIMA vela
    realmente recibida (no al final del bloque pedido). Así no se pierden días si la API recorta la
    respuesta. Elimina la vela que aún no ha cerrado para no usarla como definitiva.
    """
    t0 = int(pd.Timestamp(inicio, tz="UTC").timestamp() * 1000)
    ahora = int(time.time() * 1000)
    t_fin = ahora if fin is None else int(pd.Timestamp(fin, tz="UTC").timestamp() * 1000)
    filas = []
    inicio_bloque = t0
    while inicio_bloque < t_fin:
        fin_bloque = min(inicio_bloque + LIMITE_VELAS_MEXC * MS_DIA - 1, t_fin)
        datos = _get_con_reintentos(
            CONFIG["URL_KLINES"],
            {"symbol": simbolo, "interval": intervalo, "startTime": inicio_bloque, "endTime": fin_bloque,
             "limit": LIMITE_VELAS_MEXC},
        )
        if datos:
            filas.extend(datos)
            ultima = int(datos[-1][0])
            inicio_bloque = max(ultima + MS_DIA, inicio_bloque + MS_DIA)
        else:
            inicio_bloque = fin_bloque + 1          # bloque sin velas (p. ej. antes del listado)
        time.sleep(0.25)
    if not filas:
        raise DescargaError(
            f"MEXC no devolvió velas para {simbolo} ({intervalo}) desde {inicio}. "
            "Comprueba el símbolo (sin '/', p. ej. BTCUSDT) y que el par exista en MEXC."
        )
    crudo = pd.DataFrame([f[:8] for f in filas], columns=COLUMNAS_MEXC)
    for c in ["open", "high", "low", "close", "volume", "quote_volume"]:
        crudo[c] = pd.to_numeric(crudo[c], errors="coerce")
    crudo["open_time"] = crudo["open_time"].astype("int64")
    crudo["close_time"] = pd.to_numeric(crudo["close_time"], errors="coerce")
    crudo["fecha"] = pd.to_datetime(crudo["open_time"], unit="ms", utc=True).dt.tz_localize(None).dt.normalize()
    abiertas = crudo["close_time"].fillna(np.inf) > ahora
    crudo.attrs["velas_abiertas_eliminadas"] = int(abiertas.sum())
    crudo = crudo.loc[~abiertas].reset_index(drop=True)
    return crudo


# ----------------------------------------------------------------------------
# Validación y auditoría
# ----------------------------------------------------------------------------
COLS_PRECIO = ["open", "high", "low", "close"]


def validar_precios(df: pd.DataFrame, minimo: int = 1) -> None:
    """Validación estricta: lanza un error específico ante el primer problema encontrado."""
    if df is None or len(df) == 0:
        raise DatosInvalidosError("Conjunto vacío: no hay filas de precios. Revisa la descarga o el filtro de fechas.")
    if "fecha" not in df.columns or "close" not in df.columns:
        raise DatosInvalidosError(f"Faltan columnas obligatorias 'fecha' y 'close'. Recibidas: {list(df.columns)}")
    dup = df["fecha"].duplicated(keep=False)
    if dup.any():
        fechas = sorted(df.loc[dup, "fecha"].astype(str).unique())[:5]
        raise DatosInvalidosError(
            f"Fechas duplicadas ({int(df['fecha'].duplicated().sum())} filas sobrantes), p. ej. {fechas}. "
            "Aplica la regla de auditoría (conservar la última vela publicada de cada fecha)."
        )
    if not df["fecha"].is_monotonic_increasing:
        raise DatosInvalidosError("Fechas desordenadas. Ordena cronológicamente antes de construir rendimientos.")
    cols = [c for c in COLS_PRECIO if c in df.columns]
    valores = df[cols].apply(pd.to_numeric, errors="coerce")
    malos = ~np.isfinite(valores.to_numpy(dtype=float)) | (valores.to_numpy(dtype=float) <= 0)
    if malos.any():
        filas, columnas = np.where(malos)
        ejemplo = [(str(df["fecha"].iloc[i])[:10], cols[j], df[cols[j]].iloc[i]) for i, j in zip(filas[:5], columnas[:5])]
        raise DatosInvalidosError(
            f"{int(malos.sum())} valores no válidos (faltantes, infinitos o no positivos), p. ej. {ejemplo}. "
            "Identifica la fecha y decide (sin usar información futura) si la fila se descarta."
        )
    if len(df) < minimo:
        raise DatosInvalidosError(f"Solo hay {len(df)} observaciones válidas; se requieren al menos {minimo}.")


def validar_forma(X, esperada: tuple, nombre: str = "X") -> None:
    """Comprueba dimensiones. `None` en `esperada` acepta cualquier tamaño en ese eje."""
    forma = tuple(np.shape(X))
    ok = len(forma) == len(esperada) and all(e is None or e == f for e, f in zip(esperada, forma))
    if not ok:
        raise FormaIncorrectaError(
            f"{nombre}: forma esperada {esperada} (ejemplos × pasos × variables para LSTM), recibida {forma}. "
            "Revisa la construcción de ventanas antes de entrenar."
        )
    if len(forma) and forma[0] == 0:
        raise FormaIncorrectaError(f"{nombre} no tiene ejemplos (forma {forma}). Ventanas insuficientes.")


def auditar_precios(crudo: pd.DataFrame, minimo: int = CONFIG["MIN_OBSERVACIONES"], max_hueco_dias: int = 5):
    """Ordena, elimina duplicados y filas inválidas con reglas explícitas y reporta todo.

    Reglas:
      1. Orden cronológico por fecha.
      2. Fechas duplicadas: se conserva la última vela publicada.
      3. Filas con OHLC faltante, infinito o no positivo: se descartan (no se imputan).
      4. Días faltantes del calendario continuo: se reportan y NO se rellenan. Si algún hueco supera
         `max_hueco_dias` consecutivos, se DETIENE el flujo: un rendimiento que cruza semanas o meses
         no es un rendimiento diario (señal de descarga incompleta).
      5. Valores extremos e inconsistencias OHLC: se reportan, no se modifican.
      6. Horario de las velas: si la fuente cambió la hora de apertura de la vela diaria (p. ej. de
         16:00 a 00:00 UTC), se conserva solo el tramo final con un horario único, para no mezclar
         días de distinta definición ni medir rendimientos traslapados.
    """
    if crudo is None or len(crudo) == 0:
        raise DatosInvalidosError("Auditoría: el conjunto descargado está vacío.")
    df = crudo.copy()
    reporte = {"filas_originales": int(len(df)),
               "velas_abiertas_eliminadas": int(crudo.attrs.get("velas_abiertas_eliminadas", 0))}

    desorden = int((df["fecha"].diff().dt.total_seconds() < 0).sum())
    df = df.sort_values("fecha", kind="stable")
    reporte["filas_desordenadas"] = desorden

    n_dup = int(df["fecha"].duplicated(keep="last").sum())
    df = df.drop_duplicates("fecha", keep="last")
    reporte["duplicados_eliminados"] = n_dup

    if "open_time" in df.columns:
        hora = pd.to_datetime(df["open_time"], unit="ms", utc=True).dt.strftime("%H:%M")
        reporte["horarios_apertura_utc"] = hora.value_counts().to_dict()
        cambio = hora.ne(hora.shift()).cumsum()
        ultimo_tramo = cambio == cambio.iloc[-1]
        reporte["velas_otro_horario_eliminadas"] = int((~ultimo_tramo).sum())
        if (~ultimo_tramo).any():
            reporte["horario_conservado"] = f"{hora.iloc[-1]} UTC desde {str(df.loc[ultimo_tramo, 'fecha'].iloc[0])[:10]}"
        df = df.loc[ultimo_tramo]

    valores = df[COLS_PRECIO].apply(pd.to_numeric, errors="coerce")
    invalidas = (~np.isfinite(valores)).any(axis=1) | (valores <= 0).any(axis=1)
    reporte["filas_invalidas_eliminadas"] = int(invalidas.sum())
    reporte["fechas_invalidas"] = df.loc[invalidas, "fecha"].astype(str).str[:10].tolist()
    df = df.loc[~invalidas].reset_index(drop=True)

    vol = pd.to_numeric(df.get("volume"), errors="coerce") if "volume" in df else None
    reporte["volumen_cero"] = int((vol == 0).sum()) if vol is not None else None

    calendario = pd.date_range(df["fecha"].min(), df["fecha"].max(), freq="D")
    faltan = calendario.difference(pd.DatetimeIndex(df["fecha"]))
    reporte["dias_faltantes"] = int(len(faltan))
    reporte["lista_dias_faltantes"] = [str(d)[:10] for d in faltan[:50]]
    saltos = df["fecha"].diff().dt.days.fillna(1) - 1
    reporte["mayor_hueco_dias"] = int(saltos.max())
    huecos = df.loc[saltos > 0, "fecha"]
    reporte["huecos"] = [f"{str(f - pd.Timedelta(days=int(n) + 1))[:10]} → {str(f)[:10]} ({int(n)} días)"
                         for f, n in zip(huecos, saltos[saltos > 0])][:50]
    if reporte["mayor_hueco_dias"] > max_hueco_dias:
        raise DatosInvalidosError(
            f"Hay huecos de hasta {reporte['mayor_hueco_dias']} días consecutivos en la serie: {reporte['huecos'][:5]}. "
            "La descarga está incompleta; no se construyen rendimientos. Revisa la paginación de la fuente."
        )

    incons = (df["high"] < df[["open", "close"]].max(axis=1)) | (df["low"] > df[["open", "close"]].min(axis=1))
    reporte["inconsistencias_OHLC"] = int(incons.sum())

    r = df["close"].pct_change()
    z = (r - r.mean()) / r.std()
    extremos = df.loc[z.abs() > 5, ["fecha", "close"]].assign(rendimiento=r[z.abs() > 5])
    reporte["rendimientos_extremos_|z|>5"] = int(len(extremos))

    reporte["filas_finales"] = int(len(df))
    reporte["primera_fecha"] = str(df["fecha"].min())[:10]
    reporte["ultima_fecha"] = str(df["fecha"].max())[:10]
    validar_precios(df, minimo=minimo)
    return df, reporte, extremos


# ----------------------------------------------------------------------------
# Objetivo, ventanas y particiones
# ----------------------------------------------------------------------------
def construir_dataset(precios: pd.DataFrame, rezagos: int = CONFIG["REZAGOS"]):
    """Construye ejemplos con fecha de emisión t.

    Entradas: los `rezagos` rendimientos más recientes r_{t-k} = P_{t-k}/P_{t-k-1} - 1 (k=0..rezagos-1),
    todos conocidos al cierre de t. Objetivo: y_t = P_{t+1}/P_t - 1.
    Devuelve (dataset con objetivo observable, fila futura sin objetivo).
    """
    validar_precios(precios)
    p = precios.set_index("fecha")
    r = p["close"].pct_change()
    cols = nombres_rezagos("r", rezagos)
    COLS_REZAGOS[:] = cols
    ds = pd.DataFrame({c: r.shift(rezagos - 1 - i) for i, c in enumerate(cols)}, index=p.index)
    fechas = pd.Series(p.index, index=p.index)
    ds.insert(0, "fecha_primera_entrada", fechas.shift(rezagos))  # P_{t-rezagos}, primer precio usado
    ds["cierre_t"] = p["close"]
    ds["fecha_objetivo"] = fechas.shift(-1)
    ds["cierre_objetivo"] = p["close"].shift(-1)
    ds["y"] = ds["cierre_objetivo"] / ds["cierre_t"] - 1
    ds.index.name = "fecha_emision"
    completas = ds[cols].notna().all(axis=1)
    futura = ds.loc[completas & ds["y"].isna()].tail(1)
    ds = ds.loc[completas & ds["y"].notna()].copy()
    if not np.isfinite(ds[cols + ["y"]].to_numpy()).all():
        raise DatosInvalidosError("El dataset contiene valores no finitos tras construir rendimientos.")
    return ds, futura


def particionar(ds: pd.DataFrame, p_tr: float = CONFIG["P_TR"], p_va: float = CONFIG["P_VA"]):
    """TR/VA/TE cronológicos por fecha objetivo (70/15/15). Sin división aleatoria."""
    if len(ds) == 0:
        raise DatosInvalidosError("No se puede particionar un conjunto vacío.")
    ds = ds.sort_values("fecha_objetivo")
    n = len(ds)
    n_tr, n_va = int(round(n * p_tr)), int(round(n * p_va))
    partes = {"TR": ds.iloc[:n_tr], "VA": ds.iloc[n_tr:n_tr + n_va], "TE": ds.iloc[n_tr + n_va:]}
    limites = {
        "TR_fin_objetivo": str(partes["TR"]["fecha_objetivo"].max())[:10],
        "VA_inicio_objetivo": str(partes["VA"]["fecha_objetivo"].min())[:10],
        "VA_fin_objetivo": str(partes["VA"]["fecha_objetivo"].max())[:10],
        "TE_inicio_objetivo": str(partes["TE"]["fecha_objetivo"].min())[:10],
    }
    comprobar_orden(partes)
    return partes, tabla_particiones(partes), limites


def particionar_por_fechas(ds: pd.DataFrame, limites: dict):
    """Aplica límites ya fijados (cap. 7) a otro dataset, p. ej. con indicadores."""
    fo = ds["fecha_objetivo"]
    partes = {
        "TR": ds.loc[fo <= pd.Timestamp(limites["TR_fin_objetivo"])],
        "VA": ds.loc[(fo >= pd.Timestamp(limites["VA_inicio_objetivo"])) & (fo <= pd.Timestamp(limites["VA_fin_objetivo"]))],
        "TE": ds.loc[fo >= pd.Timestamp(limites["TE_inicio_objetivo"])],
    }
    comprobar_orden(partes)
    return partes, tabla_particiones(partes)


def comprobar_orden(partes: dict) -> None:
    for k, v in partes.items():
        if len(v) == 0:
            raise DatosInvalidosError(f"La partición {k} quedó vacía. Revisa proporciones y número de observaciones.")
    if not partes["TR"]["fecha_objetivo"].max() < partes["VA"]["fecha_objetivo"].min():
        raise FugaInformacionError("El último objetivo de TR no es anterior al primero de VA.")
    if not partes["VA"]["fecha_objetivo"].max() < partes["TE"]["fecha_objetivo"].min():
        raise FugaInformacionError("El último objetivo de VA no es anterior al primero de TE.")
    for k, v in partes.items():
        if not (v.index < v["fecha_objetivo"]).all():
            raise FugaInformacionError(f"En {k} hay ejemplos cuya fecha de emisión no es anterior a su objetivo.")


def tabla_particiones(partes: dict) -> pd.DataFrame:
    filas = []
    for k, v in partes.items():
        filas.append({
            "Conjunto": k, "Ejemplos": len(v),
            "Primera emisión": str(v.index.min())[:10], "Última emisión": str(v.index.max())[:10],
            "Primer objetivo": str(v["fecha_objetivo"].min())[:10], "Último objetivo": str(v["fecha_objetivo"].max())[:10],
        })
    t = pd.DataFrame(filas)
    t["Proporción"] = (t["Ejemplos"] / t["Ejemplos"].sum()).round(4)
    return t


# ----------------------------------------------------------------------------
# Matrices de entrada y escalado (ajustado solo con entrenamiento)
# ----------------------------------------------------------------------------
def armar_X3(ds: pd.DataFrame, grupos: list[list[str]]) -> np.ndarray:
    """Tensor ejemplos × pasos × variables. Cada grupo es una secuencia (antigua → reciente)."""
    pasos = {len(g) for g in grupos}
    if len(pasos) != 1:
        raise FormaIncorrectaError(f"Todas las secuencias deben tener el mismo número de pasos; recibido {pasos}.")
    X3 = np.stack([ds[g].to_numpy(dtype=np.float32) for g in grupos], axis=-1)
    validar_forma(X3, (len(ds), pasos.pop(), len(grupos)), "X3")
    if not np.isfinite(X3).all():
        raise DatosInvalidosError("Las entradas contienen NaN o infinitos.")
    return X3


@dataclass
class EscaladorXY:
    """Estandariza X (por variable) e y con medias y desviaciones de entrenamiento."""
    media_x: np.ndarray | None = None
    desv_x: np.ndarray | None = None
    media_y: float = 0.0
    desv_y: float = 1.0
    ajustado_con: str = ""
    n_ajuste: int = 0

    def ajustar(self, X3_tr: np.ndarray, y_tr: np.ndarray, etiqueta: str = "TR"):
        planos = X3_tr.reshape(-1, X3_tr.shape[-1])
        self.media_x = planos.mean(axis=0)
        self.desv_x = planos.std(axis=0)
        self.desv_x[self.desv_x == 0] = 1.0
        self.media_y = float(np.mean(y_tr))
        self.desv_y = float(np.std(y_tr)) or 1.0
        self.ajustado_con, self.n_ajuste = etiqueta, int(len(y_tr))
        return self

    def tx(self, X3: np.ndarray, tipo: str = "LSTM") -> np.ndarray:
        if self.media_x is None:
            raise RuntimeError("El escalador no está ajustado. Llama a ajustar() con TR.")
        Z = ((X3 - self.media_x) / self.desv_x).astype(np.float32)
        return Z if tipo == "LSTM" else Z.reshape(len(Z), -1)

    def ty(self, y):
        return ((np.asarray(y, dtype=float) - self.media_y) / self.desv_y).astype(np.float32)

    def inv_y(self, z):
        return np.asarray(z, dtype=float).reshape(-1) * self.desv_y + self.media_y


# ----------------------------------------------------------------------------
# Métricas
# ----------------------------------------------------------------------------
def metricas(y_real, y_est) -> dict:
    """error = estimado - real. MAE, RMSE y precisión direccional (en escala original).

    Precisión direccional: acierto si coinciden los signos. Los ejemplos con real = 0 o
    estimado = 0 no tienen dirección y se excluyen; si no queda ninguno → no definida (NaN).
    """
    y_real = np.asarray(y_real, dtype=float).reshape(-1)
    y_est = np.asarray(y_est, dtype=float).reshape(-1)
    if len(y_real) == 0 or len(y_real) != len(y_est):
        raise FormaIncorrectaError(f"Métricas: tamaños {len(y_real)} y {len(y_est)}; deben coincidir y ser > 0.")
    if not (np.isfinite(y_real).all() and np.isfinite(y_est).all()):
        raise EntrenamientoError("Métricas: hay valores no finitos en reales o estimados.")
    err = y_est - y_real
    con_dir = (y_real != 0) & (y_est != 0)
    pdir = float(np.mean(np.sign(y_real[con_dir]) == np.sign(y_est[con_dir]))) if con_dir.any() else np.nan
    return {"MAE": float(np.mean(np.abs(err))), "RMSE": float(np.sqrt(np.mean(err ** 2))),
            "precision_direccional": pdir, "n": int(len(y_real)), "n_con_direccion": int(con_dir.sum())}


def formatear_metricas(m: dict) -> dict:
    pd_ = m["precision_direccional"]
    return {"MAE (%)": round(100 * m["MAE"], 4), "RMSE (%)": round(100 * m["RMSE"], 4),
            "Prec. direccional": "no definida" if pd_ != pd_ else round(pd_, 4), "n": m["n"]}


# ----------------------------------------------------------------------------
# Modelos de referencia y redes
# ----------------------------------------------------------------------------
class ModeloCero:
    """Pronóstico de rendimiento igual a cero."""
    def fit(self, X, y):
        return self

    def predict(self, X):
        return np.zeros(len(X))


def construir_red(tipo: str, neuronas: int, pasos: int, variables: int, tasa: float, semilla: int):
    import keras

    keras.backend.clear_session()
    keras.utils.set_random_seed(int(semilla))
    ocultas = max(4, neuronas // 2)
    if tipo == "MLP":
        capas = [keras.Input(shape=(pasos * variables,)),
                 keras.layers.Dense(neuronas, activation="relu"),
                 keras.layers.Dense(ocultas, activation="relu"),
                 keras.layers.Dense(1)]
    elif tipo == "LSTM":
        capas = [keras.Input(shape=(pasos, variables)),
                 keras.layers.LSTM(neuronas),
                 keras.layers.Dense(ocultas, activation="relu"),
                 keras.layers.Dense(1)]
    else:
        raise ValueError("tipo debe ser 'MLP' o 'LSTM'.")
    modelo = keras.Sequential(capas, name=tipo)
    modelo.compile(optimizer=keras.optimizers.Adam(learning_rate=tasa), loss="mse")
    return modelo


def describir_red(modelo) -> str:
    partes = []
    for capa in modelo.layers:
        n = getattr(capa, "units", None)
        partes.append(f"{type(capa).__name__}({n})" if n else type(capa).__name__)
    return " → ".join(partes)


def dispositivo_de(modelo, solicitado: str = "") -> str:
    """Dispositivo donde viven los pesos del modelo (p. ej. .../device:GPU:0)."""
    try:
        w = modelo.weights[0]
        disp = str(getattr(getattr(w, "value", w), "device", ""))
    except (IndexError, AttributeError):
        disp = ""
    if "GPU" in disp or "CPU" in disp:
        return disp
    import tensorflow as tf
    gpu_visible = bool(tf.config.list_physical_devices("GPU"))
    return f"{solicitado} (solicitado; GPU visible={gpu_visible})"


def entrenar_red(tipo: str, neuronas: int, Xtr, ytr, Xva, yva, semilla: int, tasa: float = 1e-3,
                 lote: int = 64, max_epocas: int = 200, paciencia: int = 20,
                 ruta_checkpoint: str | None = None, dispositivo: str = "/GPU:0") -> dict:
    """Entrena con parada temprana sobre VA (restaura los mejores pesos) y registra el dispositivo."""
    import keras
    import tensorflow as tf

    pasos = Xtr.shape[1] if tipo == "LSTM" else 1
    variables = Xtr.shape[2] if tipo == "LSTM" else Xtr.shape[1]
    if tipo == "LSTM":
        validar_forma(Xtr, (len(ytr), None, None), "X_TR (LSTM)")
        validar_forma(Xva, (len(yva), pasos, variables), "X_VA (LSTM)")
    else:
        validar_forma(Xtr, (len(ytr), None), "X_TR (MLP)")
        validar_forma(Xva, (len(yva), variables), "X_VA (MLP)")
    callbacks = [keras.callbacks.EarlyStopping(monitor="val_loss", mode="min", patience=paciencia,
                                               restore_best_weights=True),
                 keras.callbacks.TerminateOnNaN()]
    if ruta_checkpoint:
        callbacks.append(keras.callbacks.ModelCheckpoint(ruta_checkpoint, monitor="val_loss", save_best_only=True))
    t0 = time.time()
    with tf.device(dispositivo):
        modelo = construir_red(tipo, neuronas, pasos, variables, tasa, semilla)
        hist = modelo.fit(Xtr, ytr, validation_data=(Xva, yva), epochs=max_epocas, batch_size=lote,
                          shuffle=True, callbacks=callbacks, verbose=0)
    tiempo = time.time() - t0
    h = pd.DataFrame(hist.history)
    if not np.isfinite(h[["loss", "val_loss"]].to_numpy()).all():
        raise EntrenamientoError(
            f"Pérdida no finita en {tipo}({neuronas}), semilla {semilla}. Revisa escalas, datos y tasa de aprendizaje."
        )
    return {"modelo": modelo, "historia": h, "tiempo_s": round(tiempo, 2), "dispositivo": dispositivo_de(modelo, dispositivo),
            "mejor_epoca": int(h["val_loss"].idxmin()) + 1, "epocas": len(h),
            "parametros": int(modelo.count_params()), "arquitectura": describir_red(modelo)}


def entrenar_red_seguro(*args, lote: int = 64, etapa: str = "entrenamiento", **kw) -> dict:
    """Igual que entrenar_red, pero ante memoria insuficiente registra el incidente, reduce el lote y reintenta."""
    import tensorflow as tf

    while True:
        try:
            res = entrenar_red(*args, lote=lote, **kw)
            res["lote"] = lote
            return res
        except tf.errors.ResourceExhaustedError as exc:
            if lote <= 8:
                raise
            registrar_bitacora(etapa, "Memoria insuficiente en GPU", str(exc)[:150],
                               f"Reducir lote de {lote} a {lote // 2} y reintentar", "Se reintenta con el nuevo lote")
            lote //= 2


def guardar_red(modelo, ruta: str) -> str:
    modelo.save(ruta)
    return ruta


def cargar_red(ruta: str):
    if not os.path.exists(ruta):
        raise FileNotFoundError(f"No existe el checkpoint {ruta}. Ejecuta el notebook que lo genera.")
    import keras
    return keras.models.load_model(ruta)


def predecir(modelo, X) -> np.ndarray:
    pred = np.asarray(modelo.predict(X, verbose=0) if hasattr(modelo, "count_params") else modelo.predict(X)).reshape(-1)
    if not np.isfinite(pred).all():
        raise EntrenamientoError("Predicción no finita. Revisa el modelo y las entradas escaladas.")
    return pred


# ----------------------------------------------------------------------------
# Evidencia de GPU T4
# ----------------------------------------------------------------------------
def evidencia_t4(exigir: bool = True) -> dict:
    """Guarda nvidia-smi, comprueba que TensorFlow ve la GPU y ejecuta una operación en ella.

    Si exigir=True y no hay T4 o la operación no corre en GPU, lanza GPUError (detener el
    entrenamiento profundo y registrar el incidente, como pide el protocolo).
    """
    marca = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d_%H%M%S")
    try:
        smi = subprocess.run(["nvidia-smi"], capture_output=True, text=True, timeout=30).stdout
    except FileNotFoundError:
        smi = ""
    with open(os.path.join(_ruta("evidencia"), f"nvidia_smi_{marca}.txt"), "w", encoding="utf-8") as f:
        f.write(smi or "nvidia-smi no disponible: el entorno no tiene GPU NVIDIA.")
    import keras
    import sklearn
    import tensorflow as tf

    gpus = tf.config.list_physical_devices("GPU")
    disp_op = "sin GPU"
    if gpus:
        with tf.device("/GPU:0"):
            a = tf.random.normal((2000, 2000))
            b = tf.matmul(a, a)
        disp_op = b.device
    info = tf.sysconfig.get_build_info()
    entorno = {
        "fecha": ahora_utc(), "T4_en_nvidia_smi": "T4" in smi, "gpus_tensorflow": [g.name for g in gpus],
        "dispositivo_operacion_prueba": disp_op, "python": platform.python_version(),
        "tensorflow": tf.__version__, "keras": keras.__version__, "numpy": np.__version__,
        "pandas": pd.__version__, "scikit_learn": sklearn.__version__,
        "cuda": info.get("cuda_version"), "cudnn": info.get("cudnn_version"),
    }
    guardar_json(entorno, os.path.join(_ruta("evidencia"), f"entorno_{marca}.json"))
    if exigir and (not entorno["T4_en_nvidia_smi"] or "GPU" not in str(disp_op)):
        raise GPUError(
            "No se detectó una NVIDIA T4 utilizada por TensorFlow. En Colab: Entorno de ejecución → "
            "Cambiar tipo de entorno de ejecución → T4 GPU, y vuelve a ejecutar desde el inicio."
        )
    return {"nvidia_smi": smi, **entorno}


# ----------------------------------------------------------------------------
# Indicadores técnicos (solo historia disponible hasta t; sin relleno hacia atrás)
# ----------------------------------------------------------------------------
def indicadores(precios: pd.DataFrame) -> pd.DataFrame:
    p = precios.set_index("fecha") if "fecha" in precios.columns else precios
    c = p["close"]
    r = c.pct_change()
    out = pd.DataFrame(index=p.index)
    sma20 = c.rolling(20, min_periods=20).mean()
    out["sma20"] = sma20
    out["dist_sma20"] = c / sma20 - 1
    out["vol20"] = r.rolling(20, min_periods=20).std(ddof=1)
    # RSI 14 con suavizado de Wilder (alpha = 1/14)
    delta = c.diff()
    gan = delta.clip(lower=0)
    per = (-delta).clip(lower=0)
    mg = gan.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    mp = per.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    rs = mg / mp.replace(0, np.nan)
    rsi = 100 - 100 / (1 + rs)
    rsi = rsi.mask((mp == 0) & (mg > 0), 100.0)   # sin pérdidas → 100
    rsi = rsi.mask((mp == 0) & (mg == 0), 50.0)   # sin ganancias ni pérdidas → 50 (neutral)
    out["rsi14"] = rsi
    ema12 = c.ewm(span=12, adjust=False, min_periods=12).mean()
    ema26 = c.ewm(span=26, adjust=False, min_periods=26).mean()
    out["macd"] = ema12 - ema26
    out["macd_senal"] = out["macd"].ewm(span=9, adjust=False, min_periods=9).mean()
    out["macd_rel"] = out["macd"] / c
    desv20 = c.rolling(20, min_periods=20).std(ddof=1)
    sup, inf = sma20 + 2 * desv20, sma20 - 2 * desv20
    ancho = (sup - inf).replace(0, np.nan)
    out["bollinger_pctb"] = (c - inf) / ancho
    if {"high", "low"}.issubset(p.columns):
        prev = c.shift(1)
        tr = pd.concat([p["high"] - p["low"], (p["high"] - prev).abs(), (p["low"] - prev).abs()], axis=1).max(axis=1)
        out["atr14"] = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
        out["atr14_rel"] = out["atr14"] / c
    return out


def secuencias(ind: pd.DataFrame, columnas: list[str], pasos: int) -> pd.DataFrame:
    """Para cada indicador crea `pasos` columnas desplazadas (antiguo → reciente)."""
    partes = {}
    for col in columnas:
        for i, nombre in enumerate(nombres_rezagos(col, pasos)):
            partes[nombre] = ind[col].shift(pasos - 1 - i)
    return pd.DataFrame(partes, index=ind.index)


# ----------------------------------------------------------------------------
# Simulación de trading (sección 9 del protocolo)
# ----------------------------------------------------------------------------
def simular(senales: pd.Series, precios: pd.DataFrame, costo: float = CONFIG["COSTO_POR_LADO"],
            capital: float = CONFIG["CAPITAL_INICIAL"], ejecucion: str = "apertura") -> dict:
    """Simulación largo/efectivo.

    * `senales`: 1 = comprar/mantener comprado, 0 = efectivo; índice = fecha de emisión t.
    * La señal de t se ejecuta en la apertura de t+1 (o al cierre de t+1 si ejecucion='cierre').
    * Posición objetivo 100 % del capital disponible, incluyendo el costo en el cálculo de la cantidad.
    * Costo por compra y por venta sobre el monto negociado, solo cuando cambia la posición.
    * Patrimonio valorado al cierre de cada periodo; al final se liquida al último cierre con costo.
    """
    p = precios.set_index("fecha") if "fecha" in precios.columns else precios
    s = senales.astype(int).sort_index()
    if len(s) == 0:
        raise DatosInvalidosError("Simulación: no hay señales.")
    if not set(np.unique(s)).issubset({0, 1}):
        raise ValueError("Las señales deben ser 0 (efectivo) o 1 (comprado).")
    pos = p.index.get_indexer(s.index)
    if (pos < 0).any() or (pos + 1 >= len(p)).any():
        raise FugaInformacionError("Hay señales sin una fecha siguiente de ejecución en los precios.")
    fechas_ej = p.index[pos + 1]
    col = "open" if ejecucion == "apertura" else "close"
    efectivo, cantidad, costo_entrada = float(capital), 0.0, 0.0
    costos, filas, operaciones = 0.0, [], []
    for f_em, f_ej, senal in zip(s.index, fechas_ej, s.to_numpy()):
        precio = float(p.at[f_ej, col])
        cargo, accion = 0.0, "sin cambio"
        if senal == 1 and cantidad == 0:
            cantidad = efectivo / (precio * (1 + costo))
            cargo = cantidad * precio * costo
            costo_entrada = cantidad * precio + cargo
            efectivo -= costo_entrada
            efectivo = max(efectivo, 0.0) if abs(efectivo) < 1e-6 else efectivo
            accion = "compra"
            entrada = {"fecha_compra": f_ej, "precio_compra": precio}
        elif senal == 0 and cantidad > 0:
            bruto = cantidad * precio
            cargo = bruto * costo
            efectivo += bruto - cargo
            operaciones.append({**entrada, "fecha_venta": f_ej, "precio_venta": precio,
                                "beneficio_neto": bruto - cargo - costo_entrada})
            cantidad, accion = 0.0, "venta"
        costos += cargo
        cierre = float(p.at[f_ej, "close"])
        filas.append({"fecha": f_ej, "fecha_emision_senal": f_em, "precio_ejecucion": precio, "senal": int(senal),
                      "accion": accion, "posicion_cantidad": cantidad, "efectivo": efectivo, "costo": cargo,
                      "costos_acumulados": costos, "cierre": cierre, "patrimonio": efectivo + cantidad * cierre})
    if cantidad > 0:  # liquidación final al último cierre
        precio = filas[-1]["cierre"]
        bruto = cantidad * precio
        cargo = bruto * costo
        efectivo += bruto - cargo
        costos += cargo
        operaciones.append({**entrada, "fecha_venta": filas[-1]["fecha"], "precio_venta": precio,
                            "beneficio_neto": bruto - cargo - costo_entrada})
        filas[-1].update({"accion": filas[-1]["accion"] + " + liquidación al cierre", "posicion_cantidad": 0.0,
                          "efectivo": efectivo, "costo": filas[-1]["costo"] + cargo, "costos_acumulados": costos,
                          "patrimonio": efectivo})
    tabla = pd.DataFrame(filas)
    ops = pd.DataFrame(operaciones)
    patr = np.r_[capital, tabla["patrimonio"].to_numpy()]
    resumen = {
        "patrimonio_final": float(patr[-1]),
        "rendimiento_neto_%": 100 * (patr[-1] / capital - 1),
        "max_drawdown_%": 100 * max_drawdown(patr),
        "operaciones_cerradas": int(len(ops)),
        "ordenes": 2 * int(len(ops)),  # cada operación cerrada = una compra + una venta
        "win_rate_%": (100 * float((ops["beneficio_neto"] > 0).mean())) if len(ops) else np.nan,
        "costos_totales": float(costos),
        "dias_en_posicion_%": 100 * float((tabla["senal"] == 1).mean()),
        "inicio_ejecucion": str(tabla["fecha"].iloc[0])[:10],
        "fin": str(tabla["fecha"].iloc[-1])[:10],
    }
    return {"resumen": resumen, "tabla": tabla, "operaciones": ops}


def max_drawdown(patrimonio) -> float:
    """Mayor caída relativa desde un máximo previo (valor negativo o 0)."""
    v = np.asarray(patrimonio, dtype=float)
    pico = np.maximum.accumulate(v)
    return float(np.min(v / pico - 1))


def comparar_estrategias(senales: dict, precios, costo=CONFIG["COSTO_POR_LADO"], capital=CONFIG["CAPITAL_INICIAL"]):
    """Simula varias series de señales con las mismas fechas y agrega efectivo y comprar y mantener."""
    base = next(iter(senales.values()))
    todas = dict(senales)
    todas["Comprar y mantener"] = pd.Series(1, index=base.index)
    todas["Efectivo"] = pd.Series(0, index=base.index)
    res = {k: simular(v, precios, costo, capital) for k, v in todas.items()}
    tabla = pd.DataFrame({k: v["resumen"] for k, v in res.items()}).T
    return tabla, res


# ----------------------------------------------------------------------------
# Entorno del futuro agente (capítulo 10)
# ----------------------------------------------------------------------------
class EntornoTrading:
    """Entorno largo/efectivo para un agente DQN/DDQN (diseño; no se entrena aquí).

    Estado en t (conocido al cierre de t): últimos 5 rendimientos, pronóstico del modelo para t+1,
    volatilidad de 20 rendimientos, fracción del patrimonio en efectivo y bandera de posición.
    Acciones: 0 = MANTENER (conservar la posición actual: comprado o en efectivo),
              1 = COMPRAR (solo si está en efectivo), 2 = VENDER (solo una posición existente).
    Ejecución: apertura de t+1.  Recompensa: cambio del patrimonio (después de costos) entre el
    cierre de t y el cierre de t+1; se calcula al cierre de t+1.
    """
    ACCIONES = {0: "MANTENER", 1: "COMPRAR", 2: "VENDER"}

    def __init__(self, precios: pd.DataFrame, caracteristicas: pd.DataFrame, pronosticos: pd.Series,
                 costo: float = CONFIG["COSTO_POR_LADO"], capital: float = CONFIG["CAPITAL_INICIAL"]):
        self.p = precios.set_index("fecha") if "fecha" in precios.columns else precios
        self.x = caracteristicas.sort_index()
        self.pron = pronosticos.reindex(self.x.index)
        if self.pron.isna().any():
            raise DatosInvalidosError("Faltan pronósticos para algunas fechas del entorno.")
        self.fechas = self.x.index
        pos = self.p.index.get_indexer(self.fechas)
        if (pos < 0).any() or pos[-1] + 1 >= len(self.p):
            raise FugaInformacionError("Cada fecha del entorno necesita una vela siguiente para ejecutar.")
        self.costo, self.capital = costo, capital
        self.reset()

    def reset(self):
        self.i, self.efectivo, self.cantidad, self.costos = 0, float(self.capital), 0.0, 0.0
        self.registro = []
        return self.estado()

    def patrimonio_al_cierre(self, fecha) -> float:
        return self.efectivo + self.cantidad * float(self.p.at[fecha, "close"])

    def estado(self) -> dict:
        t = self.fechas[self.i]
        fila = self.x.loc[t]
        patr = self.patrimonio_al_cierre(t)
        est = {f"r_t-{k}" if k else "r_t": float(fila[f"r_t-{k}" if k else "r_t"]) for k in range(4, -1, -1)}
        est.update({"pronostico_t+1": float(self.pron.loc[t]), "vol20": float(fila["vol20"]),
                    "efectivo_frac": self.efectivo / patr, "posicion": int(self.cantidad > 0),
                    "fecha_estado": str(t)[:10]})
        return est

    def acciones_validas(self) -> list[int]:
        return [0, 2] if self.cantidad > 0 else [0, 1]

    def step(self, accion: int):
        if accion not in self.ACCIONES:
            raise ValueError(f"Acción {accion} no existe. Usa 0, 1 o 2.")
        t = self.fechas[self.i]
        t1 = self.p.index[self.p.index.get_loc(t) + 1]
        patr_t = self.patrimonio_al_cierre(t)
        invalida = accion not in self.acciones_validas()
        ejecutada = 0 if invalida else accion
        precio = float(self.p.at[t1, "open"])
        cargo = 0.0
        if ejecutada == 1:
            self.cantidad = self.efectivo / (precio * (1 + self.costo))
            cargo = self.cantidad * precio * self.costo
            self.efectivo -= self.cantidad * precio + cargo
            self.efectivo = 0.0 if abs(self.efectivo) < 1e-6 else self.efectivo
        elif ejecutada == 2:
            bruto = self.cantidad * precio
            cargo = bruto * self.costo
            self.efectivo += bruto - cargo
            self.cantidad = 0.0
        if self.efectivo < -1e-6 or self.cantidad < 0:
            raise AssertionError("Restricción violada: efectivo negativo o posición corta.")
        self.costos += cargo
        patr_t1 = self.patrimonio_al_cierre(t1)
        recompensa = patr_t1 - patr_t
        info = {"fecha_decision": str(t)[:10], "fecha_ejecucion": str(t1)[:10], "accion_solicitada": self.ACCIONES[accion],
                "accion_ejecutada": self.ACCIONES[ejecutada], "accion_invalida": invalida, "precio_ejecucion": precio,
                "costo": cargo, "patrimonio_t": patr_t, "patrimonio_t+1": patr_t1, "recompensa": recompensa}
        self.registro.append(info)
        self.i = int(self.fechas.searchsorted(t1))  # siguiente estado: cierre de t+1
        terminado = self.i >= len(self.fechas)
        if not terminado:
            return self.estado(), recompensa, False, info
        return None, recompensa, True, info
