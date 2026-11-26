"""Cliente de datos PÚBLICOS de MEXC (spot v3). No usa claves y NO puede enviar órdenes.

Endpoints usados (sin autenticación):
  GET /api/v3/klines        velas
  GET /api/v3/ticker/price  último precio (referencia para ejecutar en Paper)
  GET /api/v3/exchangeInfo  reglas del par: precisión y tamaño mínimo
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass

import requests

from .errores import ErrorDatoAtrasado, ErrorDatosMercado

BASE = "https://api.mexc.com"
MS_HORA = 3_600_000
MS_DIA = 86_400_000
LIMITE_VELAS = 500        # MEXC devuelve como máximo 500 velas por solicitud


@dataclass
class ReglasPar:
    simbolo: str
    paso_cantidad: float        # incremento mínimo de la cantidad del activo base
    decimales_cantidad: int
    minimo_notional: float      # monto mínimo por orden en la moneda cotizada
    estado: str = "1"

    def redondear_cantidad(self, cantidad: float) -> float:
        """Redondea HACIA ABAJO al paso permitido (nunca se compra más de lo pagable)."""
        pasos = math.floor(cantidad / self.paso_cantidad + 1e-9)
        return round(pasos * self.paso_cantidad, self.decimales_cantidad)


class ClienteMexc:
    def __init__(self, reintentos: int = 3, espera_base_s: float = 1.0, timeout_s: float = 10.0,
                 sesion: requests.Session | None = None, dormir=time.sleep, reloj=time.time):
        self.reintentos, self.espera, self.timeout = reintentos, espera_base_s, timeout_s
        self.sesion = sesion or requests.Session()
        self.dormir, self.reloj = dormir, reloj

    # Bloqueo explícito: este proyecto nunca envía órdenes reales.
    def enviar_orden(self, *_, **__):
        raise PermissionError("Órdenes reales deshabilitadas: el agente solo ejecuta en el simulador Paper.")

    def _get(self, ruta: str, params: dict | None = None):
        ultimo = "sin intentos"
        for intento in range(1, self.reintentos + 1):
            try:
                r = self.sesion.get(BASE + ruta, params=params, timeout=self.timeout)
            except (requests.Timeout, requests.ConnectionError) as exc:
                ultimo = f"sin respuesta ({type(exc).__name__})"
            else:
                if r.status_code == 200:
                    datos = r.json()
                    if isinstance(datos, dict) and "code" in datos and "msg" in datos and ruta != "/api/v3/exchangeInfo":
                        raise ErrorDatosMercado(f"MEXC devolvió un error en {ruta}: {datos}")
                    return datos
                if r.status_code == 429:
                    ultimo = "límite de solicitudes (HTTP 429)"
                elif r.status_code >= 500:
                    ultimo = f"error del servidor (HTTP {r.status_code})"
                else:
                    raise ErrorDatosMercado(f"MEXC respondió HTTP {r.status_code} en {ruta}: {r.text[:200]}")
            if intento < self.reintentos:
                self.dormir(self.espera * 2 ** (intento - 1))        # espera creciente: 1, 2, 4 s…
        raise ErrorDatosMercado(f"MEXC {ruta}: {ultimo} tras {self.reintentos} intentos. Se pausan nuevas decisiones.")

    def velas_cerradas(self, simbolo: str, intervalo: str = "1d", limite: int = 200,
                       inicio_ms: int | None = None, fin_ms: int | None = None) -> list[dict]:
        """Velas ya cerradas, ordenadas y sin duplicados. La vela en curso se descarta."""
        params = {"symbol": simbolo, "interval": intervalo, "limit": min(limite, LIMITE_VELAS)}
        if inicio_ms is not None:
            params["startTime"] = int(inicio_ms)
        if fin_ms is not None:
            params["endTime"] = int(fin_ms)
        crudo = self._get("/api/v3/klines", params)
        if not isinstance(crudo, list) or not crudo:
            raise ErrorDatosMercado(f"MEXC no devolvió velas para {simbolo} {intervalo}.")
        ahora = int(self.reloj() * 1000)
        velas = []
        for f in crudo:
            v = {"open_time": int(f[0]), "open": float(f[1]), "high": float(f[2]), "low": float(f[3]),
                 "close": float(f[4]), "volume": float(f[5]), "close_time": int(f[6])}
            if v["close_time"] >= ahora:
                continue                                   # vela todavía abierta
            if min(v["open"], v["high"], v["low"], v["close"]) <= 0 or not all(map(math.isfinite, [v["open"], v["close"]])):
                raise ErrorDatosMercado(f"Vela con precio no válido en {v['open_time']}.")
            velas.append(v)
        velas.sort(key=lambda v: v["open_time"])
        tiempos = [v["open_time"] for v in velas]
        if len(set(tiempos)) != len(tiempos):
            raise ErrorDatosMercado("MEXC devolvió velas duplicadas.")
        if not velas:
            raise ErrorDatosMercado("No hay velas cerradas en la respuesta.")
        return velas

    def velas_rango(self, simbolo: str, intervalo: str, inicio_ms: int, fin_ms: int) -> list[dict]:
        """Velas cerradas entre dos fechas, paginando desde la última vela recibida (límite de 500 por solicitud)."""
        velas, inicio = {}, int(inicio_ms)
        while inicio < fin_ms:
            fin_bloque = min(inicio + LIMITE_VELAS * MS_DIA - 1, int(fin_ms))
            try:
                bloque = self.velas_cerradas(simbolo, intervalo, LIMITE_VELAS, inicio, fin_bloque)
            except ErrorDatosMercado as exc:
                if "No hay velas" in str(exc) or "no devolvió velas" in str(exc):
                    inicio = fin_bloque + 1
                    continue
                raise
            for v in bloque:
                velas[v["open_time"]] = v
            inicio = max(bloque[-1]["open_time"] + MS_DIA, inicio + MS_DIA)
        orden = [velas[k] for k in sorted(velas)]
        saltos = [(b["open_time"] - a["open_time"]) // MS_DIA - 1 for a, b in zip(orden, orden[1:])]
        if saltos and max(saltos) > 5:
            raise ErrorDatosMercado(f"La serie de MEXC tiene un hueco de {max(saltos)} días; no se usa para el replay.")
        return orden

    def tickers_24h(self, simbolos: list[str]) -> dict[str, dict]:
        """Precio actual y estadística de 24 h de varios pares en UNA solicitud pública (se filtra la lista completa)."""
        crudo = self._get("/api/v3/ticker/24hr")
        quiero = set(simbolos)
        salida = {}
        for t in crudo if isinstance(crudo, list) else []:
            if t.get("symbol") in quiero:
                try:
                    ultimo, apertura = float(t["lastPrice"]), float(t.get("openPrice") or 0)
                    salida[t["symbol"]] = {
                        "precio": ultimo, "apertura": apertura,
                        "cambio_pct": round(100 * (ultimo / apertura - 1), 3) if apertura else None,
                        "alto": float(t.get("highPrice") or 0), "bajo": float(t.get("lowPrice") or 0),
                        "volumen_usdt": float(t.get("quoteVolume") or 0)}
                except (KeyError, TypeError, ValueError):
                    continue
        return salida

    def precio_actual(self, simbolo: str) -> float:
        d = self._get("/api/v3/ticker/price", {"symbol": simbolo})
        precio = float(d["price"])
        if not math.isfinite(precio) or precio <= 0:
            raise ErrorDatosMercado(f"Precio no válido de MEXC: {d}")
        return precio

    def reglas_par(self, simbolo: str) -> ReglasPar:
        d = self._get("/api/v3/exchangeInfo", {"symbol": simbolo})
        try:
            s = next(x for x in d["symbols"] if x["symbol"] == simbolo)
        except (KeyError, StopIteration) as exc:
            raise ErrorDatosMercado(f"{simbolo} no aparece en exchangeInfo de MEXC.") from exc
        paso = float(s.get("baseSizePrecision") or 10 ** -int(s.get("baseAssetPrecision", 6)))
        decimales = max(0, -int(math.floor(math.log10(paso)))) if paso < 1 else 0
        minimo = float(s.get("quoteAmountPrecision") or s.get("quoteAmountPrecisionMarket") or 1.0)
        return ReglasPar(simbolo, paso, decimales, minimo, str(s.get("status", "1")))


def validar_frescura(velas: list[dict], antiguedad_max_horas: float, ahora_ms: int) -> float:
    """Horas desde el cierre de la última vela. Si excede el límite, lanza ErrorDatoAtrasado."""
    edad = (ahora_ms - velas[-1]["close_time"]) / MS_HORA
    if edad > antiguedad_max_horas:
        raise ErrorDatoAtrasado(f"La última vela cerrada tiene {edad:.1f} h; el máximo permitido es "
                                f"{antiguedad_max_horas} h. No se decide con datos viejos.")
    return edad
