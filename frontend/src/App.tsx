import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, fijarSesion } from "./api";
import { DetalleActivo } from "./componentes/DetalleActivo";
import { Evaluacion } from "./componentes/Evaluacion";
import { Laboratorio } from "./componentes/Laboratorio";
import { Login } from "./componentes/Login";
import { MapaSenales } from "./componentes/MapaSenales";
import { RankingCuentas } from "./componentes/RankingCuentas";
import { RedNeuronal } from "./componentes/RedNeuronal";
import { OperacionesPnl } from "./componentes/OperacionesPnl";
import { Oportunidades } from "./componentes/Oportunidades";
import { Ticker } from "./componentes/Ticker";
import type { ActivoLab, Cuenta, CuentaPnl, Decision, ErrorRegistro, Estado, Limites, Precio, Senal } from "./tipos";
import { num, pct, signo, useOrden } from "./util";

type Pestana = "resumen" | "laboratorio" | "activo" | "red" | "pnl" | "avisos" | "evaluacion" | "bitacora";

export default function App() {
  const [usuario, setUsuario] = useState<string | null>(null);
  const salir = useCallback(() => {
    fijarSesion(null);
    setUsuario(null);
  }, []);
  if (!usuario)
    return <Login alEntrar={(t, u) => { fijarSesion(t, salir); setUsuario(u); }} />;
  return <Panel usuario={usuario} salir={salir} />;
}

