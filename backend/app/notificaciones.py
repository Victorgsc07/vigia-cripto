"""Avisos de oportunidad de inversión.

Una oportunidad es una decisión EN VIVO (nunca del replay) en la que coinciden las tres capas:
  1. el modelo pronostica un rendimiento mayor al umbral δ (señal COMPRAR),
  2. el LLM local propone COMPRAR,
  3. el motor de riesgo aprueba la acción.
Cada vela genera como máximo un aviso (UNIQUE simbolo+fecha_vela). Un fallo al notificar nunca detiene al agente.

Canales:
  · panel      siempre: tabla `oportunidades` + aviso destacado en la UI.
  · navegador  notificación de escritorio que muestra el PANEL (Notification API del navegador). El backend NO lanza
               procesos ni PowerShell: así ningún antivirus confunde al bot con malware.
  · telegram   opcional: TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID en .env.
"""
from __future__ import annotations

import requests

from .db import BaseDatos, ahora_iso


class Notificador:
    def __init__(self, cfg, db: BaseDatos, sesion: requests.Session | None = None):
        self.cfg, self.db = cfg, db
        self.sesion = sesion or requests.Session()
        self.telegram = bool(cfg.telegram_bot_token and cfg.telegram_chat_id)

    def canales(self) -> list[str]:
        return ["panel", "navegador"] + (["telegram"] if self.telegram else [])

    @staticmethod
    def es_oportunidad(res: dict) -> bool:
        return (res.get("resultado") == "procesada" and res.get("modo") == "live" and res.get("senal_modelo") == "COMPRAR"
                and res.get("accion_llm") == "COMPRAR" and bool(res.get("aprobada")))

    def evaluar(self, res: dict) -> dict | None:
        if not self.es_oportunidad(res):
            return None
        simbolo = self.cfg.simbolo
        titulo = f"Oportunidad {simbolo}: COMPRAR"
        texto = (f"Vela {res['fecha_vela']} · cierre {res.get('precio_referencia') or 0:,.2f} · "
                 f"pronóstico {100 * res['pronostico']:+.3f} % para mañana. LLM: {str(res.get('justificacion', ''))[:160]}")
        try:
            self.db.ejecutar("INSERT INTO oportunidades (simbolo, fecha_vela, pronostico, senal_modelo, accion_llm, "
                             "justificacion, precio, canales, creado) VALUES (?,?,?,?,?,?,?,?,?)",
                             (simbolo, res["fecha_vela"], res["pronostico"], res["senal_modelo"], res["accion_llm"],
                              res.get("justificacion", ""), res.get("precio_referencia"), "", ahora_iso()))
        except Exception:  # noqa: BLE001 — ya se avisó de esta vela (idempotencia)
            return None
        enviados = ["panel", "navegador"] + self._enviar(titulo, texto)
        self.db.ejecutar("UPDATE oportunidades SET canales=? WHERE simbolo=? AND fecha_vela=?",
                         (",".join(enviados), simbolo, res["fecha_vela"]))
        return {"titulo": titulo, "texto": texto, "canales": enviados}

    def _enviar(self, titulo: str, texto: str) -> list[str]:
        ok = []
        if self.telegram:
            try:
                r = self.sesion.post(f"https://api.telegram.org/bot{self.cfg.telegram_bot_token}/sendMessage",
                                     json={"chat_id": self.cfg.telegram_chat_id, "text": f"{titulo}\n{texto}"}, timeout=10)
                if r.status_code != 200:
                    raise RuntimeError(f"HTTP {r.status_code}")
                ok.append("telegram")
            except Exception as exc:  # noqa: BLE001 — el token nunca va al mensaje de error
                self.db.registrar_error("notificacion", f"Telegram: {type(exc).__name__}", "Aviso solo en el panel")
        return ok

    def probar(self) -> dict:
        enviados = ["panel", "navegador"] + self._enviar("Vigía Cripto · prueba de aviso",
                                            "Así llegará el aviso cuando el bot detecte una oportunidad.")
        return {"canales_configurados": self.canales(), "enviados": enviados}
