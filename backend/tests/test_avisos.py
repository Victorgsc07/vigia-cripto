"""Avisos de oportunidad: solo cuando modelo, LLM y riesgo coinciden en COMPRAR; uno por vela; nunca rompen el ciclo."""
from __future__ import annotations

from app.notificaciones import Notificador
from conftest import AHORA_MS, DIA, ModeloFalso, Respuesta, hacer_velas


class TelegramFalso:
    def __init__(self, falla=False):
        self.envios, self.falla = [], falla

    def post(self, url, json=None, timeout=None):  # noqa: A002
        if self.falla:
            raise ConnectionError("sin red")
        self.envios.append((url, json))
        return Respuesta(200, {"ok": True})


def _armar(armar, cfg, guion, modelo=None, telegram=None):
    cfg.telegram_bot_token, cfg.telegram_chat_id = "123:token-secreto", "999"
    ag = armar(guion=guion, modelo=modelo)
    ag.notificador = Notificador(cfg, ag.db, sesion=telegram or TelegramFalso())
    return ag


def _ops(ag):
    return ag.db.consultar("SELECT * FROM oportunidades")


def test_avisa_cuando_coinciden_modelo_llm_y_riesgo(armar, cfg):
    tg = TelegramFalso()
    ag = _armar(armar, cfg, ["COMPRAR"], telegram=tg)
    ag.iniciar("tester")
    r = ag.ciclo()
    assert r["oportunidad"]["canales"] == ["panel", "navegador", "telegram"]
    assert len(_ops(ag)) == 1 and "COMPRAR" in tg.envios[0][1]["text"]
    assert tg.envios[0][1]["chat_id"] == "999"


def test_no_avisa_si_el_llm_no_compra(armar, cfg):
    ag = _armar(armar, cfg, ["MANTENER"])
    ag.iniciar("tester")
    assert ag.ciclo()["oportunidad"] is None and not _ops(ag)


def test_no_avisa_si_el_modelo_no_da_senal(armar, cfg):
    ag = _armar(armar, cfg, ["COMPRAR"], modelo=ModeloFalso(pronostico=0.0002, senal="EFECTIVO"))
    ag.iniciar("tester")
    assert ag.ciclo()["oportunidad"] is None and not _ops(ag)


def test_un_aviso_por_vela_y_el_replay_no_avisa(armar, cfg):
    ag = _armar(armar, cfg, ["COMPRAR"] * 5)
    ag.iniciar("tester")
    r = ag.ciclo()
    assert ag.notificador.evaluar(r) is None and len(_ops(ag)) == 1          # misma vela: no se repite
    ag.mercado.velas = hacer_velas(fin_ms=AHORA_MS - 10 * DIA)
    ag.replay("2026-01-01", "2030-01-01", "tester", max_ciclos=3, velas=hacer_velas(n=80))
    assert len(_ops(ag)) == 1                                                 # el replay no genera avisos


def test_falla_de_canal_no_detiene_el_ciclo_ni_filtra_el_token(armar, cfg):
    ag = _armar(armar, cfg, ["COMPRAR"], telegram=TelegramFalso(falla=True))
    ag.iniciar("tester")
    r = ag.ciclo()
    assert r["resultado"] == "procesada" and r["oportunidad"]["canales"] == ["panel", "navegador"]
    errores = ag.db.consultar("SELECT mensaje FROM errores WHERE tipo='notificacion'")
    assert len(errores) == 1 and all("token-secreto" not in e["mensaje"] for e in errores)


def test_el_backend_no_lanza_procesos():
    import inspect

    from app import notificaciones
    fuente = inspect.getsource(notificaciones)
    assert "subprocess" not in fuente and "powershell" not in fuente.lower().replace("ni powershell", "")
