"""Demostración de Vigía Cripto contra el backend real (http://127.0.0.1:8000).

Recorre los 9 errores del protocolo, un replay histórico de 20+ ciclos y la comparación
Agente con LLM / Modelo sin LLM / Comprar y mantener. Guarda la evidencia en evidencia/.
Uso (Windows):  doble clic en herramientas\\demo.bat
"""
from __future__ import annotations

import getpass
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

for f in (sys.stdout, sys.stderr):
    try:
        f.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

RAIZ = Path(__file__).resolve().parents[1]


class _Tee:
    """Copia todo lo que se imprime a evidencia/demo_consola.log."""
    def __init__(self, flujo, archivo):
        self.flujo, self.archivo = flujo, archivo

    def write(self, t):
        self.flujo.write(t)
        self.archivo.write(t)
        self.archivo.flush()

    def flush(self):
        self.flujo.flush()

BACK = RAIZ / "backend"
sys.path.insert(0, str(BACK))
API = "http://127.0.0.1:8000"
OLLAMA = "http://127.0.0.1:11434"
SELLO = datetime.now().strftime("%Y%m%d-%H%M")
SALIDA = RAIZ / "evidencia"
SALIDA.mkdir(exist_ok=True)
_LOG = open(SALIDA / f"demo_consola_{SELLO}.log", "a", encoding="utf-8")
sys.stdout = _Tee(sys.stdout, _LOG)
PASOS: list[dict] = []
SES = {"token": None, "password": None}
ARGS = set(sys.argv[1:])            # --sin-internet  --sin-reinicio  --sin-replay  --replay-desde=AAAA-MM-DD ...


def opcion(nombre, defecto):
    for a in ARGS:
        if a.startswith(f"--{nombre}="):
            return a.split("=", 1)[1]
    return defecto


def titulo(t):
    print(f"\n{'=' * 70}\n{t}\n{'=' * 70}", flush=True)


def registrar(error, paso, esperado, r=None, ok=None, nota=""):
    cuerpo, codigo = None, None
    if r is not None:
        codigo = r.status_code
        try:
            cuerpo = r.json()
        except ValueError:
            cuerpo = r.text[:400]
    PASOS.append({"error": error, "paso": paso, "esperado": esperado, "http": codigo, "respuesta": cuerpo,
                  "ok": ok, "nota": nota, "hora": datetime.now().strftime("%H:%M:%S")})
    marca = {True: "OK ", False: "FALLA", None: "-- "}[ok]
    print(f"[{marca}] {error} · {paso} → HTTP {codigo} {json.dumps(cuerpo, ensure_ascii=False)[:300] if cuerpo is not None else ''} {nota}", flush=True)
    guardar()


def guardar():
    (SALIDA / f"demo_{SELLO}.json").write_text(json.dumps(PASOS, indent=2, ensure_ascii=False), encoding="utf-8")


def h():
    return {"Authorization": f"Bearer {SES['token']}"}


def login():
    r = requests.post(f"{API}/api/auth/login", json={"usuario": "admin", "password": SES["password"]}, timeout=30)
    r.raise_for_status()
    SES["token"] = r.json()["token"]


def pedir(metodo, ruta, **kw):
    kw.setdefault("timeout", 240)
    r = requests.request(metodo, f"{API}{ruta}", headers=h(), **kw)
    if r.status_code == 401 and SES["password"]:
        login()
        r = requests.request(metodo, f"{API}{ruta}", headers=h(), **kw)
    return r


def ciclo():
    for _ in range(12):
        r = pedir("POST", "/api/ciclo")
        if r.status_code == 200 and r.json().get("resultado") == "ocupado":
            time.sleep(5)
            continue
        return r
    return r


def control(accion):
    return pedir("POST", f"/api/control/{accion}")


def estado():
    return pedir("GET", "/api/estado").json()


def limites(**cambios):
    lim = pedir("GET", "/api/config/riesgo").json()
    lim.update(cambios)
    return pedir("PUT", "/api/config/riesgo", json=lim)


def esperar(url, segundos, quiere=True):
    fin = time.time() + segundos
    while time.time() < fin:
        try:
            ok = requests.get(url, timeout=3).status_code == 200
        except requests.RequestException:
            ok = False
        if ok == quiere:
            return True
        time.sleep(1.5)
    return False


