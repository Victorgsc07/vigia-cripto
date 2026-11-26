import type { PuntoPatrimonio } from "../tipos";

/** Rendimiento acumulado (%) de seguir las señales, en SVG. Se calcula desde la simulación interna; no muestra dinero. */
export function GraficoPatrimonio({ puntos, capital }: { puntos: PuntoPatrimonio[]; capital: number }) {
  if (puntos.length < 2) return <p className="tenue">La curva aparece a partir de la segunda señal.</p>;
  const W = 640, H = 200, M = { i: 56, d: 12, a: 12, b: 28 };
  const valores = puntos.map((p) => 100 * (p.patrimonio / capital - 1));
  const min = Math.min(0, ...valores), max = Math.max(0, ...valores);
  const rango = max - min || 1;
  const x = (i: number) => M.i + (i / (puntos.length - 1)) * (W - M.i - M.d);
  const y = (v: number) => M.a + (1 - (v - min) / rango) * (H - M.a - M.b);
  const ruta = valores.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const ultimo = valores[valores.length - 1];
  const f = (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(1)} %`;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="grafico" role="img" aria-label="Rendimiento acumulado de las señales">
      <line x1={M.i} x2={W - M.d} y1={y(0)} y2={y(0)} className="base" />
      <text x={M.i - 6} y={y(0) + 4} textAnchor="end" className="eje">0 %</text>
      {max > 0 && <text x={M.i - 6} y={y(max) + 4} textAnchor="end" className="eje">{f(max)}</text>}
      {min < 0 && <text x={M.i - 6} y={y(min) + 4} textAnchor="end" className="eje">{f(min)}</text>}
      <path d={ruta} className={ultimo >= 0 ? "linea sube" : "linea baja"} />
      <text x={M.i} y={H - 8} className="eje">{puntos[0].fecha.slice(0, 10)}</text>
      <text x={W - M.d} y={H - 8} textAnchor="end" className="eje">{puntos[puntos.length - 1].fecha.slice(0, 10)}</text>
    </svg>
  );
}
