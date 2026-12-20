import { useState } from "react";
import { api, ApiError } from "../api";
import { useWs } from "../App";
import { useI18n } from "../i18n";
import { Async, Badge, ErrorBox, Page, useApi } from "../ui";

type R = { modes: string[]; items: { integration: string; mode: string; has_secret: boolean }[] };

export default function Integrations() {
  const { slug, can, w } = useWs();
  const { t } = useI18n();
  const q = useApi<R>(`/w/${slug}/integrations`);
  const [edit, setEdit] = useState<{ name: string; mode: string; reason: string } | null>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  const save = async () => {
    if (!edit) return;
    setErr(null);
    try {
      await api(`/w/${slug}/integrations/${edit.name}`, { method: "PATCH", body: { mode: edit.mode, reason: edit.reason } });
      setEdit(null);
      q.reload();
    } catch (e) {
      setErr(e as ApiError);
    }
  };
  const write = can("fronts.write") && !w?.is_demo;
  return (
    <Page k="integrations" title={t("integrations")} art="wave">
      <Async q={q} isEmpty={(d) => !d.items.length}>
        {(d) => (
          <div className="tablewrap">
            <table>
              <thead><tr><th>Integração</th><th>{t("mode")}</th><th>Segredo</th><th /></tr></thead>
              <tbody>
                {d.items.map((i) => (
                  <tr key={i.integration}>
                    <td className="mono">{i.integration}</td>
                    <td>
                      {edit?.name === i.integration ? (
                        <div className="row">
                          <select aria-label={t("mode")} value={edit.mode} onChange={(e) => setEdit({ ...edit, mode: e.target.value })}>
                            {d.modes.map((m) => <option key={m}>{m}</option>)}
                          </select>
                          <input aria-label={t("reason")} placeholder={t("reason")} value={edit.reason} onChange={(e) => setEdit({ ...edit, reason: e.target.value })} />
                          <button className="btn sm" disabled={edit.reason.trim().length < 3} onClick={save}>{t("save")}</button>
                          <button className="btn ghost sm" onClick={() => setEdit(null)}>{t("cancel")}</button>
                        </div>
                      ) : <Badge v={i.mode} />}
                    </td>
                    <td className="small muted">{i.has_secret ? "configurado (cofre)" : "—"}</td>
                    <td>{write && edit?.name !== i.integration && (
                      <button className="btn ghost sm" onClick={() => setEdit({ name: i.integration, mode: i.mode, reason: "" })}>{t("mode")}…</button>
                    )}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Async>
      {err && <ErrorBox e={err} />}
    </Page>
  );
}
