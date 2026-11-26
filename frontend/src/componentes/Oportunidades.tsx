import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../api";
import type { Oportunidad } from "../tipos";

const HORAS_VIGENTE = 36;
const CLAVE_VISTA = "tradebot.ultimaOportunidadAvisada";

const soportaNotif = typeof window !== "undefined" && "Notification" in window;

function avisarNavegador(titulo: string, cuerpo: string) {
  if (soportaNotif && Notification.permission === "granted") new Notification(titulo, { body: cuerpo });
}

function leerVista(): number {
  try { return Number(localStorage.getItem(CLAVE_VISTA) ?? 0); } catch { return 0; }
}

function guardarVista(id: number) {
  try { localStorage.setItem(CLAVE_VISTA, String(id)); } catch { /* almacenamiento no disponible */ }
}

/** Avisos: el bot detectó una oportunidad cuando modelo (señal COMPRAR), LLM (COMPRAR) y riesgo (aprobada) coinciden. */
export function Oportunidades({ refresco, alError, compacto = false }:
  { refresco: string | undefined; alError: (m: string) => void; compacto?: boolean }) {
  const [lista, setLista] = useState<Oportunidad[]>([]);
  const [canales, setCanales] = useState<string[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [permiso, setPermiso] = useState(soportaNotif ? Notification.permission : "denied");

  const cargar = useCallback(async () => {
    try {
      const r = await api.oportunidades();
      setLista(r.lista);
      setCanales(r.canales);
      const nueva = r.lista[0];
      if (nueva && nueva.id > leerVista()) {        // notificación de escritorio solo para avisos nuevos
        guardarVista(nueva.id);
        avisarNavegador(`Oportunidad ${nueva.simbolo}: COMPRAR`,
          `Vela ${nueva.fecha_vela} · pronóstico ${(100 * nueva.pronostico).toFixed(3)} %`);
      }
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 404)) alError((e as Error).message);
    }
  }, [alError]);

  useEffect(() => {
    cargar();
    const id = setInterval(cargar, 60_000);
    return () => clearInterval(id);
  }, [cargar, refresco]);

  async function activarNotif() {
    if (!soportaNotif) return;
    setPermiso(await Notification.requestPermission());
  }

  async function probar() {
    try {
      const r = await api.probarAviso();
      avisarNavegador("Vigía Cripto · prueba de aviso", "Así llegará el aviso cuando el bot detecte una oportunidad.");
      setMsg(`Aviso de prueba enviado por: ${r.enviados.join(", ")}` +
        (permiso === "granted" ? "" : " (activa las notificaciones del navegador para verlo en el escritorio)"));
    } catch (e) {
      alError((e as Error).message);
    }
  }

  const ultima = lista[0];
  const vigente = ultima && Date.now() - Date.parse(ultima.creado) < HORAS_VIGENTE * 3_600_000;
  return (
    <>
      {vigente && (
        <div className="oportunidad">
          <strong>Oportunidad detectada · {ultima.simbolo} · COMPRAR</strong>
          <span>
            Vela {ultima.fecha_vela} · cierre {ultima.precio?.toLocaleString("es-MX", { maximumFractionDigits: 2 })} ·
            pronóstico <b>{(100 * ultima.pronostico).toFixed(3)} %</b> para el siguiente día
          </span>
          <span className="tenue">{ultima.justificacion}</span>
        </div>
      )}
      {compacto && (
        <section className="tarjeta">
          <h2>Avisos de oportunidad</h2>
          {lista.length === 0 ? (
            <p className="tenue">Sin avisos todavía. El bot avisa cuando el modelo, el LLM y el motor de riesgo coinciden en comprar.</p>
          ) : (
            <ul className="ranking">
              {lista.slice(0, 6).map((o) => (
                <li key={o.id}>
                  <span><b>{o.simbolo.replace(/USDT$/, "")}</b> <span className="tenue">comprar · vela {o.fecha_vela}</span></span>
                  <b className="pos">+{(100 * o.pronostico).toFixed(2)} %</b>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      {!compacto && <section className="tarjeta ancha">
        <div className="fila entre">
          <h2>Avisos de oportunidad</h2>
          <div className="fila">
            <span className="tenue">Canales: {canales.join(" · ") || "—"}</span>
            {soportaNotif && permiso !== "granted" && (
              <button className="secundario" onClick={activarNotif}>Activar notificaciones del navegador</button>
            )}
            <button className="secundario" onClick={probar}>Probar aviso</button>
          </div>
        </div>
        <p className="tenue">
          Se avisa solo cuando coinciden las tres capas: el modelo pronostica subida mayor al umbral, el LLM local propone
          COMPRAR y el motor de riesgo la aprueba. Es una recomendación, no una orden.
        </p>
        {msg && <p className="pos">{msg}</p>}
        <div className="desplazable">
          <table>
            <thead><tr><th>Vela</th><th>Activo</th><th>Precio</th><th>Pronóstico</th><th>Motivo (LLM)</th><th>Avisado por</th></tr></thead>
            <tbody>
              {lista.length === 0 && <tr><td colSpan={6} className="tenue">Todavía no hay oportunidades detectadas en vivo.</td></tr>}
              {lista.map((o) => (
                <tr key={o.id}>
                  <td>{o.fecha_vela}</td><td>{o.simbolo}</td>
                  <td>{o.precio?.toLocaleString("es-MX", { maximumFractionDigits: 2 }) ?? "—"}</td>
                  <td className="pos">{(100 * o.pronostico).toFixed(3)} %</td>
                  <td className="motivo">{o.justificacion}</td><td className="tenue">{o.canales}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>}
    </>
  );
}
