"""API del agente (FastAPI). Documentación interactiva en http://localhost:8000/docs

Rutas de la UI: requieren token de sesión (Authorization: Bearer …) obtenido en /api/auth/login.
Gateway del LLM: /llm/v1/chat requiere la API key secreta (X-API-Key) y rechaza claves ausentes o incorrectas.
No existe ninguna ruta que envíe órdenes reales a MEXC: solo datos públicos y simulación Paper (laboratorio).
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import math
import time
from contextlib import asynccontextmanager
from dataclasses import asdict

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .agente import CUENTA_LIVE, Agente
from .config import LimitesRiesgo, cargar_config, cargar_limites, guardar_limites
from .db import BaseDatos
from .errores import ErrorAgente, ErrorModelo
from .llm import AsesorLLM, GatewayLLM
from .mexc import ClienteMexc
from .modelo import ModeloPredictivo, explicar
from .notificaciones import Notificador
from .pnl import calcular_pnl
from .reporte import comparar
from .seguridad import (ErrorAutenticacion, crear_token, enmascarar, verificar_password, verificar_token)

cfg = cargar_config()
db = BaseDatos(cfg.ruta_db)
mercado = ClienteMexc(cfg.reintentos, cfg.espera_base_s)
gateway = GatewayLLM(cfg.ollama_url, cfg.ollama_modelo, cfg.llm_api_key, cfg.llm_timeout_s)
asesor = AsesorLLM(gateway, cfg.llm_api_key, cfg.llm_usar_herramientas, cfg.reintentos, cfg.espera_base_s)
SECRETOS = [x for x in (cfg.llm_api_key, cfg.secreto_sesion, cfg.admin_password_hash, cfg.telegram_bot_token) if x]

try:
    modelo = ModeloPredictivo(cfg.ruta_modelos)
    error_modelo = None
except ErrorModelo as exc:
    modelo, error_modelo = None, str(exc)
    db.registrar_error("modelo", str(exc), "El agente no puede iniciar hasta cargar el modelo", CUENTA_LIVE)

notificador = Notificador(cfg, db)
agente = Agente(cfg, db, mercado, modelo, asesor, lambda: cargar_limites(cfg.ruta_riesgo), notificador=notificador)

# ----------------------------------------------------------------------------- laboratorio multi-activo
RUTA_ACTIVOS = cfg.ruta_modelos.parent.parent / "activos.txt"


def leer_activos() -> list[str]:
    if not RUTA_ACTIVOS.exists():
        return [cfg.simbolo]
    lista = [l.strip().upper() for l in RUTA_ACTIVOS.read_text(encoding="utf-8").splitlines()
             if l.strip() and not l.strip().startswith("#")]
    return [cfg.simbolo] + [x for x in lista if x != cfg.simbolo]


laboratorio: dict[str, Agente] = {}          # simbolo → agente de laboratorio (cuenta 'lab-<SIMBOLO>')
for _s in leer_activos()[1:]:
    _dir = cfg.ruta_modelos / _s
    if not (_dir / "contrato_variables.json").exists():
        continue                             # sin modelo entrenado todavía (entrenar_activos.bat)
    try:
        _cfg = dataclasses.replace(cfg, simbolo=_s, ruta_modelos=_dir)
        laboratorio[_s] = Agente(_cfg, db, mercado, ModeloPredictivo(_dir), asesor, lambda: cargar_limites(cfg.ruta_riesgo),
                                 notificador=Notificador(_cfg, db), cuenta=f"lab-{_s}")
    except ErrorModelo as exc:
        db.registrar_error("modelo", f"{_s}: {exc}", "Activo fuera del laboratorio", f"lab-{_s}")


def todos() -> list[Agente]:
    return [agente, *laboratorio.values()]


def agente_de(simbolo: str | None) -> Agente:
    s = (simbolo or cfg.simbolo).upper()
    if s == cfg.simbolo:
        return agente
    if s not in laboratorio:
        raise HTTPException(404, f"{s} no está en el laboratorio (¿falta entrenarlo con entrenar_activos.bat?).")
    return laboratorio[s]


def _sin_nan(x):
    """JSON estricto: NaN/inf (p. ej. precisión direccional no definida del pronóstico cero) → None."""
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: _sin_nan(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_sin_nan(v) for v in x]
    return x


def metricas_modelo(ag: Agente) -> dict | None:
    ruta = ag.cfg.ruta_modelos / "metricas.json"
    try:
        return _sin_nan(json.loads(ruta.read_text(encoding="utf-8"))) if ruta.exists() else None
    except ValueError:
        return None


async def bucle_programado():
    """Revisa periódicamente si cerró una vela diaria nueva, para el activo principal y cada activo del laboratorio.
    Cada agente decide solo si está 'corriendo'; un fallo en un activo no afecta a los demás."""
    await asyncio.sleep(5)
    while True:
        for ag in todos():
            if ag.estado()["estado"] != "corriendo":
                continue
            try:
                await run_in_threadpool(ag.ciclo)
            except ErrorAgente:
                pass                      # ya quedó registrado en la tabla errores y, si aplica, el agente se pausó
            except Exception as exc:      # noqa: BLE001 — cualquier fallo inesperado pausa a ese agente
                db.registrar_error("inesperado", enmascarar(repr(exc), SECRETOS), "Agente pausado", ag.cuenta)
                ag.pausar("sistema", f"Error inesperado: {type(exc).__name__}")
        db.escribir_estado("ultima_revision", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        await asyncio.sleep(cfg.revision_cada_s)


@asynccontextmanager
async def ciclo_vida(_app: FastAPI):
    previo = db.leer_estado("replay") or {}
    if previo.get("en_curso"):                    # el backend se cerró a media prueba histórica: se libera el botón
        db.escribir_estado("replay", {**previo, "en_curso": False, "error": "Interrumpido por un reinicio del backend"})
    tarea = asyncio.create_task(bucle_programado())
    db.registrar_control("sistema", "arranque_backend",
                         f"Estado recuperado: {agente.estado()['estado']} · laboratorio: {len(laboratorio)} activos")
    yield
    tarea.cancel()


class RespuestaJSON(JSONResponse):
    """JSON estricto en TODAS las respuestas: NaN/inf (p. ej. un indicador aún sin historia) se envían como null
    en lugar de romper la respuesta con «Out of range float values are not JSON compliant»."""

    def render(self, content) -> bytes:
        return json.dumps(_sin_nan(content), ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


app = FastAPI(title="Vigía Cripto — asesor y laboratorio de criptoactivos", version="1.3.0", lifespan=ciclo_vida,
              default_response_class=RespuestaJSON)
app.add_middleware(CORSMiddleware, allow_origins=list(cfg.origenes_cors), allow_credentials=False,
                   allow_methods=["GET", "POST", "PUT"], allow_headers=["Authorization", "Content-Type", "X-API-Key"])


@app.exception_handler(ErrorAutenticacion)
async def _auth(_req: Request, exc: ErrorAutenticacion):
    return JSONResponse(status_code=401, content={"detalle": str(exc)})


@app.exception_handler(ErrorAgente)
async def _agente(_req: Request, exc: ErrorAgente):
    codigo = 503 if exc.pausa else 409
    return JSONResponse(status_code=codigo, content={"tipo": exc.tipo, "detalle": enmascarar(str(exc), SECRETOS)})


def usuario_actual(authorization: str | None = Header(None)) -> str:
    token = authorization.split(" ", 1)[1] if authorization and authorization.lower().startswith("bearer ") else None
    return verificar_token(token, cfg.secreto_sesion)


# ----------------------------------------------------------------------------- autenticación
class Login(BaseModel):
    usuario: str
    password: str


@app.post("/api/auth/login", tags=["autenticación"])
async def login(datos: Login):
    ok = datos.usuario == cfg.admin_usuario and verificar_password(datos.password, cfg.admin_password_hash)
    if not ok:
        await asyncio.sleep(0.8)
        db.registrar_error("clave_incorrecta", f"Inicio de sesión fallido para '{datos.usuario[:40]}'", "Acceso rechazado")
        raise ErrorAutenticacion("Usuario o contraseña incorrectos.")
    return {"token": crear_token(datos.usuario, cfg.secreto_sesion, cfg.duracion_sesion_min),
            "expira_min": cfg.duracion_sesion_min, "usuario": datos.usuario}


@app.get("/api/salud", tags=["sistema"])
def salud():
    return {"ok": True, "modo": "paper", "ordenes_reales": False, "simbolo": cfg.simbolo}


# ----------------------------------------------------------------------------- lectura para la UI
@app.get("/api/estado", tags=["panel"])
def estado(_u: str = Depends(usuario_actual)):
    cart = db.cartera(CUENTA_LIVE)
    ultimo = db.leer_estado("ultimo_ciclo")
    precio = (ultimo or {}).get("cierre")
    return {
        "agente": agente.estado(), "simbolo": cfg.simbolo, "intervalo": cfg.intervalo,
        "cartera": {**cart, "precio_valoracion": precio,
                    "patrimonio": cart["efectivo"] + cart["cantidad"] * (precio or 0) if precio else cart["efectivo"]},
        "ultimo_ciclo": ultimo, "ultima_revision": db.leer_estado("ultima_revision"),
        "limites": asdict(cargar_limites(cfg.ruta_riesgo)),
        "modelo": {"cargado": modelo is not None, "version": getattr(modelo, "version", None), "error": error_modelo},
        "llm": {"modelo": cfg.ollama_modelo, "url": cfg.ollama_url},
        "replay": db.leer_estado("replay"),
    }


def _tabla(sql: str, params=()):
    return db.consultar(sql, params)


@app.get("/api/decisiones", tags=["panel"])
def decisiones(cuenta: str = CUENTA_LIVE, limite: int = Query(50, le=500), _u: str = Depends(usuario_actual)):
    return _tabla("SELECT * FROM decisiones WHERE cuenta=? ORDER BY id DESC LIMIT ?", (cuenta, limite))


@app.get("/api/ordenes", tags=["panel"])
def ordenes(cuenta: str = CUENTA_LIVE, limite: int = Query(100, le=1000), _u: str = Depends(usuario_actual)):
    return _tabla("SELECT * FROM ordenes_paper WHERE cuenta=? ORDER BY id DESC LIMIT ?", (cuenta, limite))


@app.get("/api/patrimonio", tags=["panel"])
def patrimonio(cuenta: str = CUENTA_LIVE, _u: str = Depends(usuario_actual)):
    return _tabla("SELECT fecha, efectivo, cantidad, precio, patrimonio FROM patrimonio WHERE cuenta=? ORDER BY id", (cuenta,))


@app.get("/api/pnl", tags=["panel"])
async def pnl(cuenta: str = CUENTA_LIVE, _u: str = Depends(usuario_actual)):
    """Operaciones cerradas (compra → venta) con su PnL, posición abierta y PnL realizado / no realizado / total.
    La cuenta en vivo se valora con el último precio de MEXC; un replay, con su último precio registrado."""
    precio = None
    if cuenta == CUENTA_LIVE:
        try:
            precio = await run_in_threadpool(mercado.precio_actual, cfg.simbolo)
        except ErrorAgente:
            precio = None                      # sin internet: se usa el último precio registrado
    try:
        return calcular_pnl(db, cuenta, precio)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/activos", tags=["laboratorio"])
async def activos(_u: str = Depends(usuario_actual)):
    """Laboratorio: por activo, última decisión en vivo, calidad del modelo en VA/TE y PnL de su cuenta."""
    filas = []
    for ag in todos():
        ult = db.leer_estado(ag._clave("ultimo_ciclo"))
        met = metricas_modelo(ag)
        op = db.consultar("SELECT fecha_vela, creado FROM oportunidades WHERE simbolo=? ORDER BY id DESC LIMIT 1",
                          (ag.cfg.simbolo,))
        try:
            p = calcular_pnl(db, ag.cuenta)
            pnl = {k: p[k] for k in ("patrimonio", "pnl_total", "pnl_total_pct", "operaciones_cerradas", "win_rate_pct")}
        except KeyError:
            pnl = None
        filas.append({
            "simbolo": ag.cfg.simbolo, "cuenta": ag.cuenta, "principal": ag is agente, "estado": ag.estado()["estado"],
            "version_modelo": getattr(ag.modelo, "version", None),
            "ultimo": None if not ult else {k: ult.get(k) for k in ("fecha_vela", "cierre", "pronostico", "senal_modelo",
                                                                     "accion_llm", "accion_final", "aprobada")},
            "modelo": None if not met else {
                "con_ventaja": met.get("con_ventaja"), "dispositivo": met.get("dispositivo"),
                "rmse_te_lstm": met["TE"]["lstm"]["RMSE"], "rmse_te_cero": met["TE"]["cero"]["RMSE"],
                "regla_te_pct": met["simulacion_TE"]["rendimiento_regla_%"],
                "byh_te_pct": met["simulacion_TE"]["rendimiento_byh_%"],
                "te_desde": met.get("limites", {}).get("TE_inicio_objetivo"), "te_hasta": met.get("hasta")},
            "ultima_oportunidad": op[0] if op else None, "pnl": pnl,
        })
    return {"activos": filas, "en_lista": leer_activos(),
            "sin_modelo": [s for s in leer_activos() if s != cfg.simbolo and s not in laboratorio]}


_cache_senales: dict[str, dict] = {}         # simbolo → pronóstico de su última vela cerrada (se recalcula al cerrar otra)


def _senal_actual(ag: Agente) -> dict:
    """Pronóstico del modelo para la última vela cerrada, SIN LLM y sin registrar nada (solo lectura)."""
    vs = mercado.velas_cerradas(ag.cfg.simbolo, ag.cfg.intervalo, 200)
    previa = _cache_senales.get(ag.cfg.simbolo)
    if previa and previa["open_time"] == vs[-1]["open_time"]:
        return previa
    pred = ag.modelo.predecir(vs)
    met = metricas_modelo(ag) or {}
    salida = {"simbolo": ag.cfg.simbolo, "open_time": vs[-1]["open_time"], "fecha_vela": pred["fecha_vela"],
              "cierre": pred["cierre"], "pronostico": pred["pronostico"], "senal_modelo": pred["senal_modelo"],
              "delta": pred["delta"], "con_ventaja": met.get("con_ventaja")}
    _cache_senales[ag.cfg.simbolo] = salida
    return salida


@app.get("/api/senales", tags=["laboratorio"])
async def senales(_u: str = Depends(usuario_actual)):
    """Mapa de señales: pronóstico de t+1 de cada modelo con la última vela cerrada de MEXC (sin LLM, solo lectura)."""
    filas, errores = [], []
    for ag in todos():
        if ag.modelo is None:
            continue
        try:
            filas.append(await run_in_threadpool(_senal_actual, ag))
        except (ErrorAgente, ValueError) as exc:
            errores.append(f"{ag.cfg.simbolo}: {enmascarar(str(exc), SECRETOS)[:120]}")
    filas.sort(key=lambda f: f["pronostico"], reverse=True)
    return {"senales": filas, "errores": errores}


@app.get("/api/pnl/resumen", tags=["panel"])
def pnl_resumen(_u: str = Depends(usuario_actual)):
    """PnL de todas las cuentas (en vivo, laboratorio y replays) para el ranking del resumen."""
    filas = []
    for c in db.consultar("SELECT cuenta, modo, simbolo, nota FROM carteras ORDER BY creado DESC"):
        p = calcular_pnl(db, c["cuenta"])
        filas.append({**c, **{k: p[k] for k in ("patrimonio", "pnl_total", "pnl_total_pct", "operaciones_cerradas",
                                                 "win_rate_pct", "capital_inicial")}})
    return filas


_cache_precios: dict = {"t": 0.0, "datos": {}}


@app.get("/api/precios", tags=["laboratorio"])
async def precios(_u: str = Depends(usuario_actual)):
    """Precio en vivo y variación de 24 h (MEXC, datos públicos) de todos los activos. Caché de 10 s."""
    if time.time() - _cache_precios["t"] > 10:
        try:
            _cache_precios["datos"] = await run_in_threadpool(mercado.tickers_24h, [a.cfg.simbolo for a in todos()])
            _cache_precios["t"] = time.time()
        except ErrorAgente as exc:
            return {"precios": _cache_precios["datos"], "actualizado": _cache_precios["t"], "error": str(exc)}
    return {"precios": _cache_precios["datos"], "actualizado": _cache_precios["t"]}


@app.get("/api/velas", tags=["laboratorio"])
async def velas(simbolo: str | None = None, dias: int = Query(120, ge=20, le=500), cuenta: str | None = None,
                _u: str = Depends(usuario_actual)):
    """Velas diarias cerradas de MEXC para la gráfica + decisiones y órdenes de la cuenta elegida (marcadores)."""
    ag = agente_de(simbolo)
    cuenta = cuenta or ag.cuenta
    try:
        vs = await run_in_threadpool(mercado.velas_cerradas, ag.cfg.simbolo, ag.cfg.intervalo, dias)
    except ErrorAgente as exc:
        raise HTTPException(503, str(exc)) from exc
    return {
        "simbolo": ag.cfg.simbolo, "cuenta": cuenta,
        "velas": [{"t": v["open_time"], "o": v["open"], "h": v["high"], "l": v["low"], "c": v["close"]} for v in vs],
        "decisiones": _tabla("SELECT fecha_vela, pronostico, senal_modelo, accion_llm, accion_final, aprobada "
                             "FROM decisiones WHERE cuenta=? ORDER BY open_time", (cuenta,)),
        "ordenes": _tabla("SELECT fecha_ejecucion, lado, cantidad, precio_ejecucion FROM ordenes_paper WHERE cuenta=? "
                          "ORDER BY id", (cuenta,)),
        "metricas": metricas_modelo(ag),
    }


@app.get("/api/red", tags=["laboratorio"])
async def red(simbolo: str | None = None, _u: str = Depends(usuario_actual)):
    """Mapa neuronal: entradas, memoria de la LSTM paso a paso, capas densas y pronóstico con la última vela real."""
    ag = agente_de(simbolo)
    if ag.modelo is None:
        raise HTTPException(409, "No hay modelo cargado para este activo.")
    try:
        vs = await run_in_threadpool(mercado.velas_cerradas, ag.cfg.simbolo, ag.cfg.intervalo, 200)
        datos = await run_in_threadpool(explicar, ag.modelo, vs)
    except ErrorAgente as exc:
        raise HTTPException(503, str(exc)) from exc
    return {"simbolo": ag.cfg.simbolo, **datos, "ultimo": db.leer_estado(ag._clave("ultimo_ciclo"))}


@app.post("/api/replay/laboratorio", tags=["evaluación"])
async def replay_laboratorio(u: str = Depends(usuario_actual)):
    """Genera operaciones: replay rápido «solo modelo» de TODOS los activos sobre su periodo de prueba, uno tras otro."""
    if (db.leer_estado("replay") or {}).get("en_curso"):
        raise HTTPException(409, "Ya hay un replay en curso.")
    plan = []
    for ag in todos():
        met = metricas_modelo(ag)
        if met and met.get("limites", {}).get("TE_inicio_objetivo") and met.get("hasta"):
            plan.append((ag, met["limites"]["TE_inicio_objetivo"], met["hasta"]))
    # El cálculo reemplaza al anterior: se borran solo los historiales de prueba «solo modelo» (derivados y regenerables);
    # los historiales en vivo y los replays con LLM se conservan.
    viejas = [r["cuenta"] for r in db.consultar("SELECT cuenta FROM carteras WHERE modo='replay' AND cuenta LIKE 'replay-%-modelo-%'")]
    with db.transaccion() as con:
        for tabla in ("velas_procesadas", "decisiones", "ordenes_paper", "patrimonio", "carteras"):
            con.executemany(f"DELETE FROM {tabla} WHERE cuenta=?", [(c,) for c in viejas])
    db.escribir_estado("replay", {"en_curso": True, "laboratorio": True, "total": len(plan), "hechos": 0})
    db.registrar_control(u, "replay_laboratorio", f"{len(plan)} activos; reemplaza {len(viejas)} historiales de prueba")

    async def correr():
        hechos, cuentas = 0, []
        for ag, desde, hasta in plan:
            try:
                res = await run_in_threadpool(lambda: ag.replay(desde, hasta, u, 500, con_llm=False))
                cuentas.append(res["cuenta"])
            except Exception as exc:  # noqa: BLE001 — un activo que falla no detiene a los demás
                db.registrar_error("replay", f"{ag.cfg.simbolo}: {enmascarar(str(exc), SECRETOS)}"[:300], "Activo omitido")
            hechos += 1
            db.escribir_estado("replay", {"en_curso": True, "laboratorio": True, "total": len(plan), "hechos": hechos,
                                          "actual": ag.cfg.simbolo})
        db.escribir_estado("replay", {"en_curso": False, "laboratorio": True, "total": len(plan), "hechos": hechos,
                                      "cuentas": cuentas})

    asyncio.create_task(correr())
    return {"aceptado": True, "activos": len(plan)}


@app.post("/api/activos/escanear", tags=["laboratorio"])
async def escanear(u: str = Depends(usuario_actual)):
    """Revisa ahora la última vela de cada activo del laboratorio que esté corriendo (en segundo plano)."""
    db.registrar_control(u, "escanear_laboratorio")

    async def correr():
        for ag in laboratorio.values():
            if ag.estado()["estado"] == "corriendo":
                try:
                    await run_in_threadpool(ag.ciclo)
                except Exception:  # noqa: BLE001 — queda en la bitácora; sigue con el siguiente activo
                    pass
    asyncio.create_task(correr())
    return {"aceptado": True, "activos": len(laboratorio)}


@app.get("/api/oportunidades", tags=["avisos"])
def oportunidades(limite: int = Query(50, le=500), _u: str = Depends(usuario_actual)):
    """Oportunidades detectadas (modelo COMPRAR + LLM COMPRAR + riesgo aprobado) y los canales por los que se avisó."""
    return {"canales": notificador.canales(),
            "lista": _tabla("SELECT * FROM oportunidades ORDER BY id DESC LIMIT ?", (limite,))}


@app.post("/api/avisos/probar", tags=["avisos"])
async def probar_aviso(u: str = Depends(usuario_actual)):
    """Envía un aviso de prueba por los canales configurados (no crea una oportunidad)."""
    db.registrar_control(u, "probar_aviso")
    return await run_in_threadpool(notificador.probar)


@app.get("/api/errores", tags=["panel"])
def errores(limite: int = Query(100, le=1000), _u: str = Depends(usuario_actual)):
    return _tabla("SELECT * FROM errores ORDER BY id DESC LIMIT ?", (limite,))


@app.get("/api/controles", tags=["panel"])
def controles(_u: str = Depends(usuario_actual)):
    return _tabla("SELECT * FROM controles ORDER BY id DESC LIMIT 200")


@app.get("/api/cuentas", tags=["panel"])
def cuentas(_u: str = Depends(usuario_actual)):
    return _tabla("SELECT cuenta, modo, simbolo, capital_inicial, efectivo, cantidad, creado, nota FROM carteras ORDER BY creado DESC")


@app.get("/api/reporte", tags=["evaluación"])
def reporte(cuenta: str = CUENTA_LIVE, _u: str = Depends(usuario_actual)):
    return comparar(db, cuenta, cargar_limites(cfg.ruta_riesgo))


@app.get("/api/llm/info", tags=["evaluación"])
def llm_info(_u: str = Depends(usuario_actual)):
    return gateway.info()


# ----------------------------------------------------------------------------- control humano (protegido)
@app.post("/api/control/{accion}", tags=["control"])
async def control(accion: str, u: str = Depends(usuario_actual)):
    if accion in ("iniciar", "pausar", "detener"):     # los controles aplican al activo principal y al laboratorio
        res = getattr(agente, accion)(u)
        for ag in laboratorio.values():
            getattr(ag, accion)(u)
        return res
    if accion == "liquidar":
        return await run_in_threadpool(agente.liquidar, u)
    raise HTTPException(404, "Acción desconocida. Usa iniciar, pausar, detener o liquidar.")


@app.post("/api/ciclo", tags=["control"])
async def ciclo_manual(u: str = Depends(usuario_actual)):
    """Fuerza la revisión de la última vela cerrada (para la demostración). Si ya se procesó, responde 409."""
    db.registrar_control(u, "ciclo_manual")
    return await run_in_threadpool(agente.ciclo, True)


class CambioRiesgo(BaseModel):
    max_exposicion: float = Field(gt=0, le=1)
    perdida_diaria_max: float = Field(gt=0, lt=1)
    antiguedad_max_horas: float = Field(gt=0)
    deslizamiento_bps: float = Field(ge=0)
    costo_por_lado: float = Field(ge=0)
    exigir_coherencia_modelo: bool = False


@app.get("/api/config/riesgo", tags=["configuración"])
def leer_riesgo(_u: str = Depends(usuario_actual)):
    return asdict(cargar_limites(cfg.ruta_riesgo))


@app.put("/api/config/riesgo", tags=["configuración"])
def cambiar_riesgo(datos: CambioRiesgo, u: str = Depends(usuario_actual)):
    if agente.estado()["estado"] == "corriendo":
        raise HTTPException(409, "Pausa o detén el agente antes de cambiar los límites de riesgo.")
    lim = LimitesRiesgo(**datos.model_dump()).validar()
    guardar_limites(lim, cfg.ruta_riesgo)
    db.registrar_control(u, "cambiar_riesgo", str(asdict(lim)))
    return asdict(lim)


class PedidoReplay(BaseModel):
    desde: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    hasta: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    max_ciclos: int = Field(30, ge=1, le=500)
    simbolo: str | None = None
    con_llm: bool = True              # False = replay rápido con la regla del modelo (sin LLM)


@app.post("/api/replay", tags=["evaluación"])
async def replay(p: PedidoReplay, u: str = Depends(usuario_actual)):
    ag = agente_de(p.simbolo)
    if p.con_llm and p.max_ciclos > 200:
        raise HTTPException(422, "Con LLM el máximo es 200 ciclos (~35 s por ciclo). Usa con_llm=false para más.")
    actual = db.leer_estado("replay") or {}
    if actual.get("en_curso"):
        raise HTTPException(409, "Ya hay un replay en curso.")
    db.escribir_estado("replay", {"en_curso": True, "desde": p.desde, "hasta": p.hasta, "inicio": time.time()})

    async def correr():
        try:
            res = await run_in_threadpool(lambda: ag.replay(p.desde, p.hasta, u, p.max_ciclos, con_llm=p.con_llm))
            db.escribir_estado("replay", {"en_curso": False, **res, "desde": p.desde, "hasta": p.hasta})
        except Exception as exc:  # noqa: BLE001
            db.registrar_error("replay", enmascarar(str(exc), SECRETOS), "Replay detenido")
            db.escribir_estado("replay", {"en_curso": False, "error": str(exc)})

    asyncio.create_task(correr())
    return {"aceptado": True, "mensaje": "Replay en curso; los resultados se guardan en una cuenta 'replay-…' separada."}


# ----------------------------------------------------------------------------- gateway privado del LLM
class PedidoChat(BaseModel):
    messages: list[dict]
    format: dict | str | None = None


@app.post("/llm/v1/chat", tags=["gateway LLM"])
async def llm_chat(p: PedidoChat, x_api_key: str | None = Header(None)):
    """Acceso controlado a Ollama local. Sin X-API-Key válida → 401."""
    try:
        resp, latencia = await run_in_threadpool(gateway.chat, x_api_key, p.messages, None, p.format)
    except ErrorAutenticacion:
        db.registrar_error("clave_incorrecta", "Llamada al gateway LLM con API key ausente o incorrecta", "Acceso rechazado (401)")
        raise
    return {"respuesta": resp.get("message"), "modelo": resp.get("model"), "latencia_s": round(latencia, 3)}


# ----------------------------------------------------------------------------- panel (frontend compilado)
# VigiaCripto.bat compila el panel (npm run build) y el backend lo sirve en http://localhost:8000: un solo servidor.
PANEL = cfg.ruta_modelos.parent.parent / "frontend" / "dist"
if PANEL.is_dir():
    app.mount("/", StaticFiles(directory=str(PANEL), html=True), name="panel")