def tipo(r):
    try:
        return r.json().get("tipo")
    except ValueError:
        return None


# ============================================================================ pasos
def e5_clave_incorrecta():
    titulo("E5 · Clave incorrecta")
    r = requests.post(f"{API}/api/auth/login", json={"usuario": "admin", "password": "contraseña-equivocada"}, timeout=30)
    registrar("E5", "Login con contraseña incorrecta", "401", r, r.status_code == 401)
    r = requests.post(f"{API}/llm/v1/chat", json={"messages": [{"role": "user", "content": "hola"}]}, timeout=30)
    registrar("E5", "Gateway LLM sin X-API-Key", "401", r, r.status_code == 401)
    r = requests.post(f"{API}/llm/v1/chat", headers={"X-API-Key": "clave-falsa"},
                      json={"messages": [{"role": "user", "content": "hola"}]}, timeout=30)
    registrar("E5", "Gateway LLM con X-API-Key falsa", "401", r, r.status_code == 401)
    r = requests.get(f"{API}/api/estado", timeout=30)
    registrar("E5", "Panel sin token", "401", r, r.status_code == 401)


def e9a_detenido_bloquea():
    titulo("E9 (parte 1) · Con el agente detenido no se decide")
    control("detener")
    r = ciclo()
    registrar("E9", "Revisar vela con el agente detenido", "409 agente_no_activo", r,
              r.status_code == 409 and tipo(r) == "agente_no_activo")


def e2_dato_atrasado():
    titulo("E2 · Dato atrasado")
    control("pausar")
    r = limites(antiguedad_max_horas=0.01)
    registrar("E2", "Bajar antigüedad máxima a 0.01 h (36 s)", "200", r, r.status_code == 200)
    control("iniciar")
    r = ciclo()
    registrar("E2", "Revisar vela con límite de 0.01 h", "503 dato_atrasado y agente pausado", r,
              r.status_code == 503 and tipo(r) == "dato_atrasado", f"estado → {estado()['agente']['estado']}")
    control("pausar")
    r = limites(antiguedad_max_horas=30.0)
    registrar("E2", "Restaurar antigüedad máxima a 30 h", "200", r, r.status_code == 200)


def e1_sin_internet():
    titulo("E1 · La API de MEXC no responde")
    if "--sin-internet" in ARGS:
        registrar("E1", "Omitido por opción", "-", ok=None, nota="cubierto por test_E1 (pytest)")
        return
    control("iniciar")
    print("\n>>> DESCONECTA EL INTERNET (Wi-Fi apagado o modo avión) y luego presiona Enter...", flush=True)
    input()
    r = ciclo()
    registrar("E1", "Revisar vela sin internet", "503 api_mercado y agente pausado", r,
              r.status_code == 503 and tipo(r) == "api_mercado", f"estado → {estado()['agente']['estado']}")
    print("\n>>> VUELVE A CONECTAR EL INTERNET y presiona Enter cuando tengas conexión...", flush=True)
    input()
    for _ in range(30):
        try:
            requests.get("https://api.mexc.com/api/v3/ping", timeout=4).raise_for_status()
            break
        except requests.RequestException:
            time.sleep(2)


def detener_ollama():
    """Paso MANUAL: el guion ya no cierra procesos (los antivirus lo confunden con malware)."""
    print("\n>>> CIERRA OLLAMA: clic derecho en el ícono de Ollama (junto al reloj) → Quit. Luego presiona Enter...", flush=True)
    input()
    return esperar(f"{OLLAMA}/api/version", 20, quiere=False)


def iniciar_ollama():
    print("\n>>> ABRE OLLAMA otra vez (menú Inicio → Ollama) y presiona Enter...", flush=True)
    input()
    return esperar(f"{OLLAMA}/api/version", 60)


def e3_ollama_detenido():
    titulo("E3 · Ollama detenido")
    apagado = detener_ollama()
    registrar("E3", "Cerrar Ollama", "puerto 11434 sin respuesta", ok=apagado)
    control("iniciar")
    r = ciclo()
    registrar("E3", "Revisar vela con Ollama cerrado", "503 ollama_no_disponible, pausado, vela sin marcar", r,
              r.status_code == 503 and tipo(r) == "ollama_no_disponible", f"estado → {estado()['agente']['estado']}")
    ok = iniciar_ollama()
    registrar("E3", "Volver a abrir Ollama", "puerto 11434 responde", ok=ok)


