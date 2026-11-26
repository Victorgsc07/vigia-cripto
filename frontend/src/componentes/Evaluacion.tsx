import { useEffect, useState } from "react";
import { api } from "../api";
import type { Cuenta, Estado, MetricasEstrategia, Reporte } from "../tipos";

const n = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? "—" : v.toFixed(d));

/** Replay histórico (identificado como tal) y comparación: agente con LLM vs modelo sin LLM vs comprar y mantener. */
export function Evaluacion({ estado, alError }: { estado: Estado; alError: (m: string) => void }) {
  const [cuentas, setCuentas] = useState<Cuenta[]>([]);
  const [cuenta, setCuenta] = useState("live");
  const [reporte, setReporte] = useState<Reporte | null>(null);
  const [desde, setDesde] = useState("2025-10-01");
  const [hasta, setHasta] = useState("2025-11-15");
  const [maxCiclos, setMaxCiclos] = useState(30);
  const [simbolo, setSimbolo] = useState("");
  const [conLlm, setConLlm] = useState(true);
  const simbolos = Array.from(new Set(cuentas.map((c) => c.simbolo).filter(Boolean))) as string[];
  const enCurso = !!estado.replay?.en_curso;

  useEffect(() => {
    api.cuentas().then(setCuentas).catch((e) => alError(e.message));
  }, [estado.replay?.cuenta, alError]);

  useEffect(() => {
    api.reporte(cuenta).then(setReporte).catch((e) => alError(e.message));
  }, [cuenta, estado.ultimo_ciclo?.fecha_vela, estado.replay?.cuenta, alError]);

  async function lanzar() {
    try {
      await api.replay(desde, hasta, maxCiclos, simbolo || undefined, conLlm);
    } catch (e) {
      alError((e as Error).message);
    }
  }

  return (
    <section className="tarjeta ancha">
      <h2>Evaluación</h2>
      <div className="fila">
        <label>
          Cuenta
          <select value={cuenta} onChange={(e) => setCuenta(e.target.value)}>
            {cuentas.map((c) => (
              <option key={c.cuenta} value={c.cuenta}>
                {c.modo === "replay" ? "REPLAY · " : "EN VIVO · "}
                {c.cuenta}
              </option>
            ))}
          </select>
        </label>
        <span className="separador" />
        <label>Desde <input type="date" value={desde} onChange={(e) => setDesde(e.target.value)} /></label>
        <label>Hasta <input type="date" value={hasta} onChange={(e) => setHasta(e.target.value)} /></label>
        <label>Activo
          <select value={simbolo} onChange={(e) => setSimbolo(e.target.value)}>
            <option value="">{estado.simbolo} (principal)</option>
            {simbolos.filter((x) => x !== estado.simbolo).map((x) => <option key={x} value={x}>{x}</option>)}
          </select>
        </label>
        <label>Máx. ciclos <input type="number" min={1} max={conLlm ? 200 : 500} value={maxCiclos} onChange={(e) => setMaxCiclos(+e.target.value)} /></label>
        <label><input type="checkbox" checked={conLlm} onChange={(e) => setConLlm(e.target.checked)} /> con LLM</label>
        <button onClick={lanzar} disabled={enCurso || !estado.modelo.cargado}>{enCurso ? "Replay en curso…" : "Lanzar replay"}</button>
      </div>
      {estado.replay?.error && <p className="alerta">Replay: {estado.replay.error}</p>}
      {reporte?.estrategias ? (
        <>
          <p className="tenue">
            {reporte.ciclos} ciclos · {reporte.desde} → {reporte.hasta}. {reporte.nota}
          </p>
          <table>
            <thead>
              <tr>
                <th>Estrategia</th><th>Rend. neto %</th><th>Máx. drawdown %</th><th>Operaciones</th><th>Win rate %</th>
                <th>Latencia LLM (s)</th><th>Rechazadas</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(reporte.estrategias as Record<string, MetricasEstrategia>).map(([nombre, m]) => (
                <tr key={nombre}>
                  <td>{nombre}</td>
                  <td className={m["rendimiento_neto_%"] >= 0 ? "pos" : "neg"}>{n(m["rendimiento_neto_%"])}</td>
                  <td>{n(m["max_drawdown_%"])}</td>
                  <td>{m.operaciones_cerradas}</td>
                  <td>{n(m["win_rate_%"], 1)}</td>
                  <td>{n(m.latencia_media_llm_s)}</td>
                  <td>{m.acciones_rechazadas ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      ) : (
        <p className="tenue">{reporte?.mensaje ?? "Sin datos todavía."}</p>
      )}
    </section>
  );
}
