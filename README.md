# Vigía Cripto · asesor y laboratorio de criptoactivos

Vigía Cripto es un bot financiero que **observa datos reales de MEXC**, pronostica con **modelos de deep learning propios** (LSTM entrenadas con el protocolo de la práctica), le pide a un **LLM local (Ollama)** que proponga y justifique una acción, la pasa por un **motor de riesgo determinista** y **avisa** cuando detecta una oportunidad de inversión. No opera con dinero: el panel muestra pronósticos, avisos y el **historial de señales** con su resultado en %. Una simulación interna (Paper) mide ese resultado y hace cumplir los controles de riesgo. Todo queda registrado en SQLite y se ve en un panel web.

Antes se llamó *Tradebot* (ver «Versiones y avances»). Proyecto final de *Bases de Datos II* — protocolo «DL para Finanzas con agente de IA».

| | |
|---|---|
| **Abrir** | doble clic en `VigiaCripto.bat` → se abre `http://localhost:8000` |
| **Activos** | 15 pares USDT de MEXC (BTC, ETH, SOL, XRP, BNB, DOGE, ADA, TRX, LINK, AVAX, LTC, DOT, BCH, XLM, UNI) |
| **Frecuencia** | velas diarias cerradas (cierre a las 00:00 UTC = 6:00 p. m. en CDMX) |
| **Dinero** | Ninguno. El panel muestra resultados en %; el bot **no puede** enviar órdenes reales (ver «Seguridad») |
| **Versión** | 1.3 · 26-nov-2026 |

---

