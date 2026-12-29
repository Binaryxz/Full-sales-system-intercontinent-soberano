import { createContext, useContext, useEffect, useState } from "react";
import { Navigate, NavLink, Route, Routes, useLocation, useNavigate, useParams } from "react-router-dom";
import { api, ApiError, type Me } from "./api";
import { ErrorBox, useReveal } from "./ui";
import { LANGS, useI18n, type Lang } from "./i18n";
import { Icon, type IconName } from "./icons";
import Login from "./pages/Login";
import Overview from "./pages/Overview";
import Fronts from "./pages/Fronts";
import Accounts, { Account360 } from "./pages/Accounts";
import Catalog from "./pages/Catalog";
import Plays from "./pages/Plays";
import KillSwitches from "./pages/KillSwitches";
import AIFactory from "./pages/AIFactory";
import Integrations from "./pages/Integrations";
import Radar from "./pages/Radar";
import Social from "./pages/Social";
import Prospect from "./pages/Prospect";
import Scanner from "./pages/Scanner";
import Rotinas from "./pages/Rotinas";
import Executor from "./pages/Executor";
import IAGeral from "./pages/IAGeral";
import Verticais from "./pages/Verticais";
import Inicio from "./pages/Inicio";
import Audit from "./pages/Audit";

type Ctx = { me: Me; refresh: () => void };
const Session = createContext<Ctx>(null!);
export const useSession = () => useContext(Session);

export function useWs() {
  const { ws = "" } = useParams();
  const { me } = useSession();
  const w = me.workspaces.find((x) => x.slug === ws);
  return { slug: ws, w, can: (p: string) => !!w?.permissions.includes(p) };
}

export default function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [vencida, setVencida] = useState(false);
  const load = () => api<Me>("/me").then(setMe).catch(() => setMe(null));
  useEffect(() => {
    load();
    // um 401 pode vir de outro serviço (ex.: chave da IA): só volta ao login se a sessão daqui venceu mesmo
    const conferir = () => fetch("/api/me", { credentials: "same-origin" }).then((r) => {
      if (r.status === 401) setMe((m) => { if (m) setVencida(true); return null; });
    }).catch(() => {});
    window.addEventListener("bx:sem-sessao", conferir);
    return () => window.removeEventListener("bx:sem-sessao", conferir);
  }, []);
  const { t } = useI18n();
  if (me === undefined) return <div className="login"><div className="muted">{t("loading")}</div></div>;
  if (me === null) return <Login vencida={vencida} onDone={() => { setVencida(false); load(); }} />;
  const first = me.workspaces[0]?.slug;
  return (
    <Session.Provider value={{ me, refresh: load }}>
      <Routes>
        <Route path="/w/:ws/*" element={<Shell />} />
        <Route path="*" element={first ? <Navigate to={`/w/${first}/inicio`} replace /> : <div className="state">{t("forbidden")}</div>} />
      </Routes>
    </Session.Provider>
  );
}

type Nav = { path: string; key: string; icon: IconName; perm?: string };
// Enxuto: as verticais são a raiz (cada uma com países, chats, radar, conteúdo, rotina e IA dentro).
// As telas antigas continuam acessíveis por link direto, mas saem do menu.
const NAV: Nav[] = [
  { path: "inicio", key: "inicio", icon: "check" },
  { path: "ia-geral", key: "ia_geral", icon: "sparkle", perm: "executor.write" },
  { path: "verticais", key: "verticais", icon: "layers", perm: "executor.read" },
  { path: "executor", key: "executor", icon: "play", perm: "executor.read" },
  { path: "accounts", key: "accounts", icon: "users" },
  { path: "kill-switches", key: "kill", icon: "power" },
  { path: "integrations", key: "integrations", icon: "plug" },
];

