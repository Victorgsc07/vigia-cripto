"""Pruebas automatizadas de controles y de los nueve escenarios de error del protocolo (sección 15)."""
from __future__ import annotations

import pytest
import requests

from app.agente import Agente, CUENTA_LIVE
from app.config import LimitesRiesgo, cargar_config
from app.db import BaseDatos
from app.errores import (AgenteNoActivo, ErrorDatoAtrasado, ErrorDatosMercado, ErrorLLMNoDisponible,
                         EventoDuplicado)
from app.llm import validar_propuesta
from app.errores import ErrorRespuestaLLM
from app.mexc import ClienteMexc, ReglasPar
from app import riesgo
from app.reporte import comparar
from app.seguridad import (ErrorAutenticacion, crear_token, hash_password, verificar_api_key, verificar_password,
                           verificar_token)
from conftest import DIA, AHORA_MS, MercadoFalso, ModeloFalso, Respuesta, hacer_velas


def _ordenes(ag):
    return ag.db.consultar("SELECT * FROM ordenes_paper")


def _errores(ag, tipo):
    return ag.db.consultar("SELECT * FROM errores WHERE tipo=?", (tipo,))


# ============================================================================ flujo normal
def test_ciclo_completo_compra_en_paper(armar):
    ag = armar(guion=["COMPRAR"])
    ag.iniciar("tester")
    r = ag.ciclo()
    assert r["accion_final"] == "COMPRAR" and r["aprobada"]
    o = _ordenes(ag)[0]
    assert o["precio_ejecucion"] == pytest.approx(60_100 * 1.0005)          # deslizamiento 5 bps en contra
    assert o["costo"] == 0.0                                                 # costo 0.0 %
    cart = ag.db.cartera(CUENTA_LIVE)
    assert cart["efectivo"] >= 0 and cart["cantidad"] > 0
    assert o["cantidad"] * o["precio_ejecucion"] <= 0.95 * 50_000 + 1e-6     # límite de exposición
    assert round(o["cantidad"], 6) == o["cantidad"]                          # precisión del par


def test_herramientas_de_solo_lectura(armar, cfg):
    cfg.llm_usar_herramientas = True
    llamada = {"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": "consultar_posicion", "arguments": {}}},
        {"function": {"name": "cambiar_limites", "arguments": {"max_exposicion": 5}}}]}
    ag = armar(guion=[llamada, {"role": "assistant", "content": ""}, "MANTENER"])
    ag.iniciar("tester")
    r = ag.ciclo()
    assert "consultar_posicion" in r["justificacion"]
    respuestas = [m for m in ag.sesion_llm.llamadas[1]["messages"] if m["role"] == "tool"]
    assert any("Herramienta no permitida" in m["content"] for m in respuestas)
    assert ag.cargar_limites().max_exposicion == 0.95                        # el LLM no pudo cambiar nada


def test_validacion_de_propuesta():
    ok = '{"accion":"comprar","simbolo":"BTCUSDT","fecha_vela":"2026-11-23","justificacion":"x"}'
    assert validar_propuesta(ok, "BTCUSDT", "2026-11-23").accion == "COMPRAR"
    for malo in ['{"accion":"APALANCAR","simbolo":"BTCUSDT","fecha_vela":"2026-11-23","justificacion":"x"}',
                 '{"accion":"COMPRAR","simbolo":"ETHUSDT","fecha_vela":"2026-11-23","justificacion":"x"}',
                 '{"accion":"COMPRAR","simbolo":"BTCUSDT","fecha_vela":"2026-11-20","justificacion":"x"}',
                 '{"accion":"COMPRAR","simbolo":"BTCUSDT"}', '[1,2]', 'Compra ya!']:
        with pytest.raises(ErrorRespuestaLLM):
            validar_propuesta(malo, "BTCUSDT", "2026-11-23")


# ============================================================================ 9 escenarios de error
def test_E1_api_sin_respuesta_y_limite_de_solicitudes(armar):
    esperas = []

    class SesionCaida:
        def __init__(self, respuestas):
            self.respuestas = respuestas

        def get(self, *a, **k):
            r = self.respuestas.pop(0)
            if isinstance(r, Exception):
                raise r
            return r

    cli = ClienteMexc(reintentos=3, espera_base_s=1, sesion=SesionCaida([requests.Timeout(), Respuesta(429), Respuesta(429)]),
                      dormir=esperas.append)
    with pytest.raises(ErrorDatosMercado, match="429"):
        cli.precio_actual("BTCUSDT")
    assert esperas == [1, 2]                                                 # reintentos limitados, espera creciente
    cli2 = ClienteMexc(reintentos=3, espera_base_s=1, dormir=esperas.append,
                       sesion=SesionCaida([Respuesta(429), Respuesta(200, {"price": "61000.5"})]))
    assert cli2.precio_actual("BTCUSDT") == 61000.5

    m = MercadoFalso()
    m.falla = ErrorDatosMercado("MEXC sin respuesta tras 3 intentos")
    ag = armar(mercado=m)
    ag.iniciar("tester")
    with pytest.raises(ErrorDatosMercado):
        ag.ciclo()
    assert ag.estado()["estado"] == "pausado" and _errores(ag, "api_mercado") and not _ordenes(ag)


