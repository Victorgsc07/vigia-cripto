import type { Precio } from "../tipos";
import { num, pct } from "../util";

/** Cinta de precios en vivo (MEXC, datos públicos). Clic en un activo → su detalle. */
export function Ticker({ precios, orden, alElegir, actualizado }:
  { precios: Record<string, Precio>; orden: string[]; alElegir: (s: string) => void; actualizado: number }) {
  if (!orden.length) return null;
  return (
    <div className="ticker" title={actualizado ? `Actualizado ${new Date(actualizado * 1000).toLocaleTimeString("es-MX")}` : ""}>
      <span className="vivo">En vivo</span>
      {orden.map((s) => {
        const p = precios[s];
        return (
          <button key={s} className="tick" onClick={() => alElegir(s)}>
            <b>{s.replace(/USDT$/, "")}</b>
            <span>{p ? num(p.precio) : "…"}</span>
            <span className={p && (p.cambio_pct ?? 0) >= 0 ? "pos" : "neg"}>{p ? pct(p.cambio_pct) : ""}</span>
          </button>
        );
      })}
    </div>
  );
}