function Panel({ usuario, salir }: { usuario: string; salir: () => void }) {
  const [estado, setEstado] = useState<Estado | null>(null);
  const [decisiones, setDecisiones] = useState<Decision[]>([]);
  const [errores, setErrores] = useState<ErrorRegistro[]>([]);
  const [activos, setActivos] = useState<ActivoLab[]>([]);
  const [sinModelo, setSinModelo] = useState<string[]>([]);
  const [cuentas, setCuentas] = useState<Cuenta[]>([]);
  const [precios, setPrecios] = useState<Record<string, Precio>>({});
  const [actualizado, setActualizado] = useState(0);
  const [aviso, setAviso] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [limites, setLimites] = useState<Limites | null>(null);
  const [pestana, setPestana] = useState<Pestana>("resumen");
  const [elegido, setElegido] = useState<string | null>(null);
  const [senales, setSenales] = useState<Senal[]>([]);
  const [cargandoSenales, setCargandoSenales] = useState(true);
  const [ranking, setRanking] = useState<CuentaPnl[]>([]);
  const [cuentaPnl, setCuentaPnl] = useState("live");

  const alError = useCallback((m: string) => setAviso(m), []);

  const refrescar = useCallback(async () => {
    try {
      const [e, d, er, a, cu, rk] = await Promise.all([api.estado(), api.decisiones(), api.errores(),
        api.activos(), api.cuentas(), api.pnlResumen()]);
      setEstado(e); setDecisiones(d); setErrores(er); setActivos(a.activos); setSinModelo(a.sin_modelo);
      setCuentas(cu); setRanking(rk);
      setLimites((actual) => actual ?? e.limites);
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 404)) setAviso((err as Error).message);
    }
  }, []);

  const refrescarPrecios = useCallback(async () => {
    try {
      const r = await api.precios();
      setPrecios(r.precios);
      setActualizado(r.actualizado);
    } catch { /* sin internet: se conservan los últimos precios */ }
  }, []);

  const refrescarSenales = useCallback(async () => {
    try {
      const r = await api.senales();
      setSenales(r.senales);
    } catch { /* se reintenta en el siguiente ciclo */ } finally {
      setCargandoSenales(false);
    }
  }, []);

  useEffect(() => {
    refrescar();
    refrescarPrecios();
    refrescarSenales();
    const a = setInterval(refrescar, 10_000), b = setInterval(refrescarPrecios, 15_000), c = setInterval(refrescarSenales, 300_000);
    return () => { clearInterval(a); clearInterval(b); clearInterval(c); };
  }, [refrescar, refrescarPrecios, refrescarSenales]);

  async function accion(fn: () => Promise<unknown>, confirmar?: string) {
    if (confirmar && !window.confirm(confirmar)) return;
    setOcupado(true);
    setAviso(null);
    try {
      await fn();
    } catch (err) {
      setAviso((err as Error).message);
    } finally {
      setOcupado(false);
      refrescar();
    }
  }

  const elegir = useCallback((s: string) => { setElegido(s); setPestana("activo"); }, []);
  const verCuenta = useCallback((cta: string) => { setCuentaPnl(cta); setPestana("pnl"); }, []);
  const extraerDec = useCallback((d: Decision, k: string) => (k === "pronostico" ? d.pronostico : k === "cierre" ? d.cierre : d.fecha_vela), []);
  const ordenDec = useOrden(decisiones, "fecha", extraerDec);
  const orden = useMemo(() => activos.map((a) => a.simbolo), [activos]);

  if (!estado) return <div className="cargando">Cargando…</div>;
  const u = estado.ultimo_ciclo, ag = estado.agente;
  const corriendo = ag.estado === "corriendo";
  const refresco = `${u?.fecha_vela ?? ""}|${estado.replay?.cuenta ?? ""}|${estado.replay?.en_curso ?? ""}|${activos.map((a) => a.ultimo?.fecha_vela).join()}`;
  const activo = activos.find((a) => a.simbolo === elegido) ?? null;
  const avisosHoy = activos.filter((a) => a.ultima_oportunidad).length;

  const pestanas: [Pestana, string][] = [
    ["resumen", "Resumen"], ["laboratorio", `Laboratorio (${activos.length})`],
    ...(activo ? [["activo", activo.simbolo.replace(/USDT$/, "")] as [Pestana, string]] : []),
    ["red", "Cómo decide"], ["pnl", "Historial de señales"], ["avisos", `Avisos${avisosHoy ? ` (${avisosHoy})` : ""}`],
    ["evaluacion", "Evaluación"], ["bitacora", `Bitácora (${errores.length})`],
  ];

  return (
    <div className="app">
      <header>
        <div>
          <span className="marca">Vigía Cripto</span>
          <span className="lema">Asesor y laboratorio de {activos.length} criptoactivos con datos reales de MEXC</span>
        </div>
        <div className="fila">
          <span className={`insignia ${ag.estado}`}>{ag.estado.toUpperCase()}</span>
          <span className="tenue">{usuario}</span>
          <button className="secundario" onClick={salir}>Salir</button>
        </div>
      </header>

      <Ticker precios={precios} orden={orden} alElegir={elegir} actualizado={actualizado} />

      {aviso && <div className="alerta" onClick={() => setAviso(null)}>{aviso} <span className="tenue">(clic para cerrar)</span></div>}
      {!estado.modelo.cargado && <div className="alerta">Modelo no cargado: {estado.modelo.error}</div>}

      <section className="controles tarjeta ancha">
        <div>
          <p><strong>Estado:</strong> {ag.motivo}</p>
          <p className="tenue">Desde {ag.desde}, por {ag.por}. Última revisión: {estado.ultima_revision ?? "—"}.
            Los controles aplican a los {activos.length} activos.</p>
        </div>
        <div className="fila">
          <button disabled={ocupado || corriendo || !estado.modelo.cargado} onClick={() => accion(() => api.control("iniciar"))}>Iniciar</button>
          <button disabled={ocupado || !corriendo} className="secundario" onClick={() => accion(() => api.control("pausar"))}>Pausar</button>
          <button disabled={ocupado || ag.estado === "detenido"} className="peligro" onClick={() => accion(() => api.control("detener"))}>Detener</button>
          <button disabled={ocupado || !corriendo} className="secundario" onClick={() => accion(() => api.ciclo())}>Revisar vela ahora</button>
        </div>
      </section>

      <nav className="pestanas">
        {pestanas.map(([k, t]) => (
          <button key={k} className={pestana === k ? "pestana activa" : "pestana"} onClick={() => setPestana(k)}>{t}</button>
        ))}
      </nav>

      {pestana === "resumen" && (
        <>
          <MapaSenales senales={senales} activos={activos} alElegir={elegir} cargando={cargandoSenales} />
          <div className="rejilla dos">
            <RankingCuentas cuentas={ranking} alElegir={verCuenta} />
            <Oportunidades refresco={refresco} alError={alError} compacto />
          </div>
          <div className="rejilla">
            <section className="tarjeta clic" onClick={() => elegir(estado.simbolo)}>
              <h2>Mercado y pronóstico · {estado.simbolo}</h2>
              <dl>
                <dt>Fecha de datos (vela cerrada)</dt><dd>{u?.fecha_vela ?? "—"}</dd>
                <dt>Cierre</dt><dd>{u?.cierre != null ? `${num(u.cierre)} USDT` : "—"}</dd>
                <dt>Pronóstico rendimiento t+1</dt><dd className={signo(u?.pronostico)}>{u ? pct(100 * u.pronostico, 3) : "—"}</dd>
                <dt>Señal del modelo</dt><dd>{u?.senal_modelo ?? "—"}</dd>
                <dt>Modelo</dt><dd className="tenue">{estado.modelo.version ?? "—"}</dd>
              </dl>
              <h3>Indicadores</h3>
              <dl className="compacto">
                <dt>Dist. SMA20</dt><dd>{u?.indicadores?.dist_sma20 != null ? pct(100 * u.indicadores.dist_sma20) : "—"}</dd>
                <dt>Volatilidad 20</dt><dd>{u?.indicadores?.vol20 != null ? pct(100 * u.indicadores.vol20) : "—"}</dd>
                <dt>RSI 14</dt><dd>{u?.indicadores?.rsi14?.toFixed(1) ?? "—"}</dd>
                <dt>MACD / cierre</dt><dd>{u?.indicadores?.macd_rel != null ? pct(100 * u.indicadores.macd_rel, 3) : "—"}</dd>
              </dl>
            </section>
            <section className="tarjeta">
              <h2>Decisión</h2>
              <dl>
                <dt>Acción propuesta (LLM)</dt><dd><strong>{u?.accion_llm ?? "—"}</strong></dd>
                <dt>Motivo</dt><dd className="motivo">{u?.justificacion ?? "—"}</dd>
                <dt>Estado de riesgo</dt>
                <dd className={u ? (u.aprobada ? "pos" : "neg") : ""}>{u ? (u.aprobada ? "Aprobada" : "Rechazada") : "—"} · {u?.accion_final ?? ""}</dd>
                <dd className="tenue">{u?.motivos?.join(" · ")}</dd>
                <dt>Latencia del LLM</dt><dd>{u?.latencia_llm_s ? `${u.latencia_llm_s.toFixed(1)} s` : "—"} · {estado.llm.modelo} (local)</dd>
              </dl>
            </section>

          </div>
        </>
      )}

      {pestana === "laboratorio" && (
        <Laboratorio activos={activos} sinModelo={sinModelo} precios={precios} replayEnCurso={!!estado.replay?.en_curso}
          alElegir={elegir} alError={alError} />
      )}

      {pestana === "activo" && activo && (
        <DetalleActivo activo={activo} precio={precios[activo.simbolo]} cuentas={cuentas} replayEnCurso={!!estado.replay?.en_curso}
          refresco={refresco} alError={alError} alCerrar={() => { setElegido(null); setPestana("laboratorio"); }} />
      )}

      {pestana === "red" && activos.length > 0 && (
        <RedNeuronal activos={activos} inicial={elegido ?? estado.simbolo} alError={alError} />
      )}

      {pestana === "pnl" && <OperacionesPnl refresco={refresco} alError={alError} cuentaInicial={cuentaPnl}
        replay={estado.replay} todas={ranking} />}

      {pestana === "avisos" && <Oportunidades refresco={refresco} alError={alError} />}

      {pestana === "evaluacion" && (
        <>
          <Evaluacion estado={estado} alError={alError} />
          <section className="tarjeta ancha">
          <h2>Reglas de riesgo (las aplica el código; el LLM no puede cambiarlas)</h2>
              {limites && (
                <div className="riesgo">
                  <label>Exposición máx. <input type="number" step="0.05" value={limites.max_exposicion} disabled={corriendo}
                    onChange={(e) => setLimites({ ...limites, max_exposicion: +e.target.value })} /></label>
                  <label>Pérdida diaria máx. <input type="number" step="0.01" value={limites.perdida_diaria_max} disabled={corriendo}
                    onChange={(e) => setLimites({ ...limites, perdida_diaria_max: +e.target.value })} /></label>
                  <label>Antigüedad máx. (h) <input type="number" value={limites.antiguedad_max_horas} disabled={corriendo}
                    onChange={(e) => setLimites({ ...limites, antiguedad_max_horas: +e.target.value })} /></label>
                  <label>Deslizamiento (bps) <input type="number" value={limites.deslizamiento_bps} disabled={corriendo}
                    onChange={(e) => setLimites({ ...limites, deslizamiento_bps: +e.target.value })} /></label>
                  <button className="secundario" disabled={corriendo || ocupado}
                    onClick={() => accion(async () => setLimites(await api.guardarRiesgo(limites)))}>Guardar límites</button>
                  {corriendo && <p className="tenue">Pausa o detén el agente para cambiarlos.</p>}
                </div>
              )}
          </section>
          <section className="tarjeta ancha">
            <h2>Decisiones en vivo · {estado.simbolo}</h2>
            <div className="desplazable">
              <table className="interactiva">
                <thead><tr><th {...ordenDec.cabecera("fecha", "Vela")} /><th {...ordenDec.cabecera("cierre", "Cierre")} />
                  <th {...ordenDec.cabecera("pronostico", "Pronóstico")} /><th>Modelo</th><th>LLM</th><th>Final</th><th>Riesgo</th><th>Justificación</th></tr></thead>
                <tbody>
                  {ordenDec.ordenadas.map((d) => (
                    <tr key={d.id}>
                      <td>{d.fecha_vela}</td><td>{num(d.cierre)}</td><td className={signo(d.pronostico)}>{pct(100 * d.pronostico, 3)}</td>
                      <td>{d.senal_modelo}</td><td>{d.accion_llm}</td><td>{d.accion_final}</td>
                      <td className={d.aprobada ? "pos" : "neg"} title={d.motivos_riesgo}>{d.aprobada ? "OK" : "Rechazada"}</td>
                      <td className="motivo">{d.justificacion}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}

      {pestana === "bitacora" && (
        <div className="rejilla">
          <section className="tarjeta ancha">
            <h2>Bitácora de errores y controles</h2>
            <div className="desplazable alto">
              <table>
                <thead><tr><th>Fecha</th><th>Cuenta</th><th>Tipo</th><th>Mensaje</th><th>Acción</th></tr></thead>
                <tbody>
                  {errores.map((e) => (
                    <tr key={e.id}><td>{e.creado.slice(0, 16)}</td><td className="tenue">{e.cuenta ?? ""}</td><td><code>{e.tipo}</code></td>
                      <td>{e.mensaje}</td><td className="tenue">{e.accion}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

        </div>
      )}
    </div>
  );
}
