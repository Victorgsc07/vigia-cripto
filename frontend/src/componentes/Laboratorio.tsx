import { useCallback, useMemo, useState } from "react";
import { api } from "../api";
import type { ActivoLab, Precio } from "../tipos";
import { num, pct, signo, useOrden } from "../util";

type Filtro = "todos" | "ventaja" | "comprar" | "avisos";

/** Laboratorio multi-activo: tabla ordenable y filtrable con precio en vivo. Clic en una fila → detalle del activo. */
export function Laboratorio({ activos, sinModelo, precios, replayEnCurso, alElegir, alError }: {
  activos: ActivoLab[]; sinModelo: string[]; precios: Record<string, Precio>; replayEnCurso: boolean;
  alElegir: (s: string) => void; alError: (m: string) => void;
}) {
  const [filtro, setFiltro] = useState<Filtro>("todos");
  const [buscar, setBuscar] = useState("");
  const [msg, setMsg] = useState<string | null>(null);

  const visibles = useMemo(() => activos.filter((a) =>
    (filtro === "todos" || (filtro === "ventaja" && a.modelo?.con_ventaja) ||
     (filtro === "comprar" && a.ultimo?.senal_modelo === "COMPRAR") || (filtro === "avisos" && a.ultima_oportunidad)) &&
    a.simbolo.includes(buscar.toUpperCase())), [activos, filtro, buscar]);

  const extraer = useCallback((a: ActivoLab, k: string) => {
    switch (k) {
      case "simbolo": return a.simbolo;
      case "precio": return precios[a.simbolo]?.precio;
      case "cambio": return precios[a.simbolo]?.cambio_pct;
      case "pronostico": return a.ultimo?.pronostico;
      case "ventaja": return a.modelo ? (a.modelo.con_ventaja ? 1 : 0) : null;
      case "regla": return a.modelo ? a.modelo.regla_te_pct - a.modelo.byh_te_pct : null;
      case "pnl": return a.pnl?.pnl_total_pct;
      default: return null;
    }
  }, [precios]);
  const { ordenadas, cabecera } = useOrden(visibles, "ventaja", extraer);

  async function replayRapido(a: ActivoLab) {
    if (!a.modelo) return;
    try {
      await api.replay(a.modelo.te_desde, a.modelo.te_hasta, 500, a.simbolo, false);
      setMsg(`Prueba histórica de ${a.simbolo} (${a.modelo.te_desde} → ${a.modelo.te_hasta}, solo regla del modelo). ` +
        "Al terminar, ábrelo en «Historial de señales» o en el detalle del activo.");
    } catch (e) {
      alError((e as Error).message);
    }
  }

  async function escanear() {
    try {
      const r = await api.escanear();
      setMsg(`Revisando ${r.activos} activos en segundo plano (≈10–35 s por activo con el LLM local).`);
    } catch (e) {
      alError((e as Error).message);
    }
  }

  const conVentaja = activos.filter((a) => a.modelo?.con_ventaja).length;
  return (
    <section className="tarjeta ancha">
      <div className="fila entre">
        <h2>Laboratorio de activos <span className="tenue">· {activos.length} activos · {conVentaja} con ventaja</span></h2>
        <div className="fila">
          <input placeholder="Buscar…" value={buscar} onChange={(e) => setBuscar(e.target.value)} style={{ width: 110 }} />
          {([["todos", "Todos"], ["ventaja", "Con ventaja"], ["comprar", "Señal COMPRAR"], ["avisos", "Con avisos"]] as [Filtro, string][])
            .map(([k, t]) => <button key={k} className={filtro === k ? "chip activo" : "chip"} onClick={() => setFiltro(k)}>{t}</button>)}
          <button className="secundario" onClick={escanear}>Escanear ahora</button>
        </div>
      </div>
      <p className="tenue">
        Cada activo tiene su modelo (TR/VA/TE 70/15/15, LSTM(16) × 3 semillas), su historial de señales y sus avisos.
        «Con ventaja»: en su periodo de prueba la LSTM tuvo menor RMSE que el pronóstico cero y la regla rindió más que
        comprar y mantener. Clic en una fila para ver el detalle. Resultados pasados no garantizan los futuros.
      </p>
      {msg && <p className="pos">{msg}</p>}
      {sinModelo.length > 0 && <p className="tenue">Sin modelo todavía: {sinModelo.join(", ")} (herramientas → entrenar_activos.bat).</p>}
      <div className="desplazable alto">
        <table className="interactiva">
          <thead>
            <tr>
              <th {...cabecera("simbolo", "Activo")} />
              <th {...cabecera("precio", "Precio")} />
              <th {...cabecera("cambio", "24 h")} />
              <th {...cabecera("pronostico", "Pronóstico t+1")} />
              <th>Modelo / LLM</th>
              <th {...cabecera("ventaja", "Calidad")} />
              <th {...cabecera("regla", "Prueba: regla vs C&M", "Diferencia entre la regla del modelo y comprar y mantener en el periodo de prueba")} />
              <th {...cabecera("pnl", "Señales en vivo")} />
              <th>Aviso</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {ordenadas.length === 0 && <tr><td colSpan={10} className="tenue">Ningún activo cumple el filtro.</td></tr>}
            {ordenadas.map((a) => {
              const p = precios[a.simbolo];
              return (
                <tr key={a.simbolo} onClick={() => alElegir(a.simbolo)} className="clic">
                  <td><strong>{a.simbolo.replace(/USDT$/, "")}</strong><span className="tenue">/USDT</span>
                    {a.principal && <span className="insignia mini">oficial</span>}</td>
                  <td>{p ? num(p.precio) : "…"}</td>
                  <td className={signo(p?.cambio_pct)}>{p ? pct(p.cambio_pct) : ""}</td>
                  <td className={signo(a.ultimo?.pronostico)}>{a.ultimo ? pct(100 * a.ultimo.pronostico, 3) : "—"}
                    {a.ultimo && <div className="tenue mini-txt">vela {a.ultimo.fecha_vela}</div>}</td>
                  <td>{a.ultimo ? `${a.ultimo.senal_modelo} / ${a.ultimo.accion_llm}` : "—"}</td>
                  <td>{a.modelo ? <span className={`insignia ${a.modelo.con_ventaja ? "corriendo" : "detenido"}`}>
                    {a.modelo.con_ventaja ? "con ventaja" : "sin ventaja"}</span> : "—"}</td>
                  <td>{a.modelo ? <><span className={signo(a.modelo.regla_te_pct)}>{pct(a.modelo.regla_te_pct, 1)}</span>
                    <span className="tenue"> vs {pct(a.modelo.byh_te_pct, 1)}</span></> : "—"}</td>
                  <td className={signo(a.pnl?.pnl_total)}>{a.pnl && (a.pnl.operaciones_cerradas > 0 || Math.abs(a.pnl.pnl_total) > 0.005) ? `${pct(a.pnl.pnl_total_pct)} · ${a.pnl.operaciones_cerradas}` : "—"}</td>
                  <td>{a.ultima_oportunidad ? <span className="insignia corriendo">{a.ultima_oportunidad.fecha_vela}</span> : "—"}</td>
                  <td onClick={(e) => e.stopPropagation()}>
                    <button className="secundario" disabled={!a.modelo || replayEnCurso} onClick={() => replayRapido(a)}
                      title="Repite su periodo de prueba con la regla del modelo (sin LLM): genera su historial de señales">Prueba histórica</button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
