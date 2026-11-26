import { useState, type FormEvent } from "react";
import { api } from "../api";

export function Login({ alEntrar }: { alEntrar: (token: string, usuario: string) => void }) {
  const [usuario, setUsuario] = useState("admin");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [cargando, setCargando] = useState(false);

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setCargando(true);
    setError(null);
    try {
      const r = await api.login(usuario, password);
      alEntrar(r.token, r.usuario);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setCargando(false);
    }
  }

  return (
    <div className="login">
      <form onSubmit={enviar} className="tarjeta">
        <h1 className="marca">Vigía Cripto</h1>
        <p className="tenue">Asesor y laboratorio de criptoactivos. Datos reales de MEXC, modelos propios y LLM local.</p>
        <label>
          Usuario
          <input value={usuario} onChange={(e) => setUsuario(e.target.value)} autoComplete="username" />
        </label>
        <label>
          Contraseña
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
        </label>
        {error && <p className="alerta">{error}</p>}
        <button disabled={cargando || !password}>{cargando ? "Entrando…" : "Entrar al panel"}</button>
      </form>
    </div>
  );
}
