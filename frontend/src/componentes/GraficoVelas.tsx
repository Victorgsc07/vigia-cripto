import { useState } from "react";
import type { DatosVelas } from "../tipos";
import { num, pct } from "../util";

const dia = (t: number) => new Date(t).toISOString().slice(0, 10);

/** Velas diarias en SVG con marcadores de compra (▲) y venta (▼) y tooltip al pasar el mouse. */
export function GraficoVelas({ datos }: { datos: DatosVelas }) {
  const [hover, setHover] = useState<number | null>(null);
  const v = datos.velas;
  if (v.length < 2) return <p className="tenue">Sin velas.</p>;
  const W = 900, H = 320, M = { i: 70, d: 12, a: 14, b: 26 };
  const min = Math.min(...v.map((x) => x.l)), max = Math.max(...v.map((x) => x.h));
  const ancho = (W - M.i - M.d) / v.length;
  const x = (i: number) => M.i + i * ancho + ancho / 2;
  const y = (p: number) => M.a + (1 - (p - min) / (max - min || 1)) * (H - M.a - M.b);
  const porDia = new Map(v.map((c, i) => [dia(c.t), i]));
  const decisiones = new Map(datos.decisiones.map((d) => [d.fecha_vela, d]));
  const marcas = datos.ordenes
    .map((o) => ({ ...o, i: porDia.get(o.fecha_ejecucion.slice(0, 10)) }))
    .filter((o) => o.i !== undefined) as (DatosVelas["ordenes"][number] & { i: number })[];
  const marcas_y = [min, (min + max) / 2, max];
  const h = hover !== null ? v[hover] : null;
  const dh = h ? decisiones.get(dia(h.t)) : undefined;
  return (
    <div className="grafico-velas">
      <svg viewBox={`0 0 ${W} ${H}`} onMouseLeave={() => setHover(null)} role="img" aria-label={`Velas diarias de ${datos.simbolo}`}>
        {marcas_y.map((p) => (
          <g key={p}>
            <line x1={M.i} x2={W - M.d} y1={y(p)} y2={y(p)} className="rejilla-linea" />
            <text x={M.i - 6} y={y(p) + 4} textAnchor="end" className="eje">{num(p)}</text>
          </g>
        ))}
        {v.map((c, i) => {
          const sube = c.c >= c.o;
          return (
            <g key={c.t} onMouseEnter={() => setHover(i)}>
              <rect x={x(i) - ancho / 2} y={M.a} width={ancho} height={H - M.a - M.b} fill="transparent" />
              <line x1={x(i)} x2={x(i)} y1={y(c.h)} y2={y(c.l)} className={sube ? "mecha sube" : "mecha baja"} />
              <rect x={x(i) - Math.max(1, ancho * 0.35)} width={Math.max(2, ancho * 0.7)}
                y={y(Math.max(c.o, c.c))} height={Math.max(1, Math.abs(y(c.o) - y(c.c)))}
                className={sube ? "cuerpo sube" : "cuerpo baja"} />
            </g>
          );
        })}
        {marcas.map((o, k) => {
          const compra = o.lado === "COMPRAR";
          const yy = compra ? y(v[o.i].l) + 14 : y(v[o.i].h) - 6;
          return <text key={k} x={x(o.i)} y={yy} textAnchor="middle" className={compra ? "marca compra" : "marca venta"}>
            {compra ? "▲" : "▼"}</text>;
        })}
        {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={M.a} y2={H - M.b} className="cursor" />}
        <text x={M.i} y={H - 6} className="eje">{dia(v[0].t)}</text>
        <text x={W - M.d} y={H - 6} textAnchor="end" className="eje">{dia(v[v.length - 1].t)}</text>
      </svg>
      <div className="leyenda">
        {h ? (
          <>
            <b>{dia(h.t)}</b> · A {num(h.o)} · Máx {num(h.h)} · Mín {num(h.l)} · C {num(h.c)}{" "}
            <span className={h.c >= h.o ? "pos" : "neg"}>({pct(100 * (h.c / h.o - 1))})</span>
            {dh && <> · pronóstico <b>{pct(100 * dh.pronostico, 3)}</b> · modelo {dh.senal_modelo} · LLM {dh.accion_llm} → {dh.accion_final}</>}
          </>
        ) : (
          <span className="tenue">Pasa el mouse sobre una vela · ▲ señal de compra · ▼ salida</span>
        )}
      </div>
    </div>
  );
}
