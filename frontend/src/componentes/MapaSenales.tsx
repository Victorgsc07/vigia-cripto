import type { ActivoLab, Senal } from "../tipos";
import { pct } from "../util";

/** Color divergente según el pronóstico: rojo (baja) ← papel → verde (sube). Satura en ±0.5 %. */
function fondo(p: number): string {
  const t = Math.max(-1, Math.min(1, p / 0.005));
  const mezcla = (a: number[], b: number[], k: number) => a.map((x, i) => Math.round(x + (b[i] - x) * k));
  const papel = [245, 247, 250], verde = [169, 220, 198], rojo = [243, 184, 192];
  const [r, g, b] = t >= 0 ? mezcla(papel, verde, t) : mezcla(papel, rojo, -t);
  return `rgb(${r}, ${g}, ${b})`;
}

/** Los activos ordenados por su pronóstico para mañana. Borde = modelo con ventaja; punto = aviso de oportunidad. */
export function MapaSenales({ senales, activos, alElegir, cargando }:
  { senales: Senal[]; activos: ActivoLab[]; alElegir: (s: string) => void; cargando: boolean }) {
  const conAviso = new Set(activos.filter((a) => a.ultima_oportunidad).map((a) => a.simbolo));
  const fecha = senales[0]?.fecha_vela;
  return (
    <section className="tarjeta ancha">
      <div className="fila entre">
        <h2>Señales para mañana{fecha ? `, con la vela del ${fecha}` : ""}</h2>
        <span className="tenue">Pronóstico del modelo de cada activo (sin LLM). Clic para ver el detalle.</span>
      </div>
      {cargando && senales.length === 0 ? <p className="tenue">Calculando los pronósticos de los {activos.length} modelos…</p> : (
        <div className="mapa">
          {senales.map((s) => (
            <button key={s.simbolo} className={`celda ${s.con_ventaja ? "ventaja" : ""}`} style={{ background: fondo(s.pronostico) }}
              onClick={() => alElegir(s.simbolo)}
              title={`${s.simbolo}: pronóstico ${pct(100 * s.pronostico, 3)} · señal ${s.senal_modelo} · umbral ${pct(100 * s.delta, 2)}`}>
              {conAviso.has(s.simbolo) && <span className="punto" aria-label="Con aviso de oportunidad" />}
              <span className="sim">{s.simbolo.replace(/USDT$/, "")}</span>
              <span className={`pron ${s.pronostico >= 0 ? "pos" : "neg"}`}>{s.pronostico >= 0 ? "+" : ""}{(100 * s.pronostico).toFixed(2)} %</span>
              <span className="sub">{s.senal_modelo === "COMPRAR" ? "Comprar" : "Quedarse en efectivo"}</span>
            </button>
          ))}
        </div>
      )}
      <div className="leyenda-mapa">
        <span>baja<span className="escala" />sube</span>
        <span><span className="muestra-borde" />modelo con ventaja en su prueba</span>
        <span><span className="muestra-punto" />aviso de oportunidad</span>
        <span>Umbral de compra: pronóstico mayor a +0.10 %</span>
      </div>
    </section>
  );
}
