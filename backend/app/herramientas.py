"""Utilidades de línea de comandos.

  python -m app.herramientas generar-secretos   → imprime valores para .env (no los guarda en ningún log)
  python -m app.herramientas generar-secretos --escribir  → los escribe directo en backend/.env
  python -m app.herramientas probar-ollama      → evidencia: consulta local, modelo, versión y latencia
"""
from __future__ import annotations

import getpass
import json
import secrets
import sys
import time
from pathlib import Path

from .seguridad import hash_password


def generar_secretos(escribir: bool = False) -> None:
    pw = getpass.getpass("Contraseña para el usuario admin de la UI: ")
    if len(pw) < 10:
        sys.exit("Usa al menos 10 caracteres.")
    if getpass.getpass("Repite la contraseña: ") != pw:
        sys.exit("Las contraseñas no coinciden.")
    valores = {"LLM_API_KEY": secrets.token_urlsafe(32),
               "SECRETO_SESION": secrets.token_urlsafe(48),
               "ADMIN_PASSWORD_HASH": hash_password(pw)}
    if escribir:
        raiz = Path(__file__).resolve().parents[1]
        ruta = raiz / ".env"
        if not ruta.exists():
            ruta.write_text((raiz / ".env.example").read_text(encoding="utf-8-sig"), encoding="utf-8")
        nuevas, hechos = [], set()
        for linea in ruta.read_text(encoding="utf-8-sig").splitlines():
            clave = linea.split("=", 1)[0].strip()
            if clave in valores and not linea.lstrip().startswith("#"):
                nuevas.append(f"{clave}={valores[clave]}")
                hechos.add(clave)
            else:
                nuevas.append(linea)
        nuevas += [f"{k}={v}" for k, v in valores.items() if k not in hechos]
        ruta.write_text("\n".join(nuevas) + "\n", encoding="utf-8")
        print(f"Secretos guardados en {ruta} (no se imprimen).")
        return
    print("\nCopia estas líneas en backend/.env (nunca en el repositorio ni en el frontend):\n")
    for k, v in valores.items():
        print(f"{k}={v}")


def probar_ollama() -> None:
    from .config import cargar_config
    from .llm import ESQUEMA_PROPUESTA, GatewayLLM

    cfg = cargar_config()
    gw = GatewayLLM(cfg.ollama_url, cfg.ollama_modelo, cfg.llm_api_key, cfg.llm_timeout_s)
    info = gw.info()
    print(json.dumps(info, indent=2, ensure_ascii=False))
    if not info.get("disponible"):
        sys.exit("Ollama no responde. Ejecuta 'ollama serve' y 'ollama pull " + cfg.ollama_modelo + "'.")
    msg = [{"role": "user", "content": 'Responde solo {"accion":"MANTENER","simbolo":"BTCUSDT","fecha_vela":"2026-01-01","justificacion":"prueba"}'}]
    t0 = time.perf_counter()
    resp, lat = gw.chat(cfg.llm_api_key, msg, formato=ESQUEMA_PROPUESTA)
    print(f"\nRespuesta local en {lat:.2f} s (total {time.perf_counter() - t0:.2f} s):", resp.get("message", {}).get("content"))
    print("Sin API key válida →", end=" ")
    try:
        gw.chat("clave-incorrecta", msg)
    except Exception as exc:  # noqa: BLE001
        print(type(exc).__name__, "-", exc)


if __name__ == "__main__":
    for flujo in (sys.stdout, sys.stderr):      # consola de Windows (cp1252) no tiene "→"
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except AttributeError:
            pass
    comando = sys.argv[1] if len(sys.argv) > 1 else ""
    if comando == "generar-secretos":
        generar_secretos(escribir="--escribir" in sys.argv[2:])
    elif comando == "probar-ollama":
        probar_ollama()
    else:
        sys.exit(__doc__)
