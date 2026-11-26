"""Configuración del backend.

* Los secretos (claves, hash de contraseña, secreto de sesión) se leen SOLO de variables de entorno
  o del archivo .env del servidor, que no se sube al repositorio. Nunca llegan a React.
* Los límites de riesgo viven en config_riesgo.json. Solo un usuario autenticado puede cambiarlos
  desde la API; el LLM no tiene ninguna ruta para modificarlos.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]          # carpeta backend/


def _cargar_env(ruta: Path) -> None:
    """Lector mínimo de .env (CLAVE=valor). No sobrescribe variables ya definidas."""
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8-sig").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        os.environ.setdefault(clave.strip(), valor.strip().strip('"').strip("'"))


@dataclass
class LimitesRiesgo:
    """Controles deterministas definidos ANTES de la prueba."""
    max_exposicion: float = 0.95          # fracción máxima del patrimonio invertida en el activo
    perdida_diaria_max: float = 0.05      # al caer 5 % desde el inicio del día UTC se bloquean órdenes
    antiguedad_max_horas: float = 30.0    # la última vela cerrada no puede ser más vieja que esto
    deslizamiento_bps: float = 5.0        # supuesto de deslizamiento: 0.05 % en contra en cada ejecución
    costo_por_lado: float = 0.0           # 0.0 % por compra o venta (proyecto final)
    exigir_coherencia_modelo: bool = False  # si True, el LLM no puede COMPRAR contra la señal del modelo

    def validar(self) -> "LimitesRiesgo":
        if not 0 < self.max_exposicion <= 1:
            raise ValueError("max_exposicion debe estar en (0, 1]: no se permite apalancamiento.")
        if not 0 < self.perdida_diaria_max < 1:
            raise ValueError("perdida_diaria_max debe estar en (0, 1).")
        if self.antiguedad_max_horas <= 0 or self.deslizamiento_bps < 0 or self.costo_por_lado < 0:
            raise ValueError("Antigüedad, deslizamiento y costo deben ser positivos.")
        return self


@dataclass
class Config:
    simbolo: str = "BTCUSDT"
    intervalo: str = "1d"
    capital_inicial: float = 50_000.0
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_modelo: str = "llama3.2:3b"
    llm_timeout_s: float = 90.0
    llm_usar_herramientas: bool = True
    reintentos: int = 3
    espera_base_s: float = 1.0
    revision_cada_s: int = 900            # cada 15 min se revisa si ya cerró una vela diaria nueva
    ruta_db: Path = RAIZ / "data" / "tradebot.db"
    ruta_modelos: Path = RAIZ / "modelos"
    ruta_riesgo: Path = RAIZ / "config_riesgo.json"
    # Secretos (solo servidor)
    llm_api_key: str = field(default="", repr=False)
    admin_usuario: str = "admin"
    admin_password_hash: str = field(default="", repr=False)
    secreto_sesion: str = field(default="", repr=False)
    duracion_sesion_min: int = 480
    origenes_cors: tuple = ("http://localhost:5173",)
    # Avisos de oportunidad
    telegram_bot_token: str = field(default="", repr=False)
    telegram_chat_id: str = ""

    def publica(self) -> dict:
        """Configuración visible para la UI (sin secretos)."""
        oculto = {"llm_api_key", "admin_password_hash", "secreto_sesion", "telegram_bot_token"}
        return {k: str(v) if isinstance(v, Path) else v for k, v in asdict(self).items() if k not in oculto}


def cargar_config(ruta_env: Path | None = None) -> Config:
    _cargar_env(ruta_env or RAIZ / ".env")
    e = os.environ.get
    cfg = Config(
        simbolo=e("SIMBOLO", "BTCUSDT").upper(),
        intervalo=e("INTERVALO", "1d"),
        capital_inicial=float(e("CAPITAL_INICIAL", "50000")),
        ollama_url=e("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"),
        ollama_modelo=e("OLLAMA_MODELO", "llama3.2:3b"),
        llm_timeout_s=float(e("LLM_TIMEOUT_S", "90")),
        llm_usar_herramientas=e("LLM_USAR_HERRAMIENTAS", "true").lower() == "true",
        reintentos=int(e("REINTENTOS", "3")),
        espera_base_s=float(e("ESPERA_BASE_S", "1")),
        revision_cada_s=int(e("REVISION_CADA_S", "900")),
        ruta_db=Path(e("RUTA_DB", str(RAIZ / "data" / "tradebot.db"))),
        ruta_modelos=Path(e("RUTA_MODELOS", str(RAIZ / "modelos"))),
        llm_api_key=e("LLM_API_KEY", ""),
        admin_usuario=e("ADMIN_USUARIO", "admin"),
        admin_password_hash=e("ADMIN_PASSWORD_HASH", ""),
        secreto_sesion=e("SECRETO_SESION", ""),
        duracion_sesion_min=int(e("DURACION_SESION_MIN", "480")),
        origenes_cors=tuple(o.strip() for o in e("ORIGENES_CORS", "http://localhost:5173").split(",") if o.strip()),
        telegram_bot_token=e("TELEGRAM_BOT_TOKEN", ""),
        telegram_chat_id=e("TELEGRAM_CHAT_ID", ""),
    )
    if e("ORDENES_REALES", "false").lower() != "false":
        raise RuntimeError("Este proyecto solo opera en modo Paper. ORDENES_REALES debe ser false.")
    faltan = [n for n, v in [("LLM_API_KEY", cfg.llm_api_key), ("ADMIN_PASSWORD_HASH", cfg.admin_password_hash),
                             ("SECRETO_SESION", cfg.secreto_sesion)] if not v]
    if faltan:
        raise RuntimeError(f"Faltan secretos en .env: {faltan}. Copia .env.example a .env y ejecuta "
                           "'python -m app.herramientas generar-secretos'.")
    return cfg


def cargar_limites(ruta: Path) -> LimitesRiesgo:
    if not ruta.exists():
        lim = LimitesRiesgo()
        guardar_limites(lim, ruta)
        return lim
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    return LimitesRiesgo(**datos).validar()


def guardar_limites(lim: LimitesRiesgo, ruta: Path) -> None:
    lim.validar()
    ruta.write_text(json.dumps(asdict(lim), indent=2), encoding="utf-8")