def test_E2_dato_atrasado(armar):
    ag = armar(mercado=MercadoFalso(hacer_velas(fin_ms=AHORA_MS - 3 * DIA)))
    ag.iniciar("tester")
    with pytest.raises(ErrorDatoAtrasado):
        ag.ciclo()
    assert ag.estado()["estado"] == "pausado" and _errores(ag, "dato_atrasado") and not _ordenes(ag)


def test_E3_ollama_detenido(armar):
    ag = armar(caida=True)
    ag.iniciar("tester")
    with pytest.raises(ErrorLLMNoDisponible):
        ag.ciclo()
    assert ag.estado()["estado"] == "pausado" and _errores(ag, "ollama_no_disponible") and not _ordenes(ag)
    assert len(ag.sesion_llm.llamadas) == 2                                  # reintento limitado
    assert ag.db.consultar("SELECT COUNT(*) n FROM velas_procesadas")[0]["n"] == 0   # se podrá reintentar


def test_E4_json_invalido(armar):
    ag = armar(guion=["Te recomiendo comprar", '{"accion": "COMPRAR"'])
    ag.iniciar("tester")
    r = ag.ciclo()
    assert r["accion_llm"] == "INVALIDA" and r["accion_final"] == "MANTENER" and not r["aprobada"]
    assert _errores(ag, "json_invalido") and not _ordenes(ag)
    assert ag.estado()["estado"] == "corriendo"


def test_E5_clave_incorrecta():
    with pytest.raises(ErrorAutenticacion):
        verificar_api_key(None, "secreta")
    with pytest.raises(ErrorAutenticacion):
        verificar_api_key("otra", "secreta")
    verificar_api_key("secreta", "secreta")
    h = hash_password("contraseña-larga-1")
    assert verificar_password("contraseña-larga-1", h) and not verificar_password("x", h)
    t = crear_token("admin", "s" * 40, 10)
    assert verificar_token(t, "s" * 40) == "admin"
    with pytest.raises(ErrorAutenticacion):
        verificar_token(t[:-2] + "xx", "s" * 40)                            # firma alterada
    with pytest.raises(ErrorAutenticacion):
        verificar_token(crear_token("admin", "s" * 40, 1, ahora=0), "s" * 40)  # expirado


def test_E5b_gateway_rechaza_clave(armar):
    ag = armar()
    with pytest.raises(ErrorAutenticacion):
        ag.asesor.gw.chat("clave-mala", [{"role": "user", "content": "hola"}])
    assert ag.sesion_llm.llamadas == []                                      # nunca llegó a Ollama


def test_E6_saldo_insuficiente(armar):
    ag = armar(guion=["COMPRAR"])
    ag.db.ejecutar("UPDATE carteras SET efectivo=3 WHERE cuenta='live'")    # menos que el mínimo del par (5 USDT)
    ag.iniciar("tester")
    r = ag.ciclo()
    assert not r["aprobada"] and "Saldo insuficiente" in r["motivos"][0] and not _ordenes(ag)
    with pytest.raises(riesgo.SaldoInsuficiente):
        riesgo.ejecutar_paper({"efectivo": 100, "cantidad": 0}, riesgo.Veredicto(True, "COMPRAR", 1.0, 60_000), 0.0)


def test_E7_evento_duplicado(armar):
    ag = armar(guion=["COMPRAR", "COMPRAR"])
    ag.iniciar("tester")
    ag.ciclo()
    assert ag.ciclo() == {"resultado": "sin_vela_nueva", "fecha_vela": ag.db.consultar("SELECT fecha_vela FROM decisiones")[0]["fecha_vela"]}
    with pytest.raises(EventoDuplicado):
        ag.ciclo(manual=True)
    assert len(_ordenes(ag)) == 1 and len(ag.db.consultar("SELECT * FROM decisiones")) == 1


