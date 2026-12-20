import { useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { useWs } from "../App";
import { fmtDate, useI18n } from "../i18n";
import { Icon } from "../icons";
import { Async, Badge, ErrorBox, Page, useApi } from "../ui";

type K = { id: string; scope: string; value: string; kinds: string[]; reason: string; created_by: string; created_at: string; released_at: string | null; released_by: string | null };
const SCOPES = ["workspace", "product", "market", "channel", "agent", "integration"];

export default function KillSwitches() {
  const { slug, can } = useWs();
  const { t, lang } = useI18n();
  const q = useApi<{ items: K[] }>(`/w/${slug}/kill-switches`);
  const [f, setF] = useState({ scope: "workspace", value: slug, reason: "" });
  const [err, setErr] = useState<ApiError | null>(null);
  const write = can("killswitch.write");
  const create = async (e: FormEvent) => {
    e.preventDefault();
    setErr(null);
    try {
      await api(`/w/${slug}/kill-switches`, { method: "POST", body: f });
      setF({ ...f, reason: "" });
      q.reload();
    } catch (x) {
      setErr(x as ApiError);
    }
  };
  const release = async (id: string) => {
    setErr(null);
    try {
      await api(`/w/${slug}/kill-switches/${id}/release`, { method: "POST" });
      q.reload();
    } catch (x) {
      setErr(x as ApiError);
    }
  };
  return (
    <Page k="kill" title={t("kill")} art="rings">
      {write && (
        <form className="card field-row" onSubmit={create}>
          <label>{t("scope")}
            <select value={f.scope} onChange={(e) => setF({ ...f, scope: e.target.value })}>{SCOPES.map((s) => <option key={s}>{s}</option>)}</select>
          </label>
          <label>{t("value")}<input required value={f.value} onChange={(e) => setF({ ...f, value: e.target.value })} /></label>
          <label>{t("reason")}<input required minLength={3} value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} /></label>
          <div><button className="btn">{t("new_kill")} <Icon name="power" size={16} /></button></div>
        </form>
      )}
      {err && <ErrorBox e={err} />}
      <Async q={q} isEmpty={(d) => !d.items.length}>
        {(d) => (
          <div className="tablewrap">
            <table>
              <thead><tr><th>{t("status")}</th><th>{t("scope")}</th><th>{t("reason")}</th><th>{t("who")}</th><th>{t("when")}</th><th /></tr></thead>
              <tbody>
                {d.items.map((k) => (
                  <tr key={k.id}>
                    <td>{k.released_at ? <Badge v={t("released")} kind="off" /> : <Badge v={t("active")} kind="active" />}</td>
                    <td>{k.scope}={k.value}<div className="small muted">{k.kinds.join(", ")}</div></td>
                    <td>{k.reason}</td>
                    <td className="small">{k.created_by}{k.released_by && <div className="muted">↳ {k.released_by}</div>}</td>
                    <td className="small">{fmtDate(k.created_at, lang)}{k.released_at && <div className="muted">↳ {fmtDate(k.released_at, lang)}</div>}</td>
                    <td>{write && !k.released_at && <button className="btn ghost sm" onClick={() => release(k.id)}>{t("release")}</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Async>
    </Page>
  );
}
