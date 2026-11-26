"""Operaciones y PnL de una cuenta (en vivo o replay) a partir de las órdenes Paper.

Una operación = una compra seguida de su venta (el simulador entra y sale con toda la posición).
  PnL realizado     = Σ (venta neta − compra con costo) de las operaciones cerradas.
  PnL no realizado  = cantidad abierta × (precio de valoración − precio de entrada con costo).
  PnL total         = patrimonio actual − capital inicial = realizado + no realizado.
"""
from __future__ import annotations

from .db import BaseDatos


def calcular_pnl(db: BaseDatos, cuenta: str, precio_actual: float | None = None) -> dict:
    cart = db.cartera(cuenta)
    capital = float(cart["capital_inicial"])
    ordenes = db.consultar("SELECT * FROM ordenes_paper WHERE cuenta=? ORDER BY id", (cuenta,))
    ultimo = db.consultar("SELECT fecha, precio FROM patrimonio WHERE cuenta=? ORDER BY id DESC LIMIT 1", (cuenta,))
    precio = float(precio_actual or (ultimo[0]["precio"] if ultimo else 0.0))

    operaciones, abierta, costos = [], None, 0.0
    for o in ordenes:
        costos += float(o["costo"])
        bruto = o["cantidad"] * o["precio_ejecucion"]
        if o["lado"] == "COMPRAR":
            abierta = {"entrada": o["fecha_ejecucion"], "precio_entrada": o["precio_ejecucion"],
                       "cantidad": o["cantidad"], "invertido": bruto + o["costo"]}
        elif o["lado"].startswith("VENDER") and abierta:
            recibido = bruto - o["costo"]
            pnl = recibido - abierta["invertido"]
            operaciones.append({
                "n": len(operaciones) + 1, "entrada": abierta["entrada"][:10], "salida": o["fecha_ejecucion"][:10],
                "precio_entrada": round(abierta["precio_entrada"], 2), "precio_salida": round(o["precio_ejecucion"], 2),
                "cantidad": abierta["cantidad"], "invertido": round(abierta["invertido"], 2),
                "recibido": round(recibido, 2), "pnl": round(pnl, 2),
                "pnl_pct": round(100 * pnl / abierta["invertido"], 3), "manual": o["lado"] != "VENDER"})
            abierta = None

    realizado = sum(op["pnl"] for op in operaciones)
    no_realizado, posicion = 0.0, None
    if abierta and cart["cantidad"] > 0:
        valor = cart["cantidad"] * precio
        no_realizado = valor - abierta["invertido"]
        posicion = {"entrada": abierta["entrada"][:10], "precio_entrada": round(abierta["precio_entrada"], 2),
                    "cantidad": cart["cantidad"], "precio_actual": round(precio, 2), "valor": round(valor, 2),
                    "pnl": round(no_realizado, 2), "pnl_pct": round(100 * no_realizado / abierta["invertido"], 3)}
    patrimonio = cart["efectivo"] + cart["cantidad"] * precio
    ganadoras = [op for op in operaciones if op["pnl"] > 0]
    return {
        "cuenta": cuenta, "modo": cart["modo"], "capital_inicial": capital, "patrimonio": round(patrimonio, 2),
        "pnl_total": round(patrimonio - capital, 2), "pnl_total_pct": round(100 * (patrimonio / capital - 1), 3),
        "pnl_realizado": round(realizado, 2), "pnl_no_realizado": round(no_realizado, 2),
        "costos_totales": round(costos, 2), "operaciones_cerradas": len(operaciones),
        "ganadoras": len(ganadoras), "perdedoras": len(operaciones) - len(ganadoras),
        "win_rate_pct": round(100 * len(ganadoras) / len(operaciones), 1) if operaciones else None,
        "mejor": max((op["pnl"] for op in operaciones), default=None),
        "peor": min((op["pnl"] for op in operaciones), default=None),
        "precio_valoracion": round(precio, 2), "posicion_abierta": posicion,
        "operaciones": list(reversed(operaciones)),
    }
