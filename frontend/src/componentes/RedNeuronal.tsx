import { useEffect, useState } from "react";
import { api } from "../api";
import type { ActivoLab, DatosRed } from "../tipos";
import { pct } from "../util";

/** Azul = activación positiva, violeta = negativa; la intensidad es la magnitud (−1…1). Verde/rojo quedan para sube/baja. */
function color(v: number, escala = 1): string {
  const t = Math.max(-1, Math.min(1, v / escala));
  const a = Math.abs(t);
  return t >= 0 ? `rgba(31, 79, 163, ${0.08 + 0.85 * a})` : `rgba(122, 75, 150, ${0.08 + 0.85 * a})`;
}
function colorRend(r: number): string {
  const a = Math.min(1, Math.abs(r) / 0.04);
  return r >= 0 ? `rgba(19, 138, 94, ${0.15 + 0.8 * a})` : `rgba(200, 56, 75, ${0.15 + 0.8 * a})`;
}

/** Mapa neuronal: lo que la red ve (20 días), cómo cambia su memoria, sus capas y la decisión final. Valores reales. */
export function RedNeuronal({ activos, inicial, alError }: { activos: ActivoLab[]; inicial: string; alError: (m: string) => void }) {
  const [simbolo, setSimbolo] = useState(inicial);
  const [semilla, setSemilla] = useState(0);
  const [datos, setDatos] = useState<DatosRed | null>(null);
  const [dia, setDia] = useState(19);
  const [foco, setFoco] = useState<string | null>(null);

  useEffect(() => {
    let vivo = true;
    setDatos(null);
    api.red(simbolo).then((d) => { if (vivo) { setDatos(d); setDia(19); } }).catch((e) => alError((e as Error).message));
    return () => { vivo = false; };
  }, [simbolo, alError]);

  const s = datos?.semillas[semilla];
  const W = 1000, H = 430;
  // geometría
  const x0 = 70, celda = 26, yIn = 40, yMem = 96, alto = 15;
  const xF = x0 + 20 * celda + 70, xD = xF + 130, xO = xD + 120, xP = xO + 110;
  const yNodo = (i: number, n: number) => yMem + (i + 0.5) * ((16 * alto) / n);

  return (
    <section className="tarjeta ancha">
      <div className="fila entre">
        <h2>Cómo decide el modelo</h2>
        <div className="fila">
          <label>Activo
            <select value={simbolo} onChange={(e) => setSimbolo(e.target.value)}>
              {activos.map((a) => <option key={a.simbolo} value={a.simbolo}>{a.simbolo}</option>)}
            </select>
          </label>
          {[0, 1, 2].map((k) => <button key={k} className={semilla === k ? "chip activo" : "chip"} onClick={() => setSemilla(k)}>Red {k + 1}</button>)}
        </div>
      </div>
      <p className="tenue">
        Valores reales con la última vela cerrada de MEXC. La red lee 20 rendimientos diarios en orden, los acumula en la
        memoria de una LSTM de 16 neuronas, los resume en 8 neuronas y produce un pronóstico. Se promedian 3 redes entrenadas
        con distinta semilla. Pasa el mouse sobre cualquier elemento o mueve el día para recorrer la memoria.
      </p>
      {!datos || !s ? <p className="tenue">Calculando la red de {simbolo}…</p> : (
        <>
          <svg viewBox={`0 0 ${W} ${H}`} className="red" role="img" aria-label={`Red neuronal de ${simbolo}`} onMouseLeave={() => setFoco(null)}>
            {/* títulos de columnas */}
            <text x={x0} y={18} className="titulo-capa">Entrada: rendimiento de cada día (t−19 → t)</text>
            <text x={x0} y={yMem - 10} className="titulo-capa">Memoria de la LSTM (16 neuronas × 20 días)</text>
            <text x={xF} y={yMem - 10} className="titulo-capa" textAnchor="middle">LSTM</text>
            <text x={xD} y={yMem - 10} className="titulo-capa" textAnchor="middle">Densa (8)</text>
            <text x={xO} y={yMem - 10} className="titulo-capa" textAnchor="middle">Salida</text>

            {/* entradas */}
            {datos.entradas.rendimientos.map((r, t) => (
              <g key={`in${t}`} onMouseEnter={() => { setDia(t); setFoco(`Día t−${19 - t}: rendimiento ${pct(100 * r, 2)} (escalado ${datos.entradas.escaladas[t]})`); }}>
                <rect x={x0 + t * celda + 2} y={yIn} width={celda - 4} height={26} rx={3} fill={colorRend(r)}
                  stroke={t === dia ? "var(--tinta)" : "none"} strokeWidth={2} />
                {t % 2 === 1 && <text x={x0 + t * celda + celda / 2} y={yIn + 40} className="eje" textAnchor="middle">{t === 19 ? "t" : `t−${19 - t}`}</text>}
              </g>
            ))}

            {/* memoria: 16 × 20 */}
            {s.lstm.memoria.map((h, t) => h.map((v, j) => (
              <rect key={`m${t}-${j}`} x={x0 + t * celda + 2} y={yMem + j * alto + 1} width={celda - 4} height={alto - 2} rx={2}
                fill={color(v)} opacity={t <= dia ? 1 : 0.15}
                onMouseEnter={() => { setDia(t); setFoco(`Neurona LSTM ${j + 1}, día t−${19 - t}: h = ${v.toFixed(3)}`); }} />
            )))}
            <rect x={x0 + dia * celda} y={yMem - 2} width={celda} height={16 * alto + 4} fill="none" stroke="var(--tinta)" strokeWidth={1.5} rx={3} />

            {/* conexiones */}
            {s.lstm.salida.map((_, j) => s.densas[0].valores.map((__, k) => (
              <line key={`e1${j}-${k}`} x1={xF + 9} y1={yNodo(j, 16)} x2={xD - 9} y2={yNodo(k, 8)} className="arista" />
            )))}
            {s.densas[0].valores.map((_, k) => (
              <line key={`e2${k}`} x1={xD + 9} y1={yNodo(k, 8)} x2={xO - 12} y2={yNodo(0, 1)} className="arista" />
            ))}
            <line x1={x0 + 20 * celda} y1={yMem + 8 * alto} x2={xF - 10} y2={yMem + 8 * alto} className="arista fuerte" markerEnd="url(#flecha)" />

            {/* nodos */}
            {s.lstm.salida.map((v, j) => (
              <circle key={`f${j}`} cx={xF} cy={yNodo(j, 16)} r={7} fill={color(v)} stroke="var(--linea)"
                onMouseEnter={() => setFoco(`LSTM neurona ${j + 1} (estado final): ${v.toFixed(3)}`)} />
            ))}
            {s.densas[0].valores.map((v, k) => (
              <circle key={`d${k}`} cx={xD} cy={yNodo(k, 8)} r={9} fill={color(v, Math.max(1, ...s.densas[0].valores))} stroke="var(--linea)"
                onMouseEnter={() => setFoco(`Densa (ReLU) neurona ${k + 1}: ${v.toFixed(3)}${v === 0 ? " (apagada)" : ""}`)} />
            ))}
            <circle cx={xO} cy={yNodo(0, 1)} r={13} fill={s.pronostico >= 0 ? "var(--sube-fondo)" : "var(--baja-fondo)"} stroke="var(--tinta)"
              onMouseEnter={() => setFoco(`Salida de la red ${semilla + 1}: ${s.salida_escalada.toFixed(4)} (escala) → ${pct(100 * s.pronostico, 3)}`)} />
            <text x={xO} y={yNodo(0, 1) + 32} textAnchor="middle" className={s.pronostico >= 0 ? "valor pos" : "valor neg"}>{pct(100 * s.pronostico, 3)}</text>

            {/* promedio */}
            <line x1={xO + 14} y1={yNodo(0, 1)} x2={xP - 8} y2={yNodo(0, 1)} className="arista fuerte" markerEnd="url(#flecha)" />
            <g onMouseEnter={() => setFoco(`Promedio de las 3 redes: ${datos.semillas.map((x) => pct(100 * x.pronostico, 3)).join(" · ")}`)}>
              <rect x={xP} y={yNodo(0, 1) - 36} width={110} height={72} rx={6} className="caja" />
              <text x={xP + 55} y={yNodo(0, 1) - 14} textAnchor="middle" className="eje">Promedio 3 redes</text>
              <text x={xP + 55} y={yNodo(0, 1) + 14} textAnchor="middle" className={datos.pronostico >= 0 ? "grande-svg pos" : "grande-svg neg"}>
                {datos.pronostico >= 0 ? "+" : ""}{(100 * datos.pronostico).toFixed(3)} %</text>
            </g>
            <text x={x0} y={H - 12} className="eje">Parámetros por red: LSTM {s.lstm.parametros} · densa {s.densas[0].parametros} · salida {s.densas[1]?.parametros} ·
              total {datos.parametros_totales} · {datos.version_modelo}</text>
            <defs><marker id="flecha" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
              <path d="M0,0 L10,5 L0,10 z" fill="var(--grafito)" /></marker></defs>
          </svg>

          <div className="fila red-control">
            <label>Día <input type="range" min={0} max={19} value={dia} onChange={(e) => setDia(+e.target.value)} /></label>
            <span className="tenue">{foco ?? `Día t−${19 - dia}: rendimiento ${pct(100 * datos.entradas.rendimientos[dia], 2)} · la memoria se actualiza con cada día`}</span>
          </div>

          <ol className="tuberia">
            <li><span>1 · Modelo</span><b className={datos.pronostico >= 0 ? "pos" : "neg"}>{pct(100 * datos.pronostico, 3)}</b><small>pronóstico para mañana</small></li>
            <li><span>2 · Umbral</span><b>{datos.pronostico > datos.delta ? ">" : "≤"} {pct(100 * datos.delta, 2)}</b><small>δ de la regla C</small></li>
            <li><span>3 · Señal</span><b>{datos.senal_modelo === "COMPRAR" ? "Comprar" : "Efectivo"}</b><small>vela {datos.fecha_vela}</small></li>
            <li><span>4 · LLM local</span><b>{datos.ultimo?.fecha_vela === datos.fecha_vela ? datos.ultimo.accion_llm : "—"}</b>
              <small>{datos.ultimo?.fecha_vela === datos.fecha_vela ? `${datos.ultimo.latencia_llm_s?.toFixed(1) ?? "—"} s · llama3.2:3b` : "se consulta cuando el agente corre"}</small></li>
            <li><span>5 · Riesgo</span><b>{datos.ultimo?.fecha_vela === datos.fecha_vela ? (datos.ultimo.aprobada ? "Aprobada" : "Rechazada") : "—"}</b>
              <small>{datos.ultimo?.fecha_vela === datos.fecha_vela ? datos.ultimo.accion_final : "límites deterministas"}</small></li>
            <li><span>6 · Resultado</span>
              <b>{datos.ultimo?.fecha_vela === datos.fecha_vela
                ? (datos.ultimo.accion_llm === "COMPRAR" && datos.senal_modelo === "COMPRAR" && datos.ultimo.aprobada ? "Aviso de oportunidad" : "Sin aviso")
                : "—"}</b><small>notificación si las tres capas coinciden</small></li>
          </ol>
          {datos.ultimo?.fecha_vela === datos.fecha_vela && datos.ultimo.justificacion && (
            <p className="tenue">Justificación del LLM: {datos.ultimo.justificacion}</p>
          )}
        </>
      )}
    </section>
  );
}
