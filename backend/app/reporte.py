"""Comparación con el mismo periodo, precios y costos:
  1. Agente con LLM (lo que realmente se ejecutó en la cuenta).
  2. Estrategia del modelo sin LLM (señal del modelo guardada en cada decisión).
  3. Comprar y mantener.
Todas se valoran y ejecutan al mismo `precio_referencia` registrado en cada ciclo, con el mismo
deslizamiento y costo, y respetando la exposición máxima.
"""
from __future__ import annotations

from .config import LimitesRiesgo
from .db import BaseDatos
from .riesgo import precio_con_deslizamiento


def _max_drawdown(serie: list[float]) -> float:
    pico, peor = float("-inf"), 0.0
    for v in serie:
        pico = max(pico, v)
        peor = min(peor, v / pico - 1)
    return 100 * peor


def _simular(senales: list[str], precios: list[float], capital: float, lim: LimitesRiesgo) -> dict:
    efectivo, cantidad, entrada, ops, serie = capital, 0.0, 0.0, [], []
    for s, p in zip(senales, precios):
        if s == "COMPRAR" and cantidad == 0:
            pe = precio_con_deslizamiento(p, "COMPRAR", lim.deslizamiento_bps)
            cantidad = min(efectivo, lim.max_exposicion * efectivo) / (pe * (1 + lim.costo_por_lado))
            entrada = cantidad * pe * (1 + lim.costo_por_lado)
            efectivo -= entrada
        elif s in ("EFECTIVO", "VENDER") and cantidad > 0:
            pv = precio_con_deslizamiento(p, "VENDER", lim.deslizamiento_bps)
            neto = cantidad * pv * (1 - lim.costo_por_lado)
            ops.append(neto - entrada)
            efectivo, cantidad = efectivo + neto, 0.0
        serie.append(efectivo + cantidad * p)
    return _resumen(serie, ops, capital)


def _resumen(serie: list[float], ops: list[float], capital: float) -> dict:
    final = serie[-1] if serie else capital
    return {"patrimonio_final": round(final, 2), "rendimiento_neto_%": round(100 * (final / capital - 1), 3),
            "max_drawdown_%": round(_max_drawdown([capital] + serie), 3), "operaciones_cerradas": len(ops),
            "win_rate_%": round(100 * sum(o > 0 for o in ops) / len(ops), 2) if ops else None}


def comparar(db: BaseDatos, cuenta: str, lim: LimitesRiesgo) -> dict:
    cart = db.cartera(cuenta)
    capital = cart["capital_inicial"]
    dec = db.consultar("SELECT * FROM decisiones WHERE cuenta=? ORDER BY open_time", (cuenta,))
    if not dec:
        return {"cuenta": cuenta, "ciclos": 0, "mensaje": "Todavía no hay decisiones en esta cuenta."}
    precios = [d["precio_referencia"] for d in dec]
    pat = [p["patrimonio"] for p in db.consultar("SELECT patrimonio FROM patrimonio WHERE cuenta=? ORDER BY id", (cuenta,))]
    ordenes = db.consultar("SELECT lado, efectivo_despues, cantidad, precio_ejecucion FROM ordenes_paper WHERE cuenta=? ORDER BY id", (cuenta,))
    ops, compra = [], None
    for o in ordenes:
        if o["lado"] == "COMPRAR":
            compra = o["cantidad"] * o["precio_ejecucion"]
        elif o["lado"].startswith("VENDER") and compra is not None:
            ops.append(o["cantidad"] * o["precio_ejecucion"] - compra)
            compra = None
    agente = _resumen(pat, ops, capital)
    latencias = [d["latencia_llm_s"] for d in dec if d["latencia_llm_s"] is not None]
    agente.update({"latencia_media_llm_s": round(sum(latencias) / len(latencias), 2) if latencias else None,
                   "acciones_rechazadas": sum(1 for d in dec if not d["aprobada"]),
                   "json_invalidos": sum(1 for d in dec if d["accion_llm"] == "INVALIDA")})
    sin_llm = _simular([d["senal_modelo"] for d in dec], precios, capital, lim)
    byh = _simular(["COMPRAR"] * len(dec), precios, capital, lim)
    return {"cuenta": cuenta, "modo": cart["modo"], "ciclos": len(dec), "desde": dec[0]["fecha_vela"],
            "hasta": dec[-1]["fecha_vela"], "costo_por_lado": lim.costo_por_lado,
            "deslizamiento_bps": lim.deslizamiento_bps,
            "estrategias": {"Agente con LLM": agente, "Modelo sin LLM": sin_llm, "Comprar y mantener": byh},
            "nota": "Mismos precios de referencia, costos y deslizamiento. El replay es histórico y se reporta aparte del modo en vivo."}
