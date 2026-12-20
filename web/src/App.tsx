import { createContext, useContext, useEffect, useState } from "react";
import { Navigate, NavLink, Route, Routes, useNavigate, useParams } from "react-router-dom";
import { api, ApiError, type Me } from "./api";
import { LANGS, useI18n, type Lang } from "./i18n";
import Login from "./pages/Login";
import Overview from "./pages/Overview";
import Fronts from "./pages/Fronts";
import Accounts, { Account360 } from "./pages/Accounts";
import Catalog from "./pages/Catalog";
import Plays from "./pages/Plays";
import KillSwitches from "./pages/KillSwitches";
import AIFactory from "./pages/AIFactory";
import Integrations from "./pages/Integrations";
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
  const load = () =>
    api<Me>("/me")
      .then(setMe)
      .catch((e) => setMe(e instanceof ApiError && e.status === 401 ? null : null));
  useEffect(() => {
    load();
  }, []);
  const { t } = useI18n();
  if (me === undefined) return <div className="state">{t("loading")}</div>;
  if (me === null) return <Login onDone={load} />;
  const first = me.workspaces[0]?.slug;
  return (
    <Session.Provider value={{ me, refresh: load }}>
      <Routes>
        <Route path="/w/:ws/*" element={<Shell />} />
        <Route path="*" element={first ? <Navigate to={`/w/${first}/overview`} replace /> : <div className="state">{t("forbidden")}</div>} />
      </Routes>
    </Session.Provider>
  );
}

const NAV: [string, string, string?][] = [
  ["overview", "overview"],
  ["fronts", "fronts"],
  ["accounts", "accounts"],
  ["catalog", "catalog"],
  ["plays", "plays"],
  ["kill-switches", "kill"],
  ["ai", "ai", "ai.read"],
  ["integrations", "integrations"],
  ["audit", "audit", "audit.read"],
];

function Shell() {
  const { me, refresh } = useSession();
  const { slug, w, can } = useWs();
  const { t, lang, setLang } = useI18n();
  const nav = useNavigate();
  if (!w) return <Navigate to="/" replace />;
  const logout = async () => {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    refresh();
    nav("/");
  };
  return (
    <div className="shell">
      <aside className="side">
        <div className="brand">
          Binary XZ<small>{t("app")}</small>
        </div>
        <label>
          {t("workspace")}
          <select aria-label={t("workspace")} value={slug} onChange={(e) => nav(`/w/${e.target.value}/overview`)}>
            {me.workspaces.map((x) => (
              <option key={x.slug} value={x.slug}>
                {x.name}
                {x.is_demo ? " (demo)" : ""}
              </option>
            ))}
          </select>
        </label>
        <nav>
          {NAV.filter(([, , p]) => !p || can(p)).map(([path, key]) => (
            <NavLink key={path} to={`/w/${slug}/${path}`}>
              {t(key)}
            </NavLink>
          ))}
        </nav>
        <div className="foot">
          <span>
            {me.name} · {w.role}
          </span>
          <select aria-label="idioma" value={lang} onChange={(e) => setLang(e.target.value as Lang)}>
            {LANGS.map((l) => (
              <option key={l}>{l}</option>
            ))}
          </select>
          <button className="btn ghost" onClick={logout}>
            {t("logout")}
          </button>
        </div>
      </aside>
      <main>
        {w.is_demo && <div className="demo-bar">{t("demo")}</div>}
        <Routes>
          <Route path="overview" element={<Overview />} />
          <Route path="fronts" element={<Fronts />} />
          <Route path="accounts" element={<Accounts />} />
          <Route path="accounts/:id" element={<Account360 />} />
          <Route path="catalog" element={<Catalog />} />
          <Route path="plays" element={<Plays />} />
          <Route path="kill-switches" element={<KillSwitches />} />
          <Route path="ai" element={<AIFactory />} />
          <Route path="integrations" element={<Integrations />} />
          <Route path="audit" element={<Audit />} />
          <Route path="*" element={<Navigate to="overview" replace />} />
        </Routes>
      </main>
    </div>
  );
}
