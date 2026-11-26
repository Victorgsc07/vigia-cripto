import { useEffect, useState } from "react";
import { api } from "../api";
import type { ActivoLab, Cuenta, DatosVelas, Pnl, Precio } from "../tipos";
import { GraficoVelas } from "./GraficoVelas";
import { num, pct, signo } from "../util";

/** Detalle de un activo: precio en vivo, velas con compras/ventas, pronóstico, calidad del modelo y PnL de la cuenta elegida. */
export function DetalleActivo({ activo, precio, cuentas, replayEnCurso, refresco, alError, alCerrar }: {
  activo: ActivoLab; precio: Precio | undefined; cuentas: Cuenta[]; replayEnCurso: boolean; refresco: string;
  alError: (m: string) => void; alCerrar: () => void;
}) {
  const propias = cuentas.filter((c) => c.simbolo === activo.simbolo);
  const [cuenta, setCuenta] = useState(activo.cuenta);
  const [dias, setDias] = useState(120);
  const [datos, setDatos] = useState<DatosVelas | null>(null);
  const [pnl, setPnl] = useState<Pnl | null>(null);

  useEffect(() => { setCuenta(activo.cuenta); }, [activo.cuenta]);

  useEffect(() => {
    let vivo = true;
    Promise.all([api.velas(activo.simbolo, dias, cuenta), api.pnl(cuenta)])
      .then(([v, p]) => { if (vivo) { setDatos(v); setPnl(p); } })
      .catch((e) => alError((e as Error).message));
    return () => { vivo = false; };
  }, [activo.simbolo, cuenta, dias, refresco, alError]);

  const m = datos?.metricas as Record<string, any> | null | undefined;  // eslint-disable-line @typescript-eslint/no-explicit-any
  const u = activo.ultimo;
  async function replay() {
    if (!activo.modelo) return;
    try {
      await api.replay(activo.modelo.te_desde, activo.modelo.te_hasta, 500, activo.simbolo, false);
    } catch (e) {
      alError((e as Error).message);
    }
  }

  return (
    <section className="tarjeta ancha detalle">
      <div className="fila entre">
        <h2>
          {activo.simbolo.replace(/USDT$/, "")}<span className="tenue">/USDT</span>{" "}
          <span className="grande">{precio ? num(precio.precio) : "…"}</span>{" "}
          <span className={signo(precio?.cambio_pct)}>{precio ? pct(precio.cambio_pct) : ""}</span>
          <span className="tenue"> 24 h</span>
        </h2>
        <div className="fila">
          <label>Historial
            <select value={cuenta} onChange={(e) => setCuenta(e.target.value)}>
              {propias.map((c) => <option key={c.cuenta} value={c.cuenta}>{c.modo === "replay" ? "Prueba histórica · " : "En vivo · "}{c.cuenta}</option>)}
            </select>
          </label>
          {[60, 120, 250, 500].map((d) => <button key={d} className={dias === d ? "chip activo" : "chip"} onClick={() => setDias(d)}>{d} d</button>)}
          <button className="secundario" disabled={!activo.modelo || replayEnCurso} onClick={replay}>Prueba histórica</button>
          <button className="secundario" onClick={alCerrar}>✕</button>
        </div>
      </div>

      <div className="kpis">
        <div><span>Pronóstico t+1</span><b className={signo(u?.pronostico)}>{u ? pct(100 * u.pronostico, 3) : "—"}</b>
          <small>{u ? `vela ${u.fecha_vela}` : "sin ciclo en vivo aún"}</small></div>
        <div><span>Modelo → LLM → riesgo</span><b>{u ? `${u.senal_modelo} → ${u.accion_llm}` : "—"}</b>
          <small>{u ? `final: ${u.accion_final} (${u.aprobada ? "aprobada" : "rechazada"})` : ""}</small></div>
        <div><span>Calidad del modelo</span>
          <b className={activo.modelo?.con_ventaja ? "pos" : ""}>{activo.modelo ? (activo.modelo.con_ventaja ? "con ventaja" : "sin ventaja") : "—"}</b>
          <small>{activo.modelo ? `RMSE TE ${pct(100 * activo.modelo.rmse_te_lstm, 3)} vs cero ${pct(100 * activo.modelo.rmse_te_cero, 3)}` : ""}</small></div>
        <div><span>Prueba: regla vs C&M</span>
          <b className={signo(activo.modelo?.regla_te_pct)}>{activo.modelo ? pct(activo.modelo.regla_te_pct, 1) : "—"}</b>
          <small>{activo.modelo ? `comprar y mantener ${pct(activo.modelo.byh_te_pct, 1)}` : ""}</small></div>
        <div><span>Resultado de las señales</span><b className={signo(pnl?.pnl_total_pct)}>{pnl ? pct(pnl.pnl_total_pct) : "—"}</b>
          <small>{pnl ? `${pnl.operaciones_cerradas} señales · ${pnl.win_rate_pct ?? "—"} % aciertos` : ""}</small></div>
      </div>

      {datos ? <GraficoVelas datos={datos} /> : <p className="tenue">Cargando velas de MEXC…</p>}

      {m && (
        <p className="tenue">
          Modelo {String(m.version_modelo ?? activo.version_modelo)} · {String(m.dispositivo ?? "")} · datos {String(m.desde ?? "")} → {String(m.hasta ?? "")}
          {m.particiones ? ` · TR/VA/TE ${m.particiones.TR}/${m.particiones.VA}/${m.particiones.TE}` : ""}
          {m.desviacion_pred_vs_y_TE !== undefined ? ` · dispersión del pronóstico ${pct(100 * Number(m.desviacion_pred_vs_y_TE), 1)} de la real` : ""}
        </p>
      )}

      {pnl && pnl.operaciones.length > 0 && (
        <div className="desplazable">
          <table>
            <thead><tr><th>#</th><th>Señal de compra</th><th>Salida</th><th>Precio de entrada</th><th>Precio de salida</th><th>Resultado</th></tr></thead>
            <tbody>
              {pnl.operaciones.map((o) => (
                <tr key={o.n}><td>{o.n}</td><td>{o.entrada}</td><td>{o.salida}</td><td>{num(o.precio_entrada)}</td>
                  <td>{num(o.precio_salida)}</td><td className={signo(o.pnl_pct)}>{pct(o.pnl_pct)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
