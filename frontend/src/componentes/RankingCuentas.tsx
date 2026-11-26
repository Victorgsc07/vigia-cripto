import type { CuentaPnl } from "../tipos";
import { signo } from "../util";

/** Resultado (%) de seguir las señales de cada activo, de mejor a peor. Sin dinero. */
export function RankingCuentas({ cuentas, alElegir }: { cuentas: CuentaPnl[]; alElegir: (cuenta: string) => void }) {
  const conMovimiento = cuentas.filter((c) => c.operaciones_cerradas > 0 || Math.abs(c.pnl_total) > 0.005)
    .sort((a, b) => b.pnl_total_pct - a.pnl_total_pct).slice(0, 8);
  const tope = Math.max(1, ...conMovimiento.map((c) => Math.abs(c.pnl_total_pct)));
  return (
    <section className="tarjeta">
      <h2>Resultado de las señales</h2>
      {conMovimiento.length === 0 ? (
        <p className="tenue">Todavía no hay señales cerradas. En «Historial de señales» pulsa «Calcular señales de los 15 activos».</p>
      ) : (
        <ul className="ranking">
          {conMovimiento.map((c) => {
            const ancho = (50 * Math.abs(c.pnl_total_pct)) / tope;
            return (
              <li key={c.cuenta} className="clic" onClick={() => alElegir(c.cuenta)}>
                <span><b>{c.simbolo.replace(/USDT$/, "")}</b> <span className="tenue">{c.operaciones_cerradas} señales
                  {c.win_rate_pct !== null ? ` · ${c.win_rate_pct} % aciertos` : ""}{c.modo === "replay" ? " · prueba histórica" : " · en vivo"}</span></span>
                <b className={signo(c.pnl_total_pct)}>{c.pnl_total_pct >= 0 ? "+" : ""}{c.pnl_total_pct.toFixed(2)} %</b>
                <div className="barra"><i style={{ left: c.pnl_total_pct >= 0 ? "50%" : `${50 - ancho}%`, width: `${ancho}%`,
                  background: c.pnl_total_pct >= 0 ? "var(--sube)" : "var(--baja)" }} /></div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