def test_E8_reinicio_del_backend_sin_duplicar(armar, cfg):
    ag = armar(guion=["COMPRAR"])
    ag.iniciar("tester")
    ag.ciclo()
    cartera_antes = ag.db.cartera(CUENTA_LIVE)
    # "reinicio": nueva conexión y nuevo agente sobre el mismo archivo SQLite
    ag2 = armar(guion=["COMPRAR"], db=BaseDatos(cfg.ruta_db))
    assert ag2.estado()["estado"] == "corriendo"
    assert ag2.db.cartera(CUENTA_LIVE)["cantidad"] == cartera_antes["cantidad"]
    assert ag2.ciclo()["resultado"] == "sin_vela_nueva"
    assert len(_ordenes(ag2)) == 1


def test_E9_boton_detener(armar):
    ag = armar(guion=["COMPRAR", "VENDER"])
    ag.iniciar("tester")
    ag.ciclo()
    ag.detener("tester")
    ag.mercado.velas = hacer_velas(fin_ms=AHORA_MS + DIA)                    # llega una vela nueva
    with pytest.raises(AgenteNoActivo):
        ag.ciclo(manual=True)
    assert len(_ordenes(ag)) == 1                                            # no se operó
    assert ag.db.cartera(CUENTA_LIVE)["cantidad"] > 0                         # detener NO liquida
    assert ag.liquidar("tester")["resultado"] == "liquidada"                 # liquidar es una acción explícita
    assert ag.db.cartera(CUENTA_LIVE)["cantidad"] == 0


# ============================================================================ controles de riesgo
def test_perdida_diaria_bloquea(armar):
    ag = armar(guion=["COMPRAR"])
    ag.iniciar("tester")
    ag.db.ejecutar("UPDATE carteras SET cantidad=0.8, efectivo=2000, dia=?, patrimonio_inicio_dia=60000 WHERE cuenta='live'",
                   ("2026-11-17",))
    ag.mercado.precio = 40_000                                                # caída fuerte
    ag.reloj = lambda: AHORA_MS / 1000
    ag.db.ejecutar("UPDATE carteras SET dia=? WHERE cuenta='live'", (__import__('app.agente', fromlist=['x']).fecha_utc(AHORA_MS),))
    r = ag.ciclo()
    assert not r["aprobada"] and "Pérdida diaria" in r["motivos"][0]
    assert ag.estado()["estado"] == "bloqueado"


def test_sin_cortos_ni_apalancamiento():
    reglas = ReglasPar("BTCUSDT", 0.000001, 6, 5.0)
    lim = LimitesRiesgo()
    v = riesgo.evaluar("VENDER", {"efectivo": 50_000, "cantidad": 0}, 60_000, reglas, lim, "corriendo")
    assert not v.aprobada and "corto" in v.motivos[0]
    v = riesgo.evaluar("COMPRAR", {"efectivo": 10, "cantidad": 0.5}, 60_000, reglas, lim, "corriendo")
    assert not v.aprobada and "apalancamiento" in v.motivos[0]
    with pytest.raises(ValueError):
        LimitesRiesgo(max_exposicion=2.0).validar()


def test_ordenes_reales_bloqueadas(monkeypatch, tmp_path):
    with pytest.raises(PermissionError):
        ClienteMexc().enviar_orden("BTCUSDT", "BUY", 1)
    monkeypatch.setenv("ORDENES_REALES", "true")
    with pytest.raises(RuntimeError, match="Paper"):
        cargar_config(tmp_path / "no-existe.env")


def test_replay_separado_y_reporte(armar):
    velas = hacer_velas(n=140)
    ag = armar(guion=["COMPRAR", "MANTENER", "VENDER", "MANTENER", "COMPRAR"] + ["MANTENER"] * 10,
               mercado=MercadoFalso(velas))
    from app.agente import fecha_utc
    res = ag.replay(fecha_utc(velas[100]["open_time"]), fecha_utc(velas[110]["open_time"]), "tester", velas=velas)
    assert res["ciclos"] == 11 and res["cuenta"].startswith("replay-")
    assert not ag.db.consultar("SELECT * FROM decisiones WHERE cuenta='live'")
    rep = comparar(ag.db, res["cuenta"], LimitesRiesgo())
    assert set(rep["estrategias"]) == {"Agente con LLM", "Modelo sin LLM", "Comprar y mantener"}
    assert rep["estrategias"]["Agente con LLM"]["operaciones_cerradas"] == 1
    o = ag.db.consultar("SELECT * FROM ordenes_paper WHERE cuenta=? ORDER BY id", (res["cuenta"],))[0]
    assert o["precio_referencia"] == velas[101]["open"]                       # señal de t → apertura de t+1


