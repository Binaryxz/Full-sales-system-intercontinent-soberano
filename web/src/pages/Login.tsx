import { useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { useI18n } from "../i18n";
import { Icon } from "../icons";

export default function Login({ onDone, vencida }: { onDone: () => void; vencida?: boolean }) {
  const { t } = useI18n();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [definir, setDefinir] = useState(false);
  const [codigo, setCodigo] = useState("");
  const [nova, setNova] = useState("");
  const [ver, setVer] = useState(false);
  const salvar = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr(null);
    try {
      const r = await api<{ email: string }>("/auth/definir-senha", { method: "POST", body: { codigo, senha: nova } });
      try { await api("/auth/login", { method: "POST", body: { email: r.email, password: nova } }); setNova(""); setCodigo(""); onDone(); }
      catch { setEmail(r.email); setDefinir(false); setErr("Senha salva. Entre com ela; se o sistema pedir para aguardar, tente de novo em 15 minutos."); }
    } catch (x) {
      const s = x instanceof ApiError ? x.status : 0;
      setErr(s === 0 ? t("network") : s === 403 || s === 422 ? (x as ApiError).message : t("error"));
    } finally { setBusy(false); }
  };
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await api("/auth/login", { method: "POST", body: { email, password } });
      setPassword("");
      onDone();
    } catch (x) {
      const s = x instanceof ApiError ? x.status : 0;
      setErr(s === 401 ? t("bad_login") : s === 429 ? t("throttled") : s === 0 ? t("network") : t("error"));
    } finally {
      setBusy(false);
    }
  };
  if (definir) return (
    <div className="login">
      <form className="card" onSubmit={salvar}>
        <div className="eyebrow" style={{ marginBottom: 0 }}>Binary XZ / {t("app")}</div>
        <h1>Nova senha<span className="dot">.</span></h1>
        <label>Código de uso único
          <input autoComplete="off" autoCapitalize="characters" spellCheck={false} required value={codigo} onChange={(e) => setCodigo(e.target.value)} /></label>
        <label>Nova senha (mínimo 12 caracteres)
          <input type={ver ? "text" : "password"} autoComplete="new-password" minLength={12} required value={nova} onChange={(e) => setNova(e.target.value)} /></label>
        <label className="row" style={{ gap: 8, flexDirection: "row", alignItems: "center" }}><input type="checkbox" style={{ width: "auto" }} checked={ver} onChange={(e) => setVer(e.target.checked)} /> Mostrar a senha</label>
        {err && <div className="notice bad" role="alert">{err}</div>}
        <div className="row" style={{ gap: 8 }}><button className="btn" disabled={busy}>Salvar e entrar</button>
          <button type="button" className="btn ghost" onClick={() => { setDefinir(false); setErr(null); }}>Voltar</button></div>
      </form>
    </div>
  );
  return (
    <div className="login">
      <form className="card" onSubmit={submit}>
        <img className="art" src="/hero-heart.png" alt="" />
        <div className="eyebrow" style={{ marginBottom: 0 }}>Binary XZ / {t("app")}</div>
        <h1>{t("login")}<span className="dot">.</span></h1>
        <label>
          {t("email")}
          <input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label>
          {t("password")}
          <input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        {vencida && !err && <div className="notice" role="status">Sua sessão venceu. Entre de novo para continuar de onde parou.</div>}
        {err && <div className="notice bad" role="alert">{err}</div>}
        <div><button className="btn" disabled={busy}>{t("login")} <Icon name="arrow" size={16} /></button></div>
        <div><button type="button" className="btn sm ghost" onClick={() => { setDefinir(true); setErr(null); }}>Definir nova senha com código</button></div>
      </form>
    </div>
  );
}
