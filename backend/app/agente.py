"""Ciclo del agente (sección 15 del protocolo).

1. Consultar velas cerradas y validar activo, frecuencia, orden y antigüedad.
2. Calcular variables con la definición del entrenamiento y obtener el pronóstico.
3. Consultar a Ollama (vía gateway) con datos estructurados y herramientas de solo lectura.
4. Exigir y validar un JSON con acción, símbolo, fecha de vela y justificación.
5. Aplicar controles deterministas de riesgo.
6. Ejecutar en Paper y guardar todo en una transacción; nunca procesar dos veces la misma vela.
7. Exponer el resultado a la UI y esperar la siguiente vela o la intervención del usuario.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from datetime import datetime, timezone

from . import riesgo
from .config import Config, LimitesRiesgo
from .db import BaseDatos, ahora_iso
from .errores import (AgenteNoActivo, ErrorAgente, ErrorDatosMercado, ErrorModelo, ErrorRespuestaLLM,
                      EventoDuplicado)
from .mexc import ClienteMexc, ReglasPar, validar_frescura

CUENTA_LIVE = "live"
ESTADOS = ("detenido", "corriendo", "pausado", "bloqueado")


def fecha_utc(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


class Agente:
    def __init__(self, cfg: Config, db: BaseDatos, mercado: ClienteMexc, modelo, asesor, cargar_limites,
                 reloj=time.time, notificador=None, cuenta: str = CUENTA_LIVE):
        self.cfg, self.db, self.mercado, self.modelo, self.asesor = cfg, db, mercado, modelo, asesor
        self.notificador = notificador                  # avisos de oportunidad (panel, navegador, Telegram)
        self.cuenta = cuenta                            # 'live' (activo principal) o 'lab-<SIMBOLO>' (laboratorio)
        self.cargar_limites = cargar_limites            # función: siempre lee los límites vigentes del servidor
        self.reloj = reloj
        self._lock = threading.Lock()
        self._reglas: ReglasPar | None = None
        self.db.asegurar_cartera(self.cuenta, "live", cfg.simbolo, cfg.capital_inicial,
                                 "" if self.cuenta == CUENTA_LIVE else f"Laboratorio {cfg.simbolo} (datos en vivo)")
        if self.db.leer_estado(self._clave("agente")) is None:       # primer arranque; si existe, se recupera tras reinicio
            self._fijar_estado("detenido", "Estado inicial")

    # ------------------------------------------------------------------ estado y control humano
    def _clave(self, nombre: str) -> str:
        """Claves de estado por cuenta: 'agente' y 'ultimo_ciclo' para la cuenta principal, 'agente:lab-ETHUSDT', …"""
        return nombre if self.cuenta == CUENTA_LIVE else f"{nombre}:{self.cuenta}"

    def estado(self) -> dict:
        return self.db.leer_estado(self._clave("agente"), {"estado": "detenido"})

    def _fijar_estado(self, estado: str, motivo: str, usuario: str = "sistema") -> None:
        assert estado in ESTADOS
        self.db.escribir_estado(self._clave("agente"), {"estado": estado, "motivo": motivo, "desde": ahora_iso(), "por": usuario})

    def iniciar(self, usuario: str) -> dict:
        if self.modelo is None:
            raise ErrorModelo("No hay modelo cargado: copia los archivos a backend/modelos/ y reinicia el backend.")
        self._fijar_estado("corriendo", "Iniciado por el usuario", usuario)
        self.db.registrar_control(usuario, "iniciar")
        return self.estado()

    def pausar(self, usuario: str, motivo: str = "Pausado por el usuario") -> dict:
        self._fijar_estado("pausado", motivo, usuario)
        self.db.registrar_control(usuario, "pausar", motivo)
        return self.estado()

    def detener(self, usuario: str) -> dict:
        """Detener bloquea nuevas órdenes. NO liquida: la posición se conserva y se muestra."""
        self._fijar_estado("detenido", "Detenido por el usuario: órdenes bloqueadas; la posición se conserva", usuario)
        self.db.registrar_control(usuario, "detener")
        return self.estado()

    # ------------------------------------------------------------------ utilidades
    def reglas(self) -> ReglasPar:
        if self._reglas is None:
            self._reglas = self.mercado.reglas_par(self.cfg.simbolo)
        return self._reglas

    def _registrar_falla(self, exc: ErrorAgente, cuenta: str) -> None:
        accion = "Se pausan nuevas decisiones; reanuda cuando se corrija" if exc.pausa else "Sin orden en esta vela"
        self.db.registrar_error(exc.tipo, str(exc), accion, cuenta)
        if exc.pausa and cuenta == self.cuenta and self.estado()["estado"] == "corriendo":
            self._fijar_estado("pausado", f"{exc.tipo}: {exc}")

    # ------------------------------------------------------------------ ciclo en vivo
    def ciclo(self, manual: bool = False) -> dict:
        """Un ciclo sobre la última vela diaria cerrada de MEXC."""
        if not self._lock.acquire(blocking=False):
            return {"resultado": "ocupado", "mensaje": "Ya hay un ciclo en curso."}
        try:
            est = self.estado()["estado"]
            if est != "corriendo":
                exc = AgenteNoActivo(f"El agente está '{est}'; no se toman decisiones.")
                if manual:
                    self.db.registrar_error(exc.tipo, str(exc), "Ninguna orden enviada", self.cuenta)
                raise exc
            try:
                velas = self.mercado.velas_cerradas(self.cfg.simbolo, self.cfg.intervalo, 200)
                ahora_ms = int(self.reloj() * 1000)
                validar_frescura(velas, self.cargar_limites().antiguedad_max_horas, ahora_ms)
                if self.db.vela_procesada(self.cuenta, self.cfg.simbolo, velas[-1]["open_time"]):
                    if manual:
                        raise EventoDuplicado(f"La vela {fecha_utc(velas[-1]['open_time'])} ya fue procesada; "
                                              "no se repite la decisión.")
                    return {"resultado": "sin_vela_nueva", "fecha_vela": fecha_utc(velas[-1]["open_time"])}
                res = self._decidir(self.cuenta, "live", velas, lambda: self.mercado.precio_actual(self.cfg.simbolo),
                                    ahora_iso(), ahora_ms)
                if self.notificador is not None:         # un aviso que falla nunca detiene el ciclo
                    try:
                        res["oportunidad"] = self.notificador.evaluar(res)
                    except Exception as exc:  # noqa: BLE001
                        self.db.registrar_error("notificacion", f"{type(exc).__name__}: {exc}"[:300], "Sin aviso")
                return res
            except ErrorAgente as exc:
                self._registrar_falla(exc, self.cuenta)
                raise
        finally:
            self._lock.release()

    # ------------------------------------------------------------------ núcleo compartido (live y replay)
    def _decidir(self, cuenta: str, modo: str, velas: list[dict], precio_ref_fn, fecha_ejecucion: str,
                 ahora_ms: int, estado_agente: str = "corriendo", con_llm: bool = True, pred: dict | None = None) -> dict:
        if self.modelo is None:
            raise ErrorModelo("No hay modelo predictivo cargado.")
        lim: LimitesRiesgo = self.cargar_limites()
        ultima = velas[-1]
        fecha_vela = fecha_utc(ultima["open_time"])
        pred = pred or self.modelo.predecir(velas)
        if pred["fecha_vela"] != fecha_vela:
            raise ErrorModelo(f"El pronóstico corresponde a {pred['fecha_vela']} y no a {fecha_vela}.")

        cartera = self.db.cartera(cuenta)
        dia = fecha_utc(ahora_ms)
        if cartera.get("dia") != dia:            # nuevo día UTC → referencia para la pérdida diaria
            ref = cartera["efectivo"] + cartera["cantidad"] * ultima["close"]
            self.db.ejecutar("UPDATE carteras SET dia=?, patrimonio_inicio_dia=? WHERE cuenta=?", (dia, ref, cuenta))
            cartera = self.db.cartera(cuenta)

        patrimonio = cartera["efectivo"] + cartera["cantidad"] * ultima["close"]
        r = [velas[i]["close"] / velas[i - 1]["close"] - 1 for i in range(len(velas) - 5, len(velas))]
        ind = {k: (round(v, 6) if v is not None else None) for k, v in pred["indicadores"].items()}
        # Al LLM no se le dan montos de dinero: solo si la señal anterior sigue abierta. Las cifras van en porcentaje.
        posicion = {"senal_de_compra_abierta": cartera["cantidad"] > 0}
        contexto = {
            "simbolo": self.cfg.simbolo, "fecha_vela": fecha_vela, "cierre": ultima["close"],
            "pronostico_manana_pct": round(100 * pred["pronostico"], 3), "senal_modelo": pred["senal_modelo"],
            "umbral_compra_pct": round(100 * pred["delta"], 3), "rendimientos_ultimos_5_dias_pct": [round(100 * x, 2) for x in r],
            "indicadores": ind, "posicion": posicion,
            "acciones_validas": ["MANTENER", "VENDER"] if cartera["cantidad"] > 0 else ["MANTENER", "COMPRAR"],
        }
        limites_publicos = {"max_exposicion": lim.max_exposicion, "perdida_diaria_max": lim.perdida_diaria_max,
                            "nota": "Solo lectura: el LLM no puede modificarlos."}
        herramientas = {
            "consultar_pronostico": ("Pronóstico del modelo y su señal (solo lectura)",
                                     lambda: {"pronostico_manana_pct": contexto["pronostico_manana_pct"],
                                              "senal_modelo": pred["senal_modelo"], "umbral_compra_pct": contexto["umbral_compra_pct"]}),
            "consultar_indicadores": ("Indicadores técnicos de la vela (solo lectura)", lambda: ind),
            "consultar_posicion": ("Si la señal de compra anterior sigue abierta (solo lectura)", lambda: posicion),
            "consultar_limites_riesgo": ("Límites de riesgo vigentes (solo lectura)", lambda: limites_publicos),
        }

        accion_llm, justificacion, latencia = "INVALIDA", "", None
        if not con_llm:                                 # replay rápido: la regla del modelo propone, sin LLM
            en_pos = cartera["cantidad"] > 0
            accion_llm = ("COMPRAR" if pred["senal_modelo"] == "COMPRAR" and not en_pos else
                          "VENDER" if pred["senal_modelo"] != "COMPRAR" and en_pos else "MANTENER")
            justificacion = f"Regla del modelo (sin LLM): pronóstico {100 * pred['pronostico']:+.3f} % vs δ {100 * pred['delta']:.2f} %"
        else:
            try:
                propuesta, latencia, usadas = self.asesor.proponer(contexto, herramientas)
                accion_llm, justificacion = propuesta.accion, propuesta.justificacion
                if usadas:
                    justificacion += f" [herramientas: {', '.join(usadas)}]"
            except ErrorRespuestaLLM as exc:
                self.db.registrar_error(exc.tipo, str(exc), "Propuesta rechazada; sin orden en esta vela", cuenta)
                justificacion = f"Rechazada: {exc}"

        precio_ref = float(precio_ref_fn())
        if accion_llm == "INVALIDA":
            v = riesgo.Veredicto(False, "MANTENER", motivos=["JSON inválido del LLM"])
        else:
            v = riesgo.evaluar(accion_llm, cartera, precio_ref, self.reglas(), lim, estado_agente, pred["senal_modelo"])

        orden = None
        try:
            with self.db.transaccion() as con:
                con.execute("INSERT INTO velas_procesadas VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (cuenta, self.cfg.simbolo, ultima["open_time"], fecha_vela, ultima["open"], ultima["high"],
                             ultima["low"], ultima["close"], ultima.get("volume"), ahora_iso()))
                cur = con.execute(
                    "INSERT INTO decisiones (cuenta, modo, simbolo, fecha_vela, open_time, cierre, precio_referencia, "
                    "pronostico, senal_modelo, indicadores, accion_llm, justificacion, accion_final, aprobada, "
                    "motivos_riesgo, latencia_llm_s, modelo_llm, version_modelo, creado) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (cuenta, modo, self.cfg.simbolo, fecha_vela, ultima["open_time"], ultima["close"], precio_ref,
                     pred["pronostico"], pred["senal_modelo"], str(ind), accion_llm, justificacion, v.accion_final,
                     int(v.aprobada), " | ".join(v.motivos), latencia, self.cfg.ollama_modelo, pred["version_modelo"],
                     ahora_iso()))
                decision_id = cur.lastrowid
                if v.aprobada and v.accion_final in ("COMPRAR", "VENDER"):
                    nueva, orden = riesgo.ejecutar_paper(cartera, v, lim.costo_por_lado)
                    con.execute("INSERT INTO ordenes_paper (cuenta, decision_id, lado, cantidad, precio_referencia, "
                                "precio_ejecucion, deslizamiento_bps, costo, efectivo_despues, cantidad_despues, "
                                "fecha_ejecucion, creado) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                                (cuenta, decision_id, orden["lado"], orden["cantidad"], precio_ref, orden["precio_ejecucion"],
                                 lim.deslizamiento_bps, orden["costo"], orden["efectivo_despues"], orden["cantidad_despues"],
                                 fecha_ejecucion, ahora_iso()))
                    con.execute("UPDATE carteras SET efectivo=?, cantidad=? WHERE cuenta=?",
                                (nueva["efectivo"], nueva["cantidad"], cuenta))
                    cartera = nueva
                patr = cartera["efectivo"] + cartera["cantidad"] * precio_ref
                con.execute("INSERT INTO patrimonio (cuenta, fecha, efectivo, cantidad, precio, patrimonio, creado) "
                            "VALUES (?,?,?,?,?,?,?)", (cuenta, fecha_ejecucion, cartera["efectivo"], cartera["cantidad"],
                                                       precio_ref, patr, ahora_iso()))
        except sqlite3.IntegrityError as exc:
            raise EventoDuplicado(f"La vela {fecha_vela} ya estaba registrada para {cuenta}; no se opera dos veces.") from exc
        except riesgo.SaldoInsuficiente as exc:
            self.db.registrar_error("saldo_insuficiente", str(exc), "Orden rechazada por el simulador", cuenta)
            raise

        if not v.aprobada:
            self.db.registrar_error("accion_rechazada", " | ".join(v.motivos), f"LLM propuso {accion_llm}", cuenta)
        if v.bloquear and cuenta == self.cuenta:
            self._fijar_estado("bloqueado", " | ".join(v.motivos))
        resultado = {"resultado": "procesada", "cuenta": cuenta, "modo": modo, "fecha_vela": fecha_vela,
                     "pronostico": pred["pronostico"], "senal_modelo": pred["senal_modelo"], "accion_llm": accion_llm,
                     "justificacion": justificacion, "accion_final": v.accion_final, "aprobada": v.aprobada,
                     "motivos": v.motivos, "orden": orden, "latencia_llm_s": latencia, "patrimonio": patr,
                     "decision_id": decision_id, "precio_referencia": precio_ref}
        if cuenta == self.cuenta:
            self.db.escribir_estado(self._clave("ultimo_ciclo"), {**resultado, "indicadores": ind, "cierre": ultima["close"]})
        return resultado

    # ------------------------------------------------------------------ liquidación explícita
    def liquidar(self, usuario: str) -> dict:
        """Acción humana separada de 'detener': vende toda la posición en Paper al precio actual."""
        with self._lock:
            cartera = self.db.cartera(self.cuenta)
            if cartera["cantidad"] <= 0:
                return {"resultado": "sin_posicion"}
            if self.estado()["estado"] == "corriendo":
                raise AgenteNoActivo("Pausa o detén el agente antes de liquidar manualmente.")
            lim = self.cargar_limites()
            precio_ref = self.mercado.precio_actual(self.cfg.simbolo)
            v = riesgo.Veredicto(True, "VENDER", cartera["cantidad"],
                                 riesgo.precio_con_deslizamiento(precio_ref, "VENDER", lim.deslizamiento_bps))
            nueva, orden = riesgo.ejecutar_paper(cartera, v, lim.costo_por_lado)
            with self.db.transaccion() as con:
                con.execute("INSERT INTO ordenes_paper (cuenta, decision_id, lado, cantidad, precio_referencia, "
                            "precio_ejecucion, deslizamiento_bps, costo, efectivo_despues, cantidad_despues, "
                            "fecha_ejecucion, creado) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            (self.cuenta, None, "VENDER (liquidación manual)", orden["cantidad"], precio_ref,
                             orden["precio_ejecucion"], lim.deslizamiento_bps, orden["costo"], orden["efectivo_despues"],
                             orden["cantidad_despues"], ahora_iso(), ahora_iso()))
                con.execute("UPDATE carteras SET efectivo=?, cantidad=? WHERE cuenta=?",
                            (nueva["efectivo"], nueva["cantidad"], self.cuenta))
                con.execute("INSERT INTO patrimonio (cuenta, fecha, efectivo, cantidad, precio, patrimonio, creado) "
                            "VALUES (?,?,?,?,?,?,?)", (self.cuenta, ahora_iso(), nueva["efectivo"], 0.0, precio_ref,
                                                       nueva["efectivo"], ahora_iso()))
            self.db.registrar_control(usuario, "liquidar", f"{orden['cantidad']} a {orden['precio_ejecucion']:.2f}")
            return {"resultado": "liquidada", "orden": orden}

    # ------------------------------------------------------------------ replay histórico (identificado)
    def replay(self, desde: str, hasta: str, usuario: str, max_ciclos: int = 60, velas: list[dict] | None = None,
               con_llm: bool = True) -> dict:
        """Repite decisiones sobre velas históricas en una cuenta separada 'replay-…'.

        La señal de la vela t se ejecuta a la apertura de t+1 (con deslizamiento). No se mezcla con la
        cuenta en vivo ni se presenta como observación nueva.
        """
        if self.modelo is None:
            raise ErrorModelo("No hay modelo cargado para el replay.")
        t_desde = int(datetime.strptime(desde, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
        t_hasta = int(datetime.strptime(hasta, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
        if velas is None:
            velas = self.mercado.velas_rango(self.cfg.simbolo, self.cfg.intervalo,
                                             t_desde - 150 * 86_400_000, t_hasta + 2 * 86_400_000)
        sello = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
        sufijo = "" if self.cuenta == CUENTA_LIVE and con_llm else f"{self.cfg.simbolo}-{'llm' if con_llm else 'modelo'}-"
        cuenta = f"replay-{sufijo}{sello}"
        self.db.asegurar_cartera(cuenta, "replay", self.cfg.simbolo, self.cfg.capital_inicial,
                                 f"Replay {self.cfg.simbolo} {desde} → {hasta} ({'con LLM' if con_llm else 'solo modelo'}) "
                                 f"lanzado por {usuario}")
        self.db.registrar_control(usuario, "replay", f"{cuenta}: {desde} → {hasta}")
        hechos, errores = 0, []
        lote = {}
        if not con_llm:                                   # prueba rápida: todos los pronósticos en un solo lote
            try:
                from .modelo import predecir_lote
                lote = predecir_lote(self.modelo, velas)
            except (ErrorModelo, AttributeError, TypeError):
                lote = {}                                 # p. ej. dobles de prueba: se usa predecir() día por día
        for i in range(60, len(velas) - 1):
            if not t_desde <= velas[i]["open_time"] <= t_hasta or hechos >= max_ciclos:
                continue
            siguiente = velas[i + 1]
            try:
                self._decidir(cuenta, "replay", velas[:i + 1], lambda s=siguiente: s["open"],
                              fecha_utc(siguiente["open_time"]), velas[i]["close_time"] + 1, con_llm=con_llm,
                              pred=lote.get(fecha_utc(velas[i]["open_time"])))
                hechos += 1
            except (ErrorRespuestaLLM, EventoDuplicado) as exc:
                errores.append(str(exc))
            except ErrorAgente as exc:
                self.db.registrar_error(exc.tipo, str(exc), "Replay interrumpido", cuenta)
                errores.append(str(exc))
                break
        return {"cuenta": cuenta, "ciclos": hechos, "errores": errores}
