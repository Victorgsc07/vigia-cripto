"""Persistencia en SQLite: velas procesadas, decisiones, órdenes Paper, costos, patrimonio, errores y estado.

Idempotencia: (cuenta, simbolo, open_time) es clave primaria de `velas_procesadas`. El ciclo inserta
la vela, la decisión, la orden y la cartera en UNA transacción: si el backend se reinicia a la mitad,
no queda nada a medias, y si llega la misma vela otra vez, la inserción falla y no se opera de nuevo.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS estado (clave TEXT PRIMARY KEY, valor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS carteras (
    cuenta TEXT PRIMARY KEY, modo TEXT NOT NULL, simbolo TEXT NOT NULL, capital_inicial REAL NOT NULL,
    efectivo REAL NOT NULL, cantidad REAL NOT NULL, dia TEXT, patrimonio_inicio_dia REAL,
    creado TEXT NOT NULL, nota TEXT);
CREATE TABLE IF NOT EXISTS velas_procesadas (
    cuenta TEXT NOT NULL, simbolo TEXT NOT NULL, open_time INTEGER NOT NULL, fecha TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL, volume REAL, procesada_en TEXT NOT NULL,
    PRIMARY KEY (cuenta, simbolo, open_time));
CREATE TABLE IF NOT EXISTS decisiones (
    id INTEGER PRIMARY KEY AUTOINCREMENT, cuenta TEXT NOT NULL, modo TEXT NOT NULL, simbolo TEXT NOT NULL,
    fecha_vela TEXT NOT NULL, open_time INTEGER NOT NULL, cierre REAL, precio_referencia REAL, pronostico REAL, senal_modelo TEXT,
    indicadores TEXT, accion_llm TEXT, justificacion TEXT, accion_final TEXT NOT NULL, aprobada INTEGER NOT NULL,
    motivos_riesgo TEXT, latencia_llm_s REAL, modelo_llm TEXT, version_modelo TEXT, creado TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ordenes_paper (
    id INTEGER PRIMARY KEY AUTOINCREMENT, cuenta TEXT NOT NULL, decision_id INTEGER, lado TEXT NOT NULL,
    cantidad REAL NOT NULL, precio_referencia REAL NOT NULL, precio_ejecucion REAL NOT NULL,
    deslizamiento_bps REAL NOT NULL, costo REAL NOT NULL, efectivo_despues REAL NOT NULL,
    cantidad_despues REAL NOT NULL, fecha_ejecucion TEXT NOT NULL, creado TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS patrimonio (
    id INTEGER PRIMARY KEY AUTOINCREMENT, cuenta TEXT NOT NULL, fecha TEXT NOT NULL, efectivo REAL NOT NULL,
    cantidad REAL NOT NULL, precio REAL NOT NULL, patrimonio REAL NOT NULL, creado TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS errores (
    id INTEGER PRIMARY KEY AUTOINCREMENT, cuenta TEXT, tipo TEXT NOT NULL, mensaje TEXT NOT NULL,
    accion TEXT, creado TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS oportunidades (
    id INTEGER PRIMARY KEY AUTOINCREMENT, simbolo TEXT NOT NULL, fecha_vela TEXT NOT NULL, pronostico REAL,
    senal_modelo TEXT, accion_llm TEXT, justificacion TEXT, precio REAL, canales TEXT, creado TEXT NOT NULL,
    UNIQUE (simbolo, fecha_vela));
CREATE TABLE IF NOT EXISTS controles (
    id INTEGER PRIMARY KEY AUTOINCREMENT, usuario TEXT, accion TEXT NOT NULL, detalle TEXT, creado TEXT NOT NULL);
"""


def ahora_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class BaseDatos:
    def __init__(self, ruta: Path | str):
        self.ruta = str(ruta)
        if self.ruta != ":memory:":
            Path(self.ruta).parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(self.ruta, check_same_thread=False, isolation_level=None)
        self._con.row_factory = sqlite3.Row
        self._con.execute("PRAGMA journal_mode=WAL")
        self._con.executescript(ESQUEMA)
        self._lock = threading.RLock()

    # ---------------------------------------------------------------- utilidades
    @contextmanager
    def transaccion(self):
        with self._lock:
            self._con.execute("BEGIN IMMEDIATE")
            try:
                yield self._con
            except BaseException:
                self._con.execute("ROLLBACK")
                raise
            else:
                self._con.execute("COMMIT")

    def consultar(self, sql: str, params=()) -> list[dict]:
        with self._lock:
            return [dict(f) for f in self._con.execute(sql, params).fetchall()]

    def ejecutar(self, sql: str, params=()) -> int:
        with self._lock:
            return self._con.execute(sql, params).lastrowid

    # ---------------------------------------------------------------- estado del agente
    def leer_estado(self, clave: str, defecto=None):
        f = self.consultar("SELECT valor FROM estado WHERE clave = ?", (clave,))
        return json.loads(f[0]["valor"]) if f else defecto

    def escribir_estado(self, clave: str, valor) -> None:
        self.ejecutar("INSERT INTO estado (clave, valor) VALUES (?, ?) ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
                      (clave, json.dumps(valor, default=str)))

    # ---------------------------------------------------------------- carteras
    def asegurar_cartera(self, cuenta: str, modo: str, simbolo: str, capital: float, nota: str = "") -> dict:
        with self._lock:
            self._con.execute(
                "INSERT OR IGNORE INTO carteras (cuenta, modo, simbolo, capital_inicial, efectivo, cantidad, creado, nota) "
                "VALUES (?, ?, ?, ?, ?, 0, ?, ?)", (cuenta, modo, simbolo, capital, capital, ahora_iso(), nota))
        return self.cartera(cuenta)

    def cartera(self, cuenta: str) -> dict:
        f = self.consultar("SELECT * FROM carteras WHERE cuenta = ?", (cuenta,))
        if not f:
            raise KeyError(f"No existe la cartera {cuenta}")
        return f[0]

    def vela_procesada(self, cuenta: str, simbolo: str, open_time: int) -> bool:
        return bool(self.consultar("SELECT 1 FROM velas_procesadas WHERE cuenta=? AND simbolo=? AND open_time=?",
                                   (cuenta, simbolo, int(open_time))))

    def registrar_error(self, tipo: str, mensaje: str, accion: str = "", cuenta: str | None = None) -> None:
        self.ejecutar("INSERT INTO errores (cuenta, tipo, mensaje, accion, creado) VALUES (?, ?, ?, ?, ?)",
                      (cuenta, tipo, mensaje[:1000], accion, ahora_iso()))

    def registrar_control(self, usuario: str, accion: str, detalle: str = "") -> None:
        self.ejecutar("INSERT INTO controles (usuario, accion, detalle, creado) VALUES (?, ?, ?, ?)",
                      (usuario, accion, detalle, ahora_iso()))
