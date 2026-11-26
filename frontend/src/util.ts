import { useMemo, useState } from "react";

export const usd = (v: number | null | undefined, d = 2) =>
  v === null || v === undefined ? "—" : v.toLocaleString("es-MX", { style: "currency", currency: "USD", maximumFractionDigits: d });
export const num = (v: number | null | undefined) =>
  v === null || v === undefined ? "—" : v.toLocaleString("es-MX", { maximumFractionDigits: v < 1 ? 6 : v < 10 ? 4 : 2 });
export const pct = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? "—" : `${v.toFixed(d)} %`);
export const signo = (v: number | null | undefined) => (v === null || v === undefined ? "" : v >= 0 ? "pos" : "neg");

/** Orden de tablas al hacer clic en el encabezado (asc → desc). */
export function useOrden<T>(filas: T[], clave0: string, extraer: (f: T, clave: string) => number | string | null | undefined,
                            desc0 = true) {
  const [clave, setClave] = useState(clave0);
  const [desc, setDesc] = useState(desc0);
  const ordenadas = useMemo(() => {
    const copia = [...filas];
    copia.sort((a, b) => {
      const x = extraer(a, clave), y = extraer(b, clave);
      if (x === y) return 0;
      if (x === null || x === undefined) return 1;
      if (y === null || y === undefined) return -1;
      const r = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
      return desc ? -r : r;
    });
    return copia;
  }, [filas, clave, desc, extraer]);
  const cabecera = (k: string, texto: string, titulo?: string) => ({
    key: k,
    onClick: () => (k === clave ? setDesc(!desc) : (setClave(k), setDesc(true))),
    className: `ordenable ${k === clave ? "activo" : ""}`,
    title: titulo ?? "Ordenar",
    children: `${texto}${k === clave ? (desc ? " ▼" : " ▲") : ""}`,
  });
  return { ordenadas, cabecera };
}