def ciclo_real_y_e7():
    titulo("Ciclo en vivo + E7 · Evento duplicado")
    control("iniciar")
    r = ciclo()
    ok = r.status_code == 200 and r.json().get("resultado") == "procesada"
    registrar("CICLO", "Reintentar la vela tras recuperar Ollama", "200 procesada (decisión real del LLM)", r, ok)
    r2 = ciclo()
    registrar("E7", "Revisar la misma vela otra vez", "409 evento_duplicado, sin segunda orden", r2,
              r2.status_code == 409 and tipo(r2) == "evento_duplicado")
    dec = pedir("GET", "/api/decisiones", params={"cuenta": "live", "limite": 500}).json()
    fechas = [d["fecha_vela"] for d in dec]
    registrar("E7", "Decisiones por vela en la cuenta live", "cada vela una sola vez", ok=len(fechas) == len(set(fechas)),
              nota=f"{len(fechas)} decisiones, {len(set(fechas))} velas distintas")


def e8_reinicio():
    titulo("E8 · Reinicio del backend")
    if "--sin-reinicio" in ARGS:
        registrar("E8", "Omitido por opción", "-", ok=None, nota="cubierto por test_E8 (pytest)")
        return
    antes = estado()
    n_dec = len(pedir("GET", "/api/decisiones", params={"cuenta": "live", "limite": 500}).json())
    n_ord = len(pedir("GET", "/api/ordenes", params={"cuenta": "live"}).json())
    print("\n>>> REINICIA EL BACKEND: cierra la ventana «Vigía Cripto» (o Ctrl+C en ella) y presiona Enter...", flush=True)
    input()
    caido = esperar(f"{API}/api/salud", 20, quiere=False)
    registrar("E8", "Detener el backend", "backend caído", ok=caido)
    print("\n>>> Ahora haz doble clic en VigiaCripto.bat y presiona Enter...", flush=True)
    input()
    arriba = esperar(f"{API}/api/salud", 120)
    login()
    despues = estado()
    n_dec2 = len(pedir("GET", "/api/decisiones", params={"cuenta": "live", "limite": 500}).json())
    n_ord2 = len(pedir("GET", "/api/ordenes", params={"cuenta": "live"}).json())
    iguales = (arriba and antes["agente"]["estado"] == despues["agente"]["estado"]
               and abs(antes["cartera"]["cantidad"] - despues["cartera"]["cantidad"]) < 1e-12
               and abs(antes["cartera"]["efectivo"] - despues["cartera"]["efectivo"]) < 1e-6
               and n_dec == n_dec2 and n_ord == n_ord2)
    registrar("E8", "Estado y cartera tras reiniciar", "iguales a antes del reinicio", ok=iguales,
              nota=f"estado {antes['agente']['estado']}→{despues['agente']['estado']}; "
                   f"cantidad {antes['cartera']['cantidad']}→{despues['cartera']['cantidad']}; "
                   f"efectivo {antes['cartera']['efectivo']:.2f}→{despues['cartera']['efectivo']:.2f}; "
                   f"decisiones {n_dec}→{n_dec2}; órdenes {n_ord}→{n_ord2}")
    r = ciclo()
    registrar("E8", "Revisar vela después del reinicio", "409 evento_duplicado (no se repite)", r,
              r.status_code == 409 and tipo(r) == "evento_duplicado")


def e9_detener():
    titulo("E9 (parte 2) · Botón Detener")
    cant = estado()["cartera"]["cantidad"]
    r = control("detener")
    registrar("E9", "Pulsar Detener", "200 estado detenido", r, r.status_code == 200 and r.json()["estado"] == "detenido")
    r = ciclo()
    registrar("E9", "Revisar vela con el agente detenido", "409 agente_no_activo", r,
              r.status_code == 409 and tipo(r) == "agente_no_activo")
    cant2 = estado()["cartera"]["cantidad"]
    registrar("E9", "La posición se conserva al detener", "misma cantidad", ok=abs(cant - cant2) < 1e-12,
              nota=f"BTC {cant} → {cant2}. Liquidar es un botón aparte (POST /api/control/liquidar); no se pulsa en la demo.")


