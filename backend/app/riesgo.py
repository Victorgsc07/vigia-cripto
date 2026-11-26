"""Motor de riesgo determinista y simulador Paper.

La propuesta del LLM NUNCA sustituye estas reglas: solo puede ser aprobada, ajustada en tamaño
(a la baja) o rechazada. Ninguna regla depende del texto del LLM.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .config import LimitesRiesgo
from .mexc import ReglasPar


@dataclass
class Veredicto:
    aprobada: bool
    accion_final: str                 # COMPRAR | VENDER | MANTENER
    cantidad: float = 0.0
    precio_ejecucion: float = 0.0
    motivos: list[str] = field(default_factory=list)
    bloquear: bool = False            # True → límite alcanzado: bloquear nuevas órdenes


def precio_con_deslizamiento(precio_ref: float, lado: str, bps: float) -> float:
    """Supuesto: el precio se mueve `bps` puntos básicos en contra de la orden."""
    f = bps / 10_000
    return precio_ref * (1 + f) if lado == "COMPRAR" else precio_ref * (1 - f)


def evaluar(accion: str, cartera: dict, precio_ref: float, reglas: ReglasPar, lim: LimitesRiesgo,
            estado_agente: str, senal_modelo: str | None = None) -> Veredicto:
    efectivo, cantidad = float(cartera["efectivo"]), float(cartera["cantidad"])
    patrimonio = efectivo + cantidad * precio_ref
    rechazo = lambda *m, b=False: Veredicto(False, "MANTENER", motivos=list(m), bloquear=b)  # noqa: E731

    if estado_agente != "corriendo":
        return rechazo(f"Agente en estado '{estado_agente}': no se aceptan órdenes nuevas.")
    inicio = cartera.get("patrimonio_inicio_dia")
    if inicio and patrimonio / float(inicio) - 1 <= -lim.perdida_diaria_max:
        return rechazo(f"Pérdida diaria {100 * (patrimonio / float(inicio) - 1):.2f} % alcanzó el límite "
                       f"de -{100 * lim.perdida_diaria_max:.1f} %. Órdenes bloqueadas.", b=True)
    if accion == "MANTENER":
        return Veredicto(True, "MANTENER", motivos=["Sin orden: se conserva la posición actual."])

    if accion == "COMPRAR":
        if cantidad > 0:
            return rechazo("Ya existe una posición abierta: no se permite aumentarla (sin apalancamiento).")
        if lim.exigir_coherencia_modelo and senal_modelo != "COMPRAR":
            return rechazo("La señal del modelo no es COMPRAR y la configuración exige coherencia.")
        precio = precio_con_deslizamiento(precio_ref, "COMPRAR", lim.deslizamiento_bps)
        presupuesto = min(efectivo, lim.max_exposicion * patrimonio)
        qty = reglas.redondear_cantidad(presupuesto / (precio * (1 + lim.costo_por_lado)))
        notional = qty * precio
        if qty <= 0 or notional < reglas.minimo_notional:
            return rechazo(f"Saldo insuficiente: con {efectivo:,.2f} disponibles la orden sería de {notional:,.2f}, "
                           f"menor al mínimo del par ({reglas.minimo_notional:,.2f}).")
        if notional * (1 + lim.costo_por_lado) > efectivo + 1e-9:
            return rechazo("La compra superaría el efectivo disponible.")
        return Veredicto(True, "COMPRAR", qty, precio,
                         [f"Exposición {100 * notional / patrimonio:.1f} % ≤ límite {100 * lim.max_exposicion:.0f} %."])

    if accion == "VENDER":
        if cantidad <= 0:
            return rechazo("No hay posición que vender (no se permiten ventas en corto).")
        precio = precio_con_deslizamiento(precio_ref, "VENDER", lim.deslizamiento_bps)
        if cantidad * precio < reglas.minimo_notional:
            return rechazo(f"La posición ({cantidad * precio:,.2f}) es menor al mínimo negociable del par.")
        return Veredicto(True, "VENDER", cantidad, precio, ["Se cierra la posición completa."])

    return rechazo(f"Acción desconocida: {accion}")


class SaldoInsuficiente(Exception):
    pass


def ejecutar_paper(cartera: dict, v: Veredicto, costo_por_lado: float) -> tuple[dict, dict]:
    """Aplica una orden aprobada a la cartera simulada. Devuelve (nueva_cartera, orden)."""
    efectivo, cantidad = float(cartera["efectivo"]), float(cartera["cantidad"])
    if v.accion_final == "COMPRAR":
        bruto = v.cantidad * v.precio_ejecucion
        costo = bruto * costo_por_lado
        if bruto + costo > efectivo + 1e-9:
            raise SaldoInsuficiente(f"Saldo insuficiente: se requieren {bruto + costo:,.2f} y hay {efectivo:,.2f}.")
        efectivo, cantidad = efectivo - bruto - costo, cantidad + v.cantidad
    elif v.accion_final == "VENDER":
        if v.cantidad > cantidad + 1e-12:
            raise SaldoInsuficiente("Se intentó vender más de lo que se tiene.")
        bruto = v.cantidad * v.precio_ejecucion
        costo = bruto * costo_por_lado
        efectivo, cantidad = efectivo + bruto - costo, cantidad - v.cantidad
    else:
        raise ValueError("Solo se ejecutan COMPRAR o VENDER.")
    if efectivo < -1e-6 or cantidad < -1e-12:
        raise SaldoInsuficiente("La orden dejaría saldo negativo.")
    nueva = {**cartera, "efectivo": max(efectivo, 0.0), "cantidad": max(cantidad, 0.0)}
    orden = {"lado": v.accion_final, "cantidad": v.cantidad, "precio_ejecucion": v.precio_ejecucion,
             "costo": costo, "efectivo_despues": nueva["efectivo"], "cantidad_despues": nueva["cantidad"]}
    return nueva, orden
