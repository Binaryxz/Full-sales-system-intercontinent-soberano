import { useState } from "react";
import { api, ApiError } from "../api";
import { useWs } from "../App";
import { fmtDate, useI18n } from "../i18n";
import { Icon } from "../icons";
import { Async, Badge, ErrorBox, Page, useApi } from "../ui";

type Step = { position: number; step: string; status: string; result: string | null; ms: number | null; effect?: string };
type Run = { id: number; play: string; trigger: string; status: string; started_at: string; finished_at: string | null; before: Record<string, number> | null; after: Record<string, number> | null; steps: Step[] };

export default function Plays() {
  const { slug, can } = useWs();
  const { t, lang } = useI18n();
  const avail = useApi<{ items: { name: string; steps: string[] }[] }>(`/plays`);
  const hist = useApi<{ items: Run[] }>(`/w/${slug}/plays`);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  const run = async (name: string) => {
    setBusy(name);
    setErr(null);
    try {
      await api(`/w/${slug}/plays/${name}/run`, { method: "POST" });
      hist.reload();
    } catch (e) {
      setErr(e as ApiError);
    } finally {
      setBusy(null);
    }
  };
  return (
    <Page k="plays" title={t("plays")} art="wave">
      <Async q={avail} isEmpty={(d) => !d.items.length}>
        {(d) => (
          <div className="grid">
            {d.items.map((p) => (
              <div className="card" key={p.name}>
                <h2>{p.name}</h2>
                <ol className="small muted" style={{ paddingLeft: 18, lineHeight: 1.9 }}>{p.steps.map((s) => <li key={s}>{s}</li>)}</ol>
                {can("plays.run") && (
                  <button className="btn" disabled={!!busy} onClick={() => run(p.name)}>{busy === p.name ? t("running") : t("run_now")} <Icon name="play" size={15} /></button>
                )}
              </div>
            ))}
          </div>
        )}
      </Async>
      {err && <ErrorBox e={err} />}
      <h2 style={{ marginTop: 8 }}>{t("history")}</h2>
      <Async q={hist} isEmpty={(d) => !d.items.length}>
        {(d) => (
          <div className="page">
            {d.items.map((r) => (
              <div className="card" key={r.id}>
                <div className="row">
                  <strong>#{r.id} {r.play}</strong> <Badge v={r.status} /> <span className="small muted">{r.trigger} · {fmtDate(r.started_at, lang)}</span>
                </div>
                <table>
                  <tbody>
                    {r.steps.map((s) => (
                      <tr key={s.position}>
                        <td style={{ width: 28 }}>{s.position}</td>
                        <td>{s.step}</td>
                        <td><Badge v={s.status} /></td>
                        <td className="small">{s.result}</td>
                        <td className="num small muted">{s.ms ?? 0} ms</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {r.after && (
                  <div className="small muted" style={{ marginTop: 6 }}>
                    {Object.entries(r.after).map(([k, v]) => `${k}: ${r.before?.[k] ?? "—"} → ${v}`).join(" · ")}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </Async>
    </Page>
  );
}