def e6_saldo_insuficiente():
    titulo("E6 · Saldo insuficiente (motor de riesgo real + reglas reales de MEXC)")
    from app import riesgo
    from app.config import cargar_config, cargar_limites
    from app.mexc import ClienteMexc
    cfg = cargar_config()
    lim = cargar_limites(cfg.ruta_riesgo)
    mx = ClienteMexc(3, 1)
    reglas, precio = mx.reglas_par(cfg.simbolo), mx.precio_actual(cfg.simbolo)
    efectivo = round(reglas.minimo_notional / 2, 2)          # la mitad del mínimo real del par
    cartera = {"efectivo": efectivo, "cantidad": 0.0, "patrimonio_inicio_dia": None}
    v = riesgo.evaluar("COMPRAR", cartera, precio, reglas, lim, "corriendo", "COMPRAR")
    registrar("E6", f"COMPRAR con {efectivo} USDT (mínimo del par {reglas.minimo_notional}, BTC {precio:,.2f})",
              "rechazada por saldo insuficiente", ok=(not v.aprobada and "Saldo insuficiente" in v.motivos[0]), nota=v.motivos[0])
    try:
        riesgo.ejecutar_paper({"efectivo": 100, "cantidad": 0}, riesgo.Veredicto(True, "COMPRAR", 1.0, precio), 0.0)
        registrar("E6", "Simulador: comprar 1 BTC con 100 USDT", "SaldoInsuficiente", ok=False)
    except riesgo.SaldoInsuficiente as exc:
        registrar("E6", "Simulador: comprar 1 BTC con 100 USDT", "SaldoInsuficiente", ok=True, nota=str(exc))


def replay():
    titulo("Replay histórico (señal de t ejecutada en la apertura de t+1)")
    if "--sin-replay" in ARGS:
        return None
    desde, hasta = opcion("replay-desde", "2026-05-09"), opcion("replay-hasta", "2026-11-24")
    maxc = int(opcion("replay-max", "200"))
    previas = {c["cuenta"] for c in pedir("GET", "/api/cuentas").json()}
    r = pedir("POST", "/api/replay", json={"desde": desde, "hasta": hasta, "max_ciclos": maxc})
    registrar("REPLAY", f"Lanzar replay {desde} → {hasta} (máx. {maxc} ciclos)", "200 aceptado", r, r.status_code == 200)
    if r.status_code != 200:
        return None
    t0, cuenta = time.time(), None
    while True:
        time.sleep(15)
        rep = estado().get("replay") or {}
        if cuenta is None:
            nuevas = [c["cuenta"] for c in pedir("GET", "/api/cuentas").json() if c["cuenta"] not in previas]
            cuenta = nuevas[0] if nuevas else None
        n = len(pedir("GET", "/api/decisiones", params={"cuenta": cuenta, "limite": 500}).json()) if cuenta else 0
        print(f"   replay {cuenta}: {n} ciclos · {time.time() - t0:.0f} s", flush=True)
        if not rep.get("en_curso"):
            break
    cuenta = rep.get("cuenta", cuenta)
    registrar("REPLAY", "Replay terminado", "≥ 20 ciclos", ok=rep.get("ciclos", 0) >= 20,
              nota=f"{rep.get('ciclos')} ciclos en {time.time() - t0:.0f} s; errores: {len(rep.get('errores', []))} {rep.get('error', '')}")
    reporte = pedir("GET", "/api/reporte", params={"cuenta": cuenta}).json()
    (SALIDA / f"reporte_{cuenta}.json").write_text(json.dumps(reporte, indent=2, ensure_ascii=False), encoding="utf-8")
    dec = pedir("GET", "/api/decisiones", params={"cuenta": cuenta, "limite": 500}).json()
    (SALIDA / f"decisiones_{cuenta}.json").write_text(json.dumps(dec, indent=2, ensure_ascii=False), encoding="utf-8")
    return reporte