def test_paginacion_mexc_limite_500():
    """MEXC recorta a 500 velas: velas_rango debe paginar sin saltarse días."""
    import time as _t
    inicio = 1_514_764_800_000                      # 2018-01-01
    ahora = int(_t.time() * 1000)
    todas = list(range(inicio, ahora - DIA, DIA))

    class Sesion:
        def get(self, url, params=None, timeout=None):
            sel = [t for t in todas if params.get("startTime", 0) <= t <= params.get("endTime", ahora)][:500]
            return Respuesta(200, [[t, "1", "1.1", "0.9", "1", "5", t + DIA - 1, "5"] for t in sel])

    cli = ClienteMexc(sesion=Sesion(), dormir=lambda s: None)
    velas = cli.velas_rango("BTCUSDT", "1d", inicio, ahora)
    assert len(velas) == len([t for t in todas if t + DIA - 1 < ahora])
    assert all(b["open_time"] - a["open_time"] == DIA for a, b in zip(velas, velas[1:]))


def test_pnl_operaciones_realizado_y_no_realizado(armar):
    from app.pnl import calcular_pnl
    ag = armar(guion=["COMPRAR", "VENDER", "COMPRAR"])
    ag.iniciar("tester")
    ag.ciclo()                                                               # compra a 60,100 (+5 bps)
    for k in (1, 2):                                                         # día 2 vende, día 3 vuelve a comprar
        ag.mercado.velas = hacer_velas(fin_ms=AHORA_MS + k * DIA)
        ag.mercado.precio = 61_000.0 if k == 1 else 60_500.0
        ag.reloj = lambda k=k: (AHORA_MS + k * DIA) / 1000
        ag.ciclo()
    p = calcular_pnl(ag.db, CUENTA_LIVE, precio_actual=62_000.0)
    op = p["operaciones"][0]
    assert p["operaciones_cerradas"] == 1 and op["pnl"] > 0 and p["win_rate_pct"] == 100.0
    assert p["posicion_abierta"]["pnl"] > 0                                  # comprada a ~60,530, vale 62,000
    assert p["pnl_total"] == pytest.approx(p["pnl_realizado"] + p["pnl_no_realizado"], abs=0.05)


def test_laboratorio_cuentas_separadas_y_replay_solo_modelo(armar, cfg):
    import dataclasses
    principal = armar(guion=["MANTENER"])
    cfg_eth = dataclasses.replace(cfg, simbolo="ETHUSDT")
    lab = Agente(cfg_eth, principal.db, MercadoFalso(precio=3_000.0), ModeloFalso(), principal.asesor,
                 principal.cargar_limites, reloj=lambda: AHORA_MS / 1000, cuenta="lab-ETHUSDT")
    lab.iniciar("tester")
    assert principal.estado()["estado"] == "detenido" and lab.estado()["estado"] == "corriendo"   # estados separados
    r = lab.ciclo()
    assert r["cuenta"] == "lab-ETHUSDT" and principal.db.cartera("lab-ETHUSDT")["simbolo"] == "ETHUSDT"
    assert principal.db.leer_estado("ultimo_ciclo:lab-ETHUSDT")["fecha_vela"] == r["fecha_vela"]
    assert principal.db.leer_estado("ultimo_ciclo") is None                                     # no pisa al principal
    llamadas = len(principal.sesion_llm.llamadas)
    rep = lab.replay("2026-01-01", "2030-01-01", "tester", max_ciclos=40, velas=hacer_velas(n=110), con_llm=False)
    assert rep["ciclos"] == 40 and rep["cuenta"].startswith("replay-ETHUSDT-modelo-")
    assert len(principal.sesion_llm.llamadas) == llamadas                                       # sin LLM
    dec = principal.db.consultar("SELECT justificacion FROM decisiones WHERE cuenta=?", (rep["cuenta"],))
    assert all(d["justificacion"].startswith("Regla del modelo") for d in dec)


def test_precios_en_vivo_filtra_la_lista_de_mexc():
    class Sesion:
        def get(self, url, params=None, timeout=None):
            assert url.endswith("/api/v3/ticker/24hr")
            return Respuesta(200, [
                {"symbol": "BTCUSDT", "lastPrice": "61000", "openPrice": "60000", "highPrice": "61500",
                 "lowPrice": "59000", "quoteVolume": "1000000"},
                {"symbol": "ETHUSDT", "lastPrice": "3000", "openPrice": "3100", "highPrice": "3150",
                 "lowPrice": "2950", "quoteVolume": "500000"},
                {"symbol": "OTROUSDT", "lastPrice": "1", "openPrice": "1"}])
    t = ClienteMexc(sesion=Sesion()).tickers_24h(["BTCUSDT", "ETHUSDT"])
    assert set(t) == {"BTCUSDT", "ETHUSDT"}
    assert t["BTCUSDT"]["cambio_pct"] == pytest.approx(1.667, abs=1e-3) and t["ETHUSDT"]["cambio_pct"] < 0