## Índice
1. [Qué hace](#qué-hace)
2. [Arquitectura](#arquitectura)
3. [Inicio rápido](#inicio-rápido)
4. [El panel](#el-panel)
5. [Modelos y protocolo](#modelos-y-protocolo)
6. [Resultados](#resultados)
7. [Riesgo, errores y seguridad](#riesgo-errores-y-seguridad)
8. [API](#api)
9. [Pruebas y evidencia](#pruebas-y-evidencia)
10. [Estructura del proyecto](#estructura-del-proyecto)
11. [Versiones y avances](#versiones-y-avances)
12. [Limitaciones y trabajo futuro](#limitaciones-y-trabajo-futuro)

---

## Qué hace
Cada día, al cerrar la vela diaria, el bot repite este ciclo para cada activo:

1. **Observa** las velas cerradas de MEXC y valida activo, frecuencia, orden de fechas y antigüedad (nunca usa la vela abierta).
2. **Pronostica** el rendimiento de mañana con el modelo de ese activo (mismas variables que en el entrenamiento: 20 rendimientos rezagados).
3. **Consulta al LLM local** (llama3.2:3b en Ollama) con datos estructurados y herramientas de **solo lectura**; exige un JSON con acción, símbolo, fecha de vela y justificación.
4. **Aplica controles de riesgo** deterministas: el LLM nunca puede saltárselos.
5. **Simula la ejecución** en su cuenta Paper (`lab-<ACTIVO>`), con deslizamiento, precisión y mínimo del par, en **una sola transacción** SQLite.
6. **Avisa** si hay oportunidad: modelo (señal COMPRAR) + LLM (COMPRAR) + riesgo (aprobada) coinciden.
7. **Muestra** todo en el panel y espera la siguiente vela o una acción del usuario (iniciar, pausar, detener o revisar la vela ahora).

Además, el **replay** repite el ciclo sobre datos históricos en cuentas separadas `replay-…` (identificadas como tales), con LLM o en modo rápido «solo modelo», para evaluar y comparar estrategias.

## Arquitectura
```
                    ┌──────────────────────────── navegador: http://localhost:8000 ────────────────────────────┐
                    │  Panel React + TypeScript: 8 pestañas (Resumen, Laboratorio, Señales…)                   │
                    └──────────────────────────────────────┬───────────────────────────────────────────────────┘
                                                           │ token de sesión (en memoria)
┌──────────────────────────────────────────────────────────▼──────────────────────────────────────────────────┐
│ FastAPI (backend/app/main.py) — sirve el panel compilado y la API documentada en /docs                       │
│                                                                                                              │
│  mexc.py ──► datos PÚBLICOS de MEXC (velas, precio, reglas del par; sin clave, sin órdenes)                   │
│  modelo.py + dlf_comun.py ──► 15 modelos LSTM(16)×3 + escaladores + contrato de variables (backend/modelos) │
│  agente.py ──► un agente por activo: ciclo, replay, idempotencia, recuperación tras reinicio                 │
│  llm.py ──► gateway con API key ──► Ollama local (llama3.2:3b) · herramientas de solo lectura               │
│  riesgo.py ──► límites deterministas + motor Paper (saldo, precisión, mínimo, deslizamiento, costo)          │
│  notificaciones.py ──► avisos (panel, navegador, Telegram opcional) · pnl.py ──► operaciones y PnL           │
│  db.py ──► SQLite: velas procesadas, decisiones, órdenes, patrimonio, oportunidades, errores, controles      │
└──────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```
Tecnologías: Python 3.12, FastAPI, TensorFlow 2.21 / Keras 3, scikit-learn, pandas, SQLite, React 18 + TypeScript 5.6 + Vite 5, Ollama 0.40 (llama3.2:3b Q4_K_M).

## Inicio rápido
### Uso diario
1. Doble clic en **`VigiaCripto.bat`**. La ventana «Vigia Cripto» revisa la instalación, enciende Ollama si hace falta, compila el panel si cambió, arranca el backend y abre el navegador en **http://localhost:8000**.
2. Inicia sesión con el usuario `admin` y tu contraseña.
3. Pulsa **Iniciar** para que los 15 agentes revisen cada vela nueva (revisión cada 15 min; deciden una vez al día).
4. Para apagar: cierra la ventana «Vigia Cripto».

### Instalación (una sola vez, Windows)
Requisitos: Windows 10/11, [Ollama](https://ollama.com/download), Node.js 20 o superior y Python 3.11/3.12 **o** Anaconda.

Doble clic en **`herramientas/instalar.bat`**. El instalador (`herramientas/instalar.ps1`, deja `logs/instalar.log`):
1. crea `backend/.venv` con Python 3.12 (con `py` o, si no está, con Anaconda desde conda-forge);
2. instala `backend/requirements.txt`, carga el modelo y corre las pruebas;
3. te pide la contraseña del panel y escribe los secretos en `backend/.env` (`python -m app.herramientas generar-secretos --escribir`);
4. revisa Node, ejecuta `npm install` y descarga `llama3.2:3b`.

### Herramientas (`herramientas/`)
| Archivo | Para qué |
|---|---|
| `instalar.bat` | Instalación inicial (se puede repetir: salta lo que ya está hecho) |
| `entrenar_activos.bat` | Entrena los modelos de los activos de `activos.txt` que aún no tengan modelo (`--forzar` reentrena) |
| `correr_pruebas.bat` | Pruebas automáticas → `evidencia/pytest_ultimo.txt` |
| `probar_ollama.bat` | Evidencia del LLM local → `evidencia/evidencia_ollama.txt` |
| `demo.bat` | Guion de demostración (`demo_vigia.py`): los 9 errores, replay, comparación y pruebas → `evidencia/demo_<fecha>.md` |
| `panel_desarrollo.bat` | Solo para editar el panel con recarga en caliente (`http://localhost:5173`) |

Para agregar o quitar activos, edita **`activos.txt`**, corre `entrenar_activos.bat` y reabre `VigiaCripto.bat`.

## El panel
| Pestaña | Qué muestra |
|---|---|
| **Resumen** | **Mapa de señales**: los 15 activos ordenados por su pronóstico para mañana (verde = sube, rojo = baja; borde = modelo con ventaja; punto = aviso). Ranking de historiales con su resultado en %, avisos recientes y decisión del día de BTC |
| **Laboratorio** | Tabla de los 15 activos con precio en vivo, variación 24 h, pronóstico, señal del modelo / LLM, calidad del modelo, prueba (regla vs comprar y mantener) y resultado en %. Ordenable por columna, filtros (*con ventaja*, *señal COMPRAR*, *con avisos*), búsqueda y **Replay rápido** por activo |
| **Cómo decide** | **Mapa neuronal** con valores reales del activo elegido: los 20 rendimientos de entrada, la **memoria de la LSTM** (16 neuronas × 20 días, calculada paso a paso y verificada contra Keras), la capa densa de 8 neuronas, la salida de cada una de las 3 redes, su promedio y la cadena completa *pronóstico → umbral → señal → LLM → riesgo → resultado*. Deslizador para recorrer los días y tooltips en cada neurona |
| **Activo** | Detalle de un activo: precio en vivo, **gráfica de velas** con compras ▲ y ventas ▼ y tooltip por día (OHLC, pronóstico, decisión), métricas del modelo e historial de señales en % de la cuenta elegida (en vivo o cualquier replay) |
| **Historial de señales** (operaciones y PnL) | Cada **operación** es una señal de compra y su salida; su **resultado (PnL) se expresa en %**. Tabla de todos los historiales (en vivo y pruebas históricas), botón **«Calcular señales de los 15 activos»** (repite el periodo de prueba de cada activo con la regla de su modelo), y por historial: resultado acumulado, señales, aciertos, mejor/peor señal, señal abierta, curva del rendimiento acumulado y tabla de señales ordenable |
| **Avisos** | Historial de oportunidades y por dónde se avisó; activar notificaciones del navegador y «Probar aviso» |
| **Evaluación** | Lanzar replays (activo, fechas, con o sin LLM) y comparar **agente con LLM / modelo sin LLM / comprar y mantener** con rendimiento, drawdown, aciertos, señales, latencia del LLM y acciones rechazadas |
| **Bitácora** | Errores y controles registrados |

Arriba de todo, la **cinta de precios en vivo** (MEXC, cada 15 s) y los controles **Iniciar · Pausar · Detener · Revisar vela ahora**, que aplican a los 15 activos. Las **reglas de riesgo** se ven y ajustan en «Evaluación».

## Modelos y protocolo
- **Datos**: velas diarias de MEXC desde 2018, paginadas de 500 en 500 desde la última vela recibida; solo velas que abren a 00:00 UTC.
- **Variables**: 20 rendimientos rezagados `r_t = cierre_t / cierre_(t−1) − 1`, de la más antigua a la más reciente. **Objetivo**: rendimiento de t+1.
- **Particiones**: TR/VA/TE 70/15/15 **por fecha objetivo**, cronológicas, sin mezcla. El escalador se ajusta **solo con TR**.
- **Modelos comparados en VA**: pronóstico cero, regresión lineal, LSTM(16) promedio de 3 semillas (y MLP en la práctica). TE se evalúa **una sola vez** con el modelo ya fijado.
- **Regla de señal**: COMPRAR si el pronóstico es mayor a δ = 0.10 %; si no, efectivo.
- **Modelo oficial (BTCUSDT)**: `BTCUSDT-LSTM16-A-b8a97484`, entrenado en **GPU T4 de Colab** (capítulos 7 a 11). Los otros 14 activos se entrenaron con el **mismo protocolo en CPU** (`backend/entrenar_activos.py`, ~2 min por activo) y se presentan como laboratorio.
- Cada modelo vive en `backend/modelos/<ACTIVO>/` con sus 3 checkpoints, escalador, `contrato_variables.json` y `metricas.json`.
- **«Con ventaja»** = en su periodo de prueba la LSTM tuvo menor RMSE que el pronóstico cero **y** la regla rindió más que comprar y mantener.

## Resultados
### Práctica · BTCUSDT (modelo oficial)
3,015 velas (2018-08-23 → 2026-11-24). TR 2,096 · VA 449 · TE 449 ejemplos.

| Modelo | RMSE VA | RMSE TE |
|---|---|---|
| Pronóstico cero | 2.4368 % | **2.2653 %** |
| Regresión lineal | **2.4265 %** | 2.2876 % |
| LSTM(16), 3 semillas | 2.4305 % | 2.2685 % |

En TE (costo 0.10 % por lado) la regla rindió **−44.3 %** contra **−46 %** de comprar y mantener (BTC pasó de ~111k a ~60k). La LSTM **no supera** a la regresión ni al pronóstico cero: su pronóstico es casi constante (subajuste). Se reporta tal cual.

### Laboratorio · 15 activos (periodo de prueba de cada uno, costo 0.10 % por lado)
| Activo | Regla del modelo | Comprar y mantener | Calidad |
|---|---|---|---|
| XLM | **+23.18 %** | −58.59 % | con ventaja |
| SOL | −4.81 % | −45.63 % | con ventaja |
| XRP | −19.21 % | −60.70 % | con ventaja |
| DOT | −24.17 % | −64.09 % | con ventaja |
| ETH | −38.69 % | −60.85 % | con ventaja |
| AVAX | −3.47 % | −30.99 % | sin ventaja |
| TRX | −3.79 % | −10.24 % | sin ventaja |
| UNI | −15.39 % | −18.05 % | sin ventaja |
| LTC | −25.10 % | −60.70 % | sin ventaja |
| ADA | −39.38 % | −77.04 % | sin ventaja |
| LINK | −45.12 % | −48.16 % | sin ventaja |
| BTC (oficial) | −44.3 % | −46.0 % | sin ventaja |
| BNB | −46.12 % | −46.12 % | sin ventaja |
| BCH | −65.42 % | −65.42 % | sin ventaja |
| DOGE | −78.94 % | −78.94 % | sin ventaja |

Lectura honesta: casi todas las criptos cayeron en su periodo de prueba; el modelo **perdió menos** que quedarse comprado porque a ratos se salió del mercado, y solo XLM ganó en términos absolutos. En BNB, BCH y DOGE el modelo dijo «comprar» todos los días (mismo resultado que comprar y mantener). Detalle por activo en `backend/modelos/<ACTIVO>/metricas.json` y `evidencia/entrenamiento_activos.log`.

### Agente con LLM · replay BTCUSDT (2026-05-09 → 2026-11-24, 200 ciclos, 0 errores)
| Estrategia | Rendimiento | Máx. drawdown | Señales | Aciertos | Latencia LLM | Rechazadas |
|---|---|---|---|---|---|---|
| Agente con LLM | −24.57 % | −30.45 % | 0 | — | 35.1 s | 69 |
| Modelo sin LLM | −23.71 % | −29.33 % | 7 | 42.9 % | — | — |
| Comprar y mantener | −24.57 % | −30.45 % | 0 | — | — | — |

El modelo dio COMPRAR en 188 de 200 días; el LLM compró el primer día y nunca vendió, así que el agente quedó igual a comprar y mantener. El **motor de riesgo** rechazó 69 propuestas de comprar con una señal ya abierta y hubo 0 JSON inválidos. Conclusión: en este periodo **el LLM no aportó valor** (el protocolo no exige que lo mejore); su utilidad es explicar la decisión.

## Riesgo, errores y seguridad
### Reglas que el LLM no puede saltarse (`backend/config_riesgo.json`)
Estas reglas se aplican a la **simulación interna** con la que se miden los resultados en %; no hay dinero real y el panel no muestra montos.
- Capital simulado por cuenta (solo sirve de base para calcular %) y costo de **0.0 %**; sin apalancamiento ni ventas en corto; exposición máxima **95 %**.
- **Pérdida diaria máxima 5 %** → la cuenta pasa a *bloqueado*.
- **Antigüedad máxima del dato 30 h**.
- Cantidades redondeadas **hacia abajo** a la precisión del par y **mínimo de MEXC** (1 USDT en BTCUSDT).
- **Deslizamiento** de 5 pb en contra; en vivo se usa el último precio de MEXC y en replay la apertura de t+1.
- Los límites solo se cambian con sesión iniciada y el agente pausado o detenido.

### Los 9 errores del protocolo (demostrados en vivo el 26-nov, `evidencia/demo_20261126-0708.md`)
| # | Error | Respuesta del bot | Prueba |
|---|---|---|---|
| 1 | API sin respuesta / límite | 3 reintentos con espera creciente → `api_mercado`, **pausa** | `test_E1` + wifi apagado |
| 2 | Dato atrasado | `dato_atrasado` (la vela tenía 13.3 h con límite 0.01 h), pausa | `test_E2` |
| 3 | Ollama detenido | `ollama_no_disponible`, pausa; la vela queda para reintentar | `test_E3` |
| 4 | JSON inválido | `json_invalido`, decisión rechazada, sin orden | `test_E4` |
| 5 | Clave incorrecta | 401 en login, gateway sin clave, gateway con clave falsa y panel sin token | `test_E5`, `test_E5b` |
| 6 | Saldo insuficiente | rechazo del motor de riesgo (0.50 USDT < mínimo 1 USDT) | `test_E6` |
| 7 | Evento duplicado | 409, una sola decisión por vela | `test_E7` |
| 8 | Reinicio del backend | estado, cartera, decisiones y órdenes idénticos; sin duplicar | `test_E8` |
| 9 | Botón detener | bloquea decisiones y **conserva** la señal abierta (no la cierra) | `test_E9` |

### Seguridad
- **Sin órdenes reales**: solo endpoints públicos de MEXC. `ClienteMexc.enviar_orden()` lanza `PermissionError` y el backend no arranca si `ORDENES_REALES` no es `false`.
- **Secretos solo en el servidor** (`backend/.env`, fuera del repositorio): `LLM_API_KEY`, `SECRETO_SESION`, `ADMIN_PASSWORD_HASH` (PBKDF2-SHA256). El repositorio incluye `.env.example` sin valores. Nada en React ni en variables `VITE_`; el token vive en memoria.
- **Gateway del LLM** `/llm/v1/chat`: rechaza claves ausentes o incorrectas (Ollama local no trae autenticación). Los errores pasan por un filtro que quita secretos.
- El LLM recibe datos como **datos**, solo tiene herramientas de lectura y nunca ve claves.
- El backend **no lanza procesos externos** (decisión tomada tras un falso positivo del antivirus; ver v0.6).

## API
Documentación interactiva en **http://localhost:8000/docs**. Todas las rutas `/api/*` (excepto login y salud) requieren `Authorization: Bearer <token>`.

| Grupo | Rutas |
|---|---|
| Autenticación | `POST /api/auth/login` |
| Panel | `GET /api/estado`, `/api/decisiones`, `/api/ordenes`, `/api/patrimonio`, `/api/pnl`, `/api/pnl/resumen`, `/api/errores`, `/api/controles`, `/api/cuentas` |
| Laboratorio | `GET /api/activos`, `/api/senales`, `/api/precios`, `/api/velas`, `/api/red` · `POST /api/activos/escanear` |
| Avisos | `GET /api/oportunidades` · `POST /api/avisos/probar` |
| Control | `POST /api/control/{iniciar\|pausar\|detener}`, `POST /api/ciclo` |
| Configuración | `GET/PUT /api/config/riesgo` |
| Evaluación | `POST /api/replay`, `POST /api/replay/laboratorio`, `GET /api/reporte`, `GET /api/llm/info` |
| Gateway LLM | `POST /llm/v1/chat` (cabecera `X-API-Key`) |

`/api/patrimonio`, `/api/ordenes` y `POST /api/control/liquidar` siguen existiendo para las pruebas automáticas y la simulación interna (error 9), pero el panel ya no los usa ni muestra montos.

## Pruebas y evidencia
`herramientas/correr_pruebas.bat` → **33 pruebas** (pytest) con dobles de MEXC, Ollama y el modelo, sin red:
flujo completo en Paper, herramientas de solo lectura, validación del JSON, los 9 errores, pérdida diaria, sin cortos ni apalancamiento, bloqueo de órdenes reales, replay separado, paginación de MEXC, PnL, laboratorio multi-activo, precios en vivo, avisos (cuándo sí, cuándo no, uno por vela, fallas de canal sin filtrar secretos) carga del modelo con su contrato verificación del mapa neuronal contra Keras y equivalencia del cálculo en lote con el cálculo día por día.

| Evidencia (`evidencia/`) | Contenido |
|---|---|
| `demo_20261126-0708.md / .json` | Demo en vivo: 9 errores, replay de 200 ciclos, comparación y pytest |
| `demo_20261126-0725.md` | E6 repetido con el mínimo real de MEXC |
| `reporte_` y `decisiones_replay-20261126-132137.json` | Comparación y las 200 decisiones del replay con LLM |
| `entrenamiento_activos.log / .json` | Entrenamiento y métricas de los 14 activos del laboratorio |
| `evidencia_ollama.txt` | Ollama local: versión, modelo, cuantización, hardware, latencia y rechazo de clave |
| `pytest_ultimo.txt` | Última corrida de pruebas |

## Estructura del proyecto
```
vigia-cripto/
├─ VigiaCripto.bat           ← abre todo
├─ activos.txt               ← lista de activos del laboratorio
├─ README.md
├─ backend/
│  ├─ app/                   agente · config · db · errores · herramientas · llm · main · mexc · modelo
│  │                         notificaciones · pnl · reporte · riesgo · seguridad
│  ├─ modelos/               BTC oficial (T4) + <ACTIVO>/ (laboratorio): checkpoints, escalador, contrato, métricas
│  ├─ tests/                 pruebas automatizadas
│  ├─ dlf_comun.py           funciones de la práctica (mismas variables que en el entrenamiento)
│  ├─ entrenar_activos.py    entrenamiento multi-activo con el protocolo
│  ├─ config_riesgo.json · requirements.txt · .env.example
│  └─ data/                  tradebot.db (SQLite, no se versiona)
├─ frontend/                 panel React + TypeScript (src/, componentes/; dist/ se genera)
├─ herramientas/             instalar, entrenar, pruebas, demo, Ollama, desarrollo
├─ evidencia/                resultados y registros de la demostración
└─ logs/                     registros de ejecución (no se versionan)
```

## Versiones y avances
| Versión | Fecha | Avance |
|---|---|---|
| **1.3** | 26-nov-2026 | **Nuevo nombre: Vigía Cripto** (repositorio `vigia-cripto`), porque el sistema ya no opera: vigila, pronostica y avisa. Lanzador `VigiaCripto.bat`, panel, inicio de sesión y documentación con la nueva marca. **Prueba histórica en lote**: los 15 activos en menos de un minuto. El **LLM ya no recibe montos de dinero** y todas sus cifras van en % (antes leía 0.0024 como «0.0024 %»). Todas las respuestas de la API convierten valores no definidos (NaN) a `null`. El ranking muestra solo historiales con señales cerradas. README revisado: sin montos de dinero ni botón de liquidar, igual que el panel; presentación ejecutiva de la entrega. |
| 1.2 | 26-nov-2026 | **Panel sin dinero**: se quitaron dólares, capital, patrimonio, efectivo, posición y el botón de liquidar. «Operaciones y PnL» pasa a **Historial de señales** con resultados en %, aciertos y rendimiento acumulado; el ranking del resumen y el detalle por activo también en %. La simulación interna se conserva para medir y para los controles de riesgo. La prueba histórica sin LLM calcula los pronósticos **en un solo lote** (idéntico a día por día, verificado por prueba automática) y «Calcular señales» reemplaza el cálculo anterior. Corregido: métricas con valores no definidos (NaN) rompían el detalle de algunos activos. |
| 1.1 | 26-nov-2026 | **Mapa neuronal** («Cómo decide», `/api/red`): activaciones reales capa por capa y memoria de la LSTM día a día. **Generar operaciones de los 15 activos** (`/api/replay/laboratorio`) y tabla de todas las cuentas en «Operaciones y PnL». Inferencia directa `red(Z)` en lugar de `predict()` (~20× más rápida en CPU). |
| 1.0 | 26-nov-2026 | Diseño «Mesa de research» (claro, legible en proyector, cifras en DIN). **Mapa de señales** de los 15 activos (`/api/senales`, pronóstico sin LLM con la última vela). Ranking de operaciones y PnL (`/api/pnl/resumen`). |
| 0.9 | 26-nov-2026 | **Panel interactivo**: pestañas, cinta de precios en vivo (`/api/precios`), detalle por activo con gráfica de velas y marcadores de compra/venta (`/api/velas`), tablas ordenables, filtros y búsqueda. El backend **sirve el panel compilado** en :8000 y **un solo archivo abre todo** (hoy `VigiaCripto.bat`). Se eliminó el modo de trading real y se limpió la carpeta (`herramientas/`, `logs/`). |
| 0.8 | 26-nov-2026 | **Laboratorio multi-activo**: `entrenar_activos.py` entrena 14 activos con el protocolo (CPU); un agente y una cuenta `lab-<ACTIVO>` por activo; controles comunes; **replay rápido «solo modelo»**; tabla de activos con etiqueta de ventaja. |
| 0.7 | 26-nov-2026 | Seguridad: Kaspersky marcó como sospechoso a `python.exe` (heurística PDM) porque el backend lanzaba PowerShell codificado y la demo cerraba procesos. Se eliminaron ambas conductas: notificaciones vía navegador, demo con pasos manuales y una prueba que verifica que el backend no lanza procesos. |
| 0.6 | 26-nov-2026 | **Avisos de oportunidad** (modelo + LLM + riesgo, uno por vela, solo en vivo; panel, navegador y Telegram opcional) y vista de **operaciones y PnL** (realizado, no realizado, total, win rate). |
| 0.5 | 26-nov-2026 | Experimento de trading real en MEXC (firma HMAC, `/order/test`, topes, graduación con Paper ≥ +8 %, activación manual). **Descartado** el mismo día por la dificultad de conectar la cuenta; se retiró en 0.9. |
| 0.4 | 26-nov-2026 | **Demo en vivo** de los 9 errores contra el backend real y **replay de 200 ciclos** con comparación de estrategias. E6 corregido: el mínimo real de MEXC para BTCUSDT es 1 USDT, no 5. |
| 0.3 | 25-nov-2026 | Instalación en la PC (Windows 11): instalador con fallback a conda-forge, `keras>=3.13` (checkpoints de Keras 3.13.2), `.env` tolerante a BOM, secretos escritos directo en `.env`, arreglo de `UnicodeEncodeError` en consola cp1252, evidencia del LLM local. |
| 0.2 | 25-nov-2026 | Modelo final de la práctica (`BTCUSDT-LSTM16-A-b8a97484`) copiado desde la corrida v2 de Drive con su contrato de variables. |
| 0.1 | nov-2026 | Primera versión del agente: FastAPI, SQLite, datos públicos de MEXC, gateway con API key para Ollama, motor de riesgo, simulador Paper, replay, reporte y panel React; 22 pruebas con dobles. |

**Incidentes registrados** (útiles para el informe): paginación de MEXC (500 velas por solicitud), cambio de horario de las velas en 2018, sincronización de la bitácora en Drive, consola cp1252 de Windows, mínimo real de MEXC (1 USDT), falso positivo del antivirus.

## Limitaciones y trabajo futuro
- Los modelos tienen poca capacidad predictiva a un día: en BTC, la LSTM no supera al pronóstico cero. Las etiquetas «con ventaja» se basan en un solo periodo de prueba y **no garantizan resultados futuros**.
- Con velas diarias, el bot decide una vez al día; la compu debe estar encendida con `VigiaCripto.bat` abierto.
- El LLM local (CPU) tarda ~10–35 s por activo y en el replay no mejoró al modelo.
- Los modelos del laboratorio se entrenaron en CPU; el modelo con evidencia de T4 es el de BTCUSDT.
- Siguientes pasos: variables técnicas por activo, reentrenamiento periódico con prueba independiente, agente DQN/DDQN sobre el simulador, y avisos al celular por Telegram.

> Proyecto académico. No es asesoría financiera.