function Shell() {
  useReveal();
  const { me, refresh } = useSession();
  const { slug, w, can } = useWs();
  const { t, lang, setLang } = useI18n();
  const nav = useNavigate();
  const loc = useLocation();
  const [sheet, setSheet] = useState(false);
  const [pw, setPw] = useState(false);
  useEffect(() => setSheet(false), [loc.pathname]);
  if (!w) return <Navigate to="/" replace />;
  const items = NAV.filter((n) => !n.perm || can(n.perm));
  const logout = async () => {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    refresh();
    nav("/");
  };
  const initials = me.name.split(/\s+/).map((p) => p[0]).slice(0, 2).join("").toUpperCase();
  const mobileMain = items.slice(0, 4);
  const mobileMore = [...items.slice(4), ...(can("audit.read") ? [{ path: "audit", key: "audit", icon: "history" as IconName }] : [])];
  return (
    <div className="shell">
      <aside className="rail" aria-label="menu">
        <img className="logo" src="/logo.png" alt="Binary XZ" />
        {items.map((n) => (
          <NavLink key={n.path} to={`/w/${slug}/${n.path}`} aria-label={t(n.key)}>
            <Icon name={n.icon} />
            <span className="tip">{t(n.key)}</span>
          </NavLink>
        ))}
        <div className="spacer" />
        {can("audit.read") && (
          <NavLink to={`/w/${slug}/audit`} aria-label={t("audit")}>
            <Icon name="history" />
            <span className="tip">{t("audit")}</span>
          </NavLink>
        )}
        <button onClick={logout} aria-label={t("logout")}>
          <Icon name="logout" />
          <span className="tip">{t("logout")}</span>
        </button>
      </aside>
      <header className="top">
        <div>
          <div className="crumb"><span>Binary XZ</span><span className="c2"> / {w.name}</span></div>
          <div className="sub">{t("tagline")}</div>
        </div>
        <div className="right">
          {w.is_demo && <span className="pill demo">Demo</span>}
          <label className="pill ws" style={{ flexDirection: "row" }}>
            <select aria-label={t("workspace")} value={slug} onChange={(e) => nav(`/w/${e.target.value}/verticais`)}>
              {me.workspaces.map((x) => (
                <option key={x.slug} value={x.slug}>{x.name}</option>
              ))}
            </select>
          </label>
          <label className="pill hide-m" style={{ flexDirection: "row" }}>
            <select id="lang-select" aria-label={t("language")} value={lang} onChange={(e) => setLang(e.target.value as Lang)}>
              {LANGS.map((l) => <option key={l}>{l}</option>)}
            </select>
          </label>
          <button className="avatar" style={{ border: 0, cursor: "pointer" }} title={`${me.email} · ${t("change_pw")}`} aria-label={t("change_pw")} onClick={() => setPw(true)}>{initials}</button>
          <span className="who">{me.name} · {w.role}</span>
        </div>
      </header>
      <main>
        <Routes>
          <Route path="inicio" element={<Inicio />} />
          <Route path="overview" element={<Overview />} />
          <Route path="fronts" element={<Fronts />} />
          <Route path="accounts" element={<Accounts />} />
          <Route path="accounts/:id" element={<Account360 />} />
          <Route path="catalog" element={<Catalog />} />
          <Route path="plays" element={<Plays />} />
          <Route path="kill-switches" element={<KillSwitches />} />
          <Route path="ai" element={<AIFactory />} />
          <Route path="radar" element={<Radar />} />
          <Route path="social" element={<Social />} />
          <Route path="prospect" element={<Prospect />} />
          <Route path="scanner" element={<Scanner />} />
          <Route path="ia-geral" element={<IAGeral />} />
          <Route path="verticais" element={<Verticais />} />
          <Route path="verticais/:code" element={<Verticais />} />
          <Route path="executor" element={<Executor />} />
          <Route path="rotinas" element={<Rotinas />} />
          <Route path="integrations" element={<Integrations />} />
          <Route path="audit" element={<Audit />} />
          <Route path="*" element={<Navigate to="inicio" replace />} />
        </Routes>
        <footer className="foot">
          <span>{t("footer")}</span>
          <span className="muted mono small">v0.1 · {lang}</span>
        </footer>
      </main>
      <nav className="tabbar" aria-label="menu">
        {mobileMain.map((n) => (
          <NavLink key={n.path} to={`/w/${slug}/${n.path}`}>
            <Icon name={n.icon} />
            {t(n.key).split(" ")[0]}
          </NavLink>
        ))}
        <button onClick={() => setSheet((s) => !s)} aria-expanded={sheet}>
          <Icon name="more" />
          {t("more")}
        </button>
      </nav>
      {sheet && (
        <>
          <div className="scrim" onClick={() => setSheet(false)} />
          <div className="sheet" role="menu">
            {mobileMore.map((n) => (
              <NavLink key={n.path} to={`/w/${slug}/${n.path}`}>
                <Icon name={n.icon} /> {t(n.key)}
              </NavLink>
            ))}
            <label className="check" style={{ padding: "12px 6px" }}>
              {t("language")}
              <select value={lang} onChange={(e) => setLang(e.target.value as Lang)} style={{ width: "auto" }}>
                {LANGS.map((l) => <option key={l}>{l}</option>)}
              </select>
            </label>
            <button onClick={() => { setSheet(false); setPw(true); }}><Icon name="shield" /> {t("change_pw")}</button>
            <button onClick={logout}><Icon name="logout" /> {t("logout")}</button>
          </div>
        </>
      )}
      {pw && <PasswordDrawer onClose={() => setPw(false)} />}
    </div>
  );
}

function PasswordDrawer({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const [f, setF] = useState({ current: "", new: "", confirm: "" });
  const [err, setErr] = useState<ApiError | null>(null);
  const [done, setDone] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    if (f.new !== f.confirm) return setErr(new ApiError(422, t("pw_mismatch")));
    try {
      await api("/auth/password", { method: "POST", body: { current: f.current, new: f.new } });
      setDone(true);
      setF({ current: "", new: "", confirm: "" });
    } catch (x) {
      setErr(x as ApiError);
    }
  };
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <form className="drawer" role="dialog" aria-label={t("change_pw")} onSubmit={submit}>
        <div className="eyebrow">{t("e_kill")}</div>
        <h1>{t("change_pw")}<span style={{ color: "var(--mint)" }}>.</span></h1>
        <label>{t("current_pw")}<input type="password" autoComplete="current-password" required value={f.current} onChange={(e) => setF({ ...f, current: e.target.value })} /></label>
        <label>{t("new_pw")}<input type="password" autoComplete="new-password" required minLength={12} value={f.new} onChange={(e) => setF({ ...f, new: e.target.value })} /></label>
        <label>{t("confirm_pw")}<input type="password" autoComplete="new-password" required minLength={12} value={f.confirm} onChange={(e) => setF({ ...f, confirm: e.target.value })} /></label>
        {err && (err.status === 403 || err.status === 422 ? <div className="notice bad" role="alert">{err.message}</div> : <ErrorBox e={err} />)}
        {done && <div className="notice ok" role="status"><Icon name="check" size={18} />{t("pw_done")}</div>}
        <div className="row">
          <button className="btn">{t("save")} <Icon name="arrow" size={16} /></button>
          <button type="button" className="btn ghost" onClick={onClose}>{t("cancel")}</button>
        </div>
      </form>
    </>
  );
}
