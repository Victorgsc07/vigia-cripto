// Cliente de la API. El token de sesión vive solo en memoria (no en localStorage ni en variables VITE_).
import type { ActivoLab, Cuenta, CuentaPnl, DatosRed, DatosVelas, Precio, Senal, Decision, Estado, ErrorRegistro, Limites, Oportunidad, Orden, Pnl, PuntoPatrimonio, Reporte } from "./tipos";

let token: string | null = null;
let alExpirar: () => void = () => {};

export function fijarSesion(t: string | null, expirar?: () => void) {
  token = t;
  if (expirar) alExpirar = expirar;
}

export class ApiError extends Error {
  constructor(public status: number, mensaje: string) {
    super(mensaje);
  }
}

async function pedir<T>(ruta: string, opciones: RequestInit = {}): Promise<T> {
  const cabeceras: Record<string, string> = { "Content-Type": "application/json" };
  if (token) cabeceras.Authorization = `Bearer ${token}`;
  let r: Response;
  try {
    r = await fetch(ruta, { ...opciones, headers: { ...cabeceras, ...(opciones.headers as Record<string, string>) } });
  } catch {
    throw new ApiError(0, "No hay conexión con el backend (¿está corriendo en el puerto 8000?).");
  }
  const cuerpo = await r.json().catch(() => ({}));
  if (r.status === 401 && token) {
    token = null;
    alExpirar();
  }
  if (!r.ok) {
    const det = (cuerpo as { detalle?: unknown; detail?: unknown }).detalle ?? (cuerpo as { detail?: unknown }).detail;
    throw new ApiError(r.status, typeof det === "string" ? det : JSON.stringify(det ?? cuerpo));
  }
  return cuerpo as T;
}

export const api = {
  login: (usuario: string, password: string) =>
    pedir<{ token: string; usuario: string }>("/api/auth/login", { method: "POST", body: JSON.stringify({ usuario, password }) }),
  estado: () => pedir<Estado>("/api/estado"),
  decisiones: (cuenta = "live") => pedir<Decision[]>(`/api/decisiones?cuenta=${encodeURIComponent(cuenta)}&limite=60`),
  ordenes: (cuenta = "live") => pedir<Orden[]>(`/api/ordenes?cuenta=${encodeURIComponent(cuenta)}`),
  patrimonio: (cuenta = "live") => pedir<PuntoPatrimonio[]>(`/api/patrimonio?cuenta=${encodeURIComponent(cuenta)}`),
  errores: () => pedir<ErrorRegistro[]>("/api/errores?limite=60"),
  cuentas: () => pedir<Cuenta[]>("/api/cuentas"),
  reporte: (cuenta: string) => pedir<Reporte>(`/api/reporte?cuenta=${encodeURIComponent(cuenta)}`),
  control: (accion: "iniciar" | "pausar" | "detener" | "liquidar") => pedir<unknown>(`/api/control/${accion}`, { method: "POST" }),
  ciclo: () => pedir<unknown>("/api/ciclo", { method: "POST" }),
  replay: (desde: string, hasta: string, max_ciclos: number, simbolo?: string, con_llm = true) =>
    pedir<{ mensaje: string }>("/api/replay", { method: "POST",
      body: JSON.stringify({ desde, hasta, max_ciclos, simbolo, con_llm }) }),
  activos: () => pedir<{ activos: ActivoLab[]; en_lista: string[]; sin_modelo: string[] }>("/api/activos"),
  precios: () => pedir<{ precios: Record<string, Precio>; actualizado: number; error?: string }>("/api/precios"),
  velas: (simbolo: string, dias: number, cuenta?: string) =>
    pedir<DatosVelas>(`/api/velas?simbolo=${simbolo}&dias=${dias}${cuenta ? `&cuenta=${encodeURIComponent(cuenta)}` : ""}`),
  senales: () => pedir<{ senales: Senal[]; errores: string[] }>("/api/senales"),
  pnlResumen: () => pedir<CuentaPnl[]>("/api/pnl/resumen"),
  red: (simbolo: string) => pedir<DatosRed>(`/api/red?simbolo=${simbolo}`),
  replayLaboratorio: () => pedir<{ aceptado: boolean; activos: number }>("/api/replay/laboratorio", { method: "POST" }),
  escanear: () => pedir<{ aceptado: boolean; activos: number }>("/api/activos/escanear", { method: "POST" }),
  oportunidades: () => pedir<{ canales: string[]; lista: Oportunidad[] }>("/api/oportunidades?limite=30"),
  probarAviso: () => pedir<{ canales_configurados: string[]; enviados: string[] }>("/api/avisos/probar", { method: "POST" }),
  pnl: (cuenta = "live") => pedir<Pnl>(`/api/pnl?cuenta=${encodeURIComponent(cuenta)}`),
  guardarRiesgo: (l: Limites) => pedir<Limites>("/api/config/riesgo", { method: "PUT", body: JSON.stringify(l) }),
};
