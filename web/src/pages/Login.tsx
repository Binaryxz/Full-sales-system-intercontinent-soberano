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
      </form>
    </div>
  );
}
