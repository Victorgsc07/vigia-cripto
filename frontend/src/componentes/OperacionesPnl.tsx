import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../api";
import type { Cuenta, CuentaPnl, Estado, OperacionPnl, Pnl, PuntoPatrimonio } from "../tipos";
import { num, pct, signo, useOrden } from "../util";
import { GraficoPatrimonio } from "./GraficoPatrimonio";

const tipo = (c: { modo: string; nota?: string | null }) =>
  c.modo === "replay" ? (c.nota?.includes("solo modelo") ? "prueba histórica · modelo" : "prueba histórica · con LLM") : "en vivo";

/** Historial de señales (operaciones) y su resultado en %: cada compra señalada → su salida. Sin dinero. */
export function OperacionesPnl({ refresco, alError, cuentaInicial = "live", replay, todas }:
  { refresco: string | undefined; alError: (m: string) => void; cuentaInicial?: string; replay: Estado["replay"];
    todas: CuentaPnl[] }) {
  const [cuentas, setCuentas] = useState<Cuenta[]>([]);
  const [cuenta, setCuenta] = useState(cuentaInicial);
  useEffect(() => { setCuenta(cuentaInicial); }, [cuentaInicial]);
  const [pnl, setPnl] = useState<Pnl | null>(null);
  const [serie, setSerie] = useState<PuntoPatrimonio[]>([]);

  useEffect(() => {
    api.cuentas().then(setCuentas).catch((e) => alError(e.message));
  }, [refresco, alError]);

  useEffect(() => {
    Promise.all([api.pnl(cuenta), api.patrimonio(cuenta)])
      .then(([p, s]) => { setPnl(p); setSerie(s); })
      .catch((e) => { if (!(e instanceof ApiError && e.status === 404)) alError(e.message); });
  }, [cuenta, refresco, alError]);

  const extraer = useCallback((o: OperacionPnl, k: string) => (k === "pct" ? o.pnl_pct : k === "entrada" ? o.entrada : o.n), []);
  const { ordenadas, cabecera } = useOrden(pnl?.operaciones ?? [], "n", extraer);
  const extraerCta = useCallback((c: CuentaPnl, k: string) =>
    (k === "pnl" ? c.pnl_total_pct : k === "ops" ? c.operaciones_cerradas : k === "win" ? c.win_rate_pct : c.simbolo), []);
  const conDatos = todas.filter((c) => c.operaciones_cerradas > 0 || Math.abs(c.pnl_total) > 0.005);
  const orden = useOrden(conDatos, "pnl", extraerCta);
  const totalOps = conDatos.reduce((s, c) => s + c.operaciones_cerradas, 0);
  const enCurso = !!replay?.en_curso;
  const elegida = cuentas.find((c) => c.cuenta === cuenta);
  const ops = pnl?.operaciones ?? [];
  const mejor = ops.length ? Math.max(...ops.map((o) => o.pnl_pct)) : null;
  const peor = ops.length ? Math.min(...ops.map((o) => o.pnl_pct)) : null;

  async function generar() {
    try {
      await api.replayLaboratorio();
    } catch (e) {
      alError((e as Error).message);
    }
  }

  return (
    <>
      <section className="tarjeta ancha">
        <div className="fila entre">
          <h2>Historial de señales <span className="tenue">({conDatos.length} historiales · {totalOps} señales cerradas)</span></h2>
          <button onClick={generar} disabled={enCurso}
            title="Repite el periodo de prueba de cada activo con la regla de su modelo (sin LLM) y registra cada señal con su resultado">
            {enCurso && replay?.laboratorio ? `Calculando… ${replay.hechos ?? 0}/${replay.total ?? 0} ${replay.actual ?? ""}` :
              enCurso ? "Prueba histórica en curso…" : "Calcular señales de los 15 activos"}</button>
        </div>
        <p className="tenue">
          Una operación es una señal de compra y su salida (cuando el modelo deja de recomendar). El resultado es el cambio de
          precio entre ambas, en %; el acumulado encadena todas las señales. No se usa dinero real ni simulado en el panel.
        </p>
        {conDatos.length === 0 ? (
          <p className="tenue">Aún no hay señales cerradas. Pulsa «Calcular señales de los 15 activos» para repetir el periodo de prueba
            de cada activo con la regla de su modelo.</p>
        ) : (
          <div className="desplazable">
            <table className="interactiva">
              <thead><tr><th {...orden.cabecera("simbolo", "Activo")} /><th>Origen</th><th {...orden.cabecera("ops", "Señales")} />
                <th {...orden.cabecera("win", "Aciertos")} /><th {...orden.cabecera("pnl", "Resultado acumulado")} /></tr></thead>
              <tbody>
                {orden.ordenadas.map((c) => (
                  <tr key={c.cuenta} className={`clic ${c.cuenta === cuenta ? "elegida" : ""}`} onClick={() => setCuenta(c.cuenta)}>
                    <td><b>{c.simbolo.replace(/USDT$/, "")}</b></td>
                    <td className="tenue">{tipo(c)}</td>
                    <td>{c.operaciones_cerradas}</td><td>{c.win_rate_pct === null ? "—" : `${c.win_rate_pct} %`}</td>
                    <td className={signo(c.pnl_total_pct)}>{c.pnl_total_pct >= 0 ? "+" : ""}{c.pnl_total_pct.toFixed(2)} %</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="tarjeta ancha">
        <div className="fila entre">
          <h2>{elegida ? `${elegida.simbolo?.replace(/USDT$/, "") ?? ""} · ${tipo(elegida)}` : "Detalle"}</h2>
          <label>
            Historial{" "}
            <select value={cuenta} onChange={(e) => setCuenta(e.target.value)}>
              {cuentas.map((c) => (
                <option key={c.cuenta} value={c.cuenta}>{(c.simbolo ?? "").replace(/USDT$/, "")} · {tipo(c)} · {c.cuenta}</option>
              ))}
            </select>
          </label>
        </div>
        {!pnl ? <p className="tenue">Cargando…</p> : (
          <>
            <div className="kpis">
              <div><span>Resultado acumulado</span><b className={signo(pnl.pnl_total_pct)}>{pnl.pnl_total_pct >= 0 ? "+" : ""}{pnl.pnl_total_pct.toFixed(2)} %</b>
                <small>siguiendo todas las señales</small></div>
              <div><span>Señales cerradas</span><b>{pnl.operaciones_cerradas}</b><small>{pnl.ganadoras} acertadas · {pnl.perdedoras} falladas</small></div>
              <div><span>Aciertos</span><b>{pnl.win_rate_pct === null ? "—" : `${pnl.win_rate_pct.toFixed(1)} %`}</b><small>señales con resultado positivo</small></div>
              <div><span>Mejor / peor señal</span><b><span className="pos">{mejor === null ? "—" : `+${mejor.toFixed(1)}`}</span> / <span className="neg">{peor === null ? "—" : peor.toFixed(1)}</span></b>
                <small>en %</small></div>
              <div><span>Señal abierta</span>
                <b className={signo(pnl.posicion_abierta?.pnl_pct)}>{pnl.posicion_abierta ? pct(pnl.posicion_abierta.pnl_pct) : "ninguna"}</b>
                <small>{pnl.posicion_abierta ? `desde ${pnl.posicion_abierta.entrada} a ${num(pnl.posicion_abierta.precio_entrada)}` : "el modelo no recomienda comprar"}</small></div>
            </div>
            <GraficoPatrimonio puntos={serie} capital={pnl.capital_inicial} />
            <div className="desplazable">
              <table className="interactiva">
                <thead><tr><th {...cabecera("n", "#")} /><th {...cabecera("entrada", "Señal de compra")} /><th>Salida</th>
                  <th>Precio de entrada</th><th>Precio de salida</th><th {...cabecera("pct", "Resultado")} /></tr></thead>
                <tbody>
                  {ops.length === 0 && <tr><td colSpan={6} className="tenue">Sin señales cerradas en este historial.</td></tr>}
                  {ordenadas.map((o) => (
                    <tr key={o.n}>
                      <td>{o.n}</td><td>{o.entrada}</td><td>{o.salida}</td>
                      <td>{num(o.precio_entrada)}</td><td>{num(o.precio_salida)}</td>
                      <td className={signo(o.pnl_pct)}>{o.pnl_pct >= 0 ? "+" : ""}{o.pnl_pct.toFixed(2)} %</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>
    </>
  );
}
