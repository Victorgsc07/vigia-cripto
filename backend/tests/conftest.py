"""Dobles de prueba: MEXC, modelo y Ollama simulados, sin red."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agente import Agente  # noqa: E402
from app.config import Config, LimitesRiesgo  # noqa: E402
from app.db import BaseDatos  # noqa: E402
from app.errores import ErrorDatosMercado  # noqa: E402
from app.llm import AsesorLLM, GatewayLLM  # noqa: E402
from app.mexc import ReglasPar  # noqa: E402

DIA = 86_400_000
AHORA_MS = 1_795_000_000_000 - (1_795_000_000_000 % DIA) + 2 * 3_600_000   # 02:00 UTC de un día


def hacer_velas(n=120, fin_ms=AHORA_MS, precio=60_000.0):
    """n velas diarias cerradas; la última cerró hace ~2 h."""
    inicio_ultima = fin_ms - (fin_ms % DIA) - DIA
    velas = []
    for i in range(n):
        ot = inicio_ultima - (n - 1 - i) * DIA
        p = precio * (1 + 0.01 * math.sin(i / 5))
        velas.append({"open_time": ot, "open": p * 0.999, "high": p * 1.01, "low": p * 0.99, "close": p,
                      "volume": 100.0, "close_time": ot + DIA - 1})
    return velas


class MercadoFalso:
    def __init__(self, velas=None, precio=60_100.0):
        self.velas = velas or hacer_velas()
        self.precio = precio
        self.falla: Exception | None = None

    def velas_cerradas(self, simbolo, intervalo="1d", limite=200, inicio_ms=None, fin_ms=None):
        if self.falla:
            raise self.falla
        return list(self.velas)

    def velas_rango(self, simbolo, intervalo, inicio_ms, fin_ms):
        return [v for v in self.velas if inicio_ms <= v["open_time"] <= fin_ms]

    def precio_actual(self, simbolo):
        if self.falla:
            raise self.falla
        return self.precio

    def reglas_par(self, simbolo):
        return ReglasPar(simbolo, 0.000001, 6, 5.0)


class ModeloFalso:
    version = "BTCUSDT-PRUEBA"

    def __init__(self, pronostico=0.004, senal="COMPRAR"):
        self.pronostico, self.senal = pronostico, senal

    def predecir(self, velas):
        from app.agente import fecha_utc
        return {"pronostico": self.pronostico, "senal_modelo": self.senal, "cierre": velas[-1]["close"],
                "fecha_vela": fecha_utc(velas[-1]["open_time"]), "version_modelo": self.version, "delta": 0.001,
                "filtro_sma20": False, "indicadores": {"sma20": 59_000.0, "dist_sma20": 0.01, "vol20": 0.02,
                                                       "rsi14": 55.0, "macd_rel": 0.001, "bollinger_pctb": 0.6,
                                                       "atr14_rel": 0.03}}


class Respuesta:
    def __init__(self, status=200, datos=None, texto=""):
        self.status_code, self._datos, self.text = status, datos, texto

    def json(self):
        return self._datos


class SesionOllamaFalsa:
    """Simula /api/chat. `guion` es una lista de acciones o de textos; cada llamada consume uno."""

    def __init__(self, guion=None, caida=False):
        self.guion = list(guion or [])
        self.caida = caida
        self.llamadas = []

    def post(self, url, json=None, timeout=None):  # noqa: A002
        self.llamadas.append(json)
        if self.caida:
            raise requests.ConnectionError("conexión rechazada")
        contexto = next((m["content"] for m in json["messages"] if m["role"] == "user" and "JSON" in m["content"]), "")
        paso = self.guion.pop(0) if self.guion else "MANTENER"
        if isinstance(paso, dict):                      # mensaje completo (p. ej. con tool_calls)
            return Respuesta(200, {"model": "falso", "message": paso})
        if paso in ("COMPRAR", "VENDER", "MANTENER"):
            datos = _json_ctx(contexto)
            contenido = _dump({"accion": paso, "simbolo": datos["simbolo"], "fecha_vela": datos["fecha_vela"],
                               "justificacion": f"Pronóstico {datos['pronostico_rendimiento_siguiente']}"})
        else:
            contenido = paso                            # texto arbitrario (JSON inválido)
        return Respuesta(200, {"model": "falso", "message": {"role": "assistant", "content": contenido}})

    def get(self, url, timeout=None):
        if self.caida:
            raise requests.ConnectionError("conexión rechazada")
        if url.endswith("/api/version"):
            return Respuesta(200, {"version": "0.12.0"})
        return Respuesta(200, {"models": [{"name": "llama3.2:3b", "size": 2_000_000_000, "digest": "abc",
                                           "details": {"parameter_size": "3.2B", "quantization_level": "Q4_K_M"}}]})


def _json_ctx(texto):
    return json.loads(texto.split("\n", 1)[1])


def _dump(o):
    return json.dumps(o, ensure_ascii=False)


@pytest.fixture
def cfg(tmp_path):
    return Config(llm_api_key="clave-secreta-prueba", admin_password_hash="x", secreto_sesion="s" * 40,
                  ruta_db=tmp_path / "t.db", ruta_riesgo=tmp_path / "riesgo.json", llm_usar_herramientas=False,
                  reintentos=2, espera_base_s=0.0)


@pytest.fixture
def armar(cfg):
    """Devuelve una función que construye un agente con dobles configurables."""
    def _armar(guion=None, caida=False, mercado=None, modelo=None, limites=None, db=None):
        sesion = SesionOllamaFalsa(guion, caida)
        gw = GatewayLLM("http://127.0.0.1:11434", "llama3.2:3b", cfg.llm_api_key, sesion=sesion)
        asesor = AsesorLLM(gw, cfg.llm_api_key, cfg.llm_usar_herramientas, reintentos=2, espera_base_s=0, dormir=lambda s: None)
        lim = limites or LimitesRiesgo()
        ag = Agente(cfg, db or BaseDatos(cfg.ruta_db), mercado or MercadoFalso(), modelo or ModeloFalso(), asesor,
                    lambda: lim, reloj=lambda: AHORA_MS / 1000)
        ag.sesion_llm = sesion
        return ag
    return _armar


__all__ = ["ErrorDatosMercado", "MercadoFalso", "ModeloFalso", "SesionOllamaFalsa", "Respuesta", "hacer_velas", "AHORA_MS", "DIA"]