def pruebas():
    titulo("Pruebas automáticas (pytest -v)")
    p = subprocess.run([sys.executable, "-m", "pytest", "-v", "-p", "no:cacheprovider"], cwd=str(BACK),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    (SALIDA / f"pytest_{SELLO}.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    ultima = [l for l in p.stdout.splitlines() if l.strip()][-1] if p.stdout.strip() else p.stderr[-300:]
    registrar("PYTEST", "pytest -v (9 errores con dobles + controles)", "todas pasan", ok=p.returncode == 0, nota=ultima)


def informe(reporte):
    lin = [f"# Evidencia de la demostración de Vigía Cripto ({datetime.now():%Y-%m-%d %H:%M})", "",
           "Backend real en http://127.0.0.1:8000, Ollama local (llama3.2:3b), datos públicos de MEXC, modo Paper.", "",
           "## Errores del protocolo", "", "| Error | Paso | Esperado | HTTP | Resultado | Detalle |", "|---|---|---|---|---|---|"]
    for p in PASOS:
        det = p["nota"] or (json.dumps(p["respuesta"], ensure_ascii=False)[:160] if p["respuesta"] is not None else "")
        det = det.replace("|", "/").replace("\n", " ")
        res = {True: "✅", False: "❌", None: "—"}[p["ok"]]
        lin.append(f"| {p['error']} | {p['paso']} | {p['esperado']} | {p['http'] or ''} | {res} | {det} |")
    if reporte and reporte.get("estrategias"):
        lin += ["", f"## Comparación en replay: {reporte['cuenta']} ({reporte['desde']} → {reporte['hasta']}, {reporte['ciclos']} ciclos)",
                "", f"Costo por lado {reporte['costo_por_lado']}, deslizamiento {reporte['deslizamiento_bps']} pb. {reporte.get('nota', '')}", "",
                "| Estrategia | Patrimonio final | Rendimiento neto % | Máx. drawdown % | Operaciones cerradas | Win rate % | Latencia LLM s | Rechazadas | JSON inválidos |",
                "|---|---|---|---|---|---|---|---|---|"]
        for nombre, e in reporte["estrategias"].items():
            lin.append(f"| {nombre} | {e['patrimonio_final']:,.2f} | {e['rendimiento_neto_%']} | {e['max_drawdown_%']} | "
                       f"{e['operaciones_cerradas']} | {e['win_rate_%'] if e['win_rate_%'] is not None else '—'} | "
                       f"{e.get('latencia_media_llm_s', '—')} | {e.get('acciones_rechazadas', '—')} | {e.get('json_invalidos', '—')} |")
    ruta = SALIDA / f"demo_{SELLO}.md"
    ruta.write_text("\n".join(lin) + "\n", encoding="utf-8")
    print(f"\nEvidencia guardada en {ruta}", flush=True)


def main():
    titulo("Demostración de Vigía Cripto")
    if "--solo-e6" in ARGS:
        e6_saldo_insuficiente()
        informe(None)
        return
    if not esperar(f"{API}/api/salud", 5):
        sys.exit("El backend no responde en :8000. Abre VigiaCripto.bat primero.")
    SES["password"] = getpass.getpass("Contraseña del usuario admin del panel (no se ve al teclear): ")
    try:
        login()
    except requests.HTTPError:
        sys.exit("Contraseña incorrecta.")
    print("Sesión iniciada.", flush=True)
    for paso in (e5_clave_incorrecta, e9a_detenido_bloquea, e2_dato_atrasado, e1_sin_internet, e3_ollama_detenido,
                 ciclo_real_y_e7, e8_reinicio, e9_detener, e6_saldo_insuficiente):
        try:
            paso()
        except Exception as exc:  # noqa: BLE001
            registrar(paso.__name__, "Excepción en el guion", "-", ok=False, nota=f"{type(exc).__name__}: {exc}")
    reporte = None
    try:
        reporte = replay()
    except Exception as exc:  # noqa: BLE001
        registrar("REPLAY", "Excepción en el guion", "-", ok=False, nota=f"{type(exc).__name__}: {exc}")
    pruebas()
    informe(reporte)
    malos = [p for p in PASOS if p["ok"] is False]
    titulo(f"FIN · {len(PASOS)} pasos · {len(malos)} con falla")


if __name__ == "__main__":
    main()
