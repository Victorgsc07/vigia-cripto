export type EstadoAgente = "detenido" | "corriendo" | "pausado" | "bloqueado";

export interface Limites {
  max_exposicion: number;
  perdida_diaria_max: number;
  antiguedad_max_horas: number;
  deslizamiento_bps: number;
  costo_por_lado: number;
  exigir_coherencia_modelo: boolean;
}

export interface Indicadores {
  sma20: number | null;
  dist_sma20: number | null;
  vol20: number | null;
  rsi14: number | null;
  macd_rel: number | null;
  bollinger_pctb: number | null;
  atr14_rel: number | null;
}

export interface UltimoCiclo {
  fecha_vela: string;
  cierre: number;
  pronostico: number;
  senal_modelo: string;
  accion_llm: string;
  justificacion: string;
  accion_final: string;
  aprobada: boolean;
  motivos: string[];
  latencia_llm_s: number | null;
  patrimonio: number;
  indicadores: Indicadores;
}

export interface Estado {
  agente: { estado: EstadoAgente; motivo: string; desde: string; por: string };
  simbolo: string;
  intervalo: string;
  cartera: { efectivo: number; cantidad: number; capital_inicial: number; patrimonio: number; precio_valoracion: number | null };
  ultimo_ciclo: UltimoCiclo | null;
  ultima_revision: string | null;
  limites: Limites;
  modelo: { cargado: boolean; version: string | null; error: string | null };
  llm: { modelo: string; url: string };
  replay: { en_curso?: boolean; cuenta?: string; ciclos?: number; error?: string; desde?: string; hasta?: string;
            laboratorio?: boolean; total?: number; hechos?: number; actual?: string } | null;
}

export interface Decision {
  id: number;
  cuenta: string;
  modo: string;
  fecha_vela: string;
  cierre: number;
  precio_referencia: number;
  pronostico: number;
  senal_modelo: string;
  accion_llm: string;
  justificacion: string;
  accion_final: string;
  aprobada: number;
  motivos_riesgo: string;
  latencia_llm_s: number | null;
}

export interface Orden {
  id: number;
  lado: string;
  cantidad: number;
  precio_ejecucion: number;
  costo: number;
  efectivo_despues: number;
  fecha_ejecucion: string;
}

export interface PuntoPatrimonio {
  fecha: string;
  patrimonio: number;
  precio: number;
}

export interface ErrorRegistro {
  id: number;
  cuenta: string | null;
  tipo: string;
  mensaje: string;
  accion: string;
  creado: string;
}

export interface Cuenta {
  cuenta: string;
  modo: string;
  simbolo?: string;
  nota: string | null;
}

export interface MetricasEstrategia {
  patrimonio_final: number;
  "rendimiento_neto_%": number;
  "max_drawdown_%": number;
  operaciones_cerradas: number;
  "win_rate_%": number | null;
  latencia_media_llm_s?: number | null;
  acciones_rechazadas?: number;
  json_invalidos?: number;
}

export interface Reporte {
  cuenta: string;
  ciclos: number;
  desde?: string;
  hasta?: string;
  mensaje?: string;
  nota?: string;
  estrategias?: Record<string, MetricasEstrategia>;
}

export interface Oportunidad {
  id: number; simbolo: string; fecha_vela: string; pronostico: number; senal_modelo: string; accion_llm: string;
  justificacion: string; precio: number | null; canales: string; creado: string;
}

export interface OperacionPnl {
  n: number; entrada: string; salida: string; precio_entrada: number; precio_salida: number; cantidad: number;
  invertido: number; recibido: number; pnl: number; pnl_pct: number; manual: boolean;
}

export interface Pnl {
  cuenta: string; modo: string; capital_inicial: number; patrimonio: number; pnl_total: number; pnl_total_pct: number;
  pnl_realizado: number; pnl_no_realizado: number; costos_totales: number; operaciones_cerradas: number;
  ganadoras: number; perdedoras: number; win_rate_pct: number | null; mejor: number | null; peor: number | null;
  precio_valoracion: number;
  posicion_abierta: { entrada: string; precio_entrada: number; cantidad: number; precio_actual: number; valor: number;
                      pnl: number; pnl_pct: number } | null;
  operaciones: OperacionPnl[];
}

export interface ActivoLab {
  simbolo: string; cuenta: string; principal: boolean; estado: EstadoAgente; version_modelo: string | null;
  ultimo: { fecha_vela: string; cierre: number; pronostico: number; senal_modelo: string; accion_llm: string;
            accion_final: string; aprobada: boolean } | null;
  modelo: { con_ventaja: boolean; dispositivo: string; rmse_te_lstm: number; rmse_te_cero: number; regla_te_pct: number;
            byh_te_pct: number; te_desde: string; te_hasta: string } | null;
  ultima_oportunidad: { fecha_vela: string; creado: string } | null;
  pnl: { patrimonio: number; pnl_total: number; pnl_total_pct: number; operaciones_cerradas: number;
         win_rate_pct: number | null } | null;
}

export interface Precio { precio: number; apertura: number; cambio_pct: number | null; alto: number; bajo: number; volumen_usdt: number }

export interface Vela { t: number; o: number; h: number; l: number; c: number }

export interface DatosVelas {
  simbolo: string; cuenta: string; velas: Vela[];
  decisiones: { fecha_vela: string; pronostico: number; senal_modelo: string; accion_llm: string; accion_final: string; aprobada: number }[];
  ordenes: { fecha_ejecucion: string; lado: string; cantidad: number; precio_ejecucion: number }[];
  metricas: Record<string, unknown> | null;
}

export interface Senal { simbolo: string; fecha_vela: string; cierre: number; pronostico: number; senal_modelo: string;
  delta: number; con_ventaja: boolean | null }

export interface CuentaPnl { cuenta: string; modo: string; simbolo: string; nota: string | null; patrimonio: number; pnl_total: number;
  pnl_total_pct: number; operaciones_cerradas: number; win_rate_pct: number | null; capital_inicial: number }

export interface CapaDensa { capa: string; unidades: number; valores: number[]; parametros: number }
export interface SemillaRed {
  semilla: number; pronostico: number; salida_escalada: number; densas: CapaDensa[];
  lstm: { unidades: number; parametros: number; memoria: number[][]; salida: number[]; coincide_con_keras: boolean };
}
export interface DatosRed {
  simbolo: string; version_modelo: string; fecha_vela: string; pronostico: number; delta: number; senal_modelo: string;
  parametros_totales: number | null;
  entradas: { columnas: string[]; rendimientos: number[]; escaladas: number[] };
  semillas: SemillaRed[];
  ultimo: { fecha_vela: string; accion_llm: string; justificacion: string; accion_final: string; aprobada: boolean;
            motivos: string[]; latencia_llm_s: number | null } | null;
}
