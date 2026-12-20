import { useState } from "react";
import { api, ApiError } from "../api";
import { useWs } from "../App";
import { useI18n } from "../i18n";
import { Async, Badge, ErrorBox, Page, useApi } from "../ui";

type Front = {
  id: string; product: { code: string; name: string }; market: { code: string; name: string }; state: string;
  readiness: Record<string, boolean>; readiness_done: number; readiness_total: number; ready: boolean;
  authorized_daily_volume: number; owner: string | null; next_decision: string | null; note: string | null;
};
type R = { readiness_criteria: string[]; fronts: Front[] };
const STATES = ["radar", "principal", "exploratoria", "pausada", "bloqueada"];

export default function Fronts() {
  const { slug } = useWs();
  const { t } = useI18n();
  const q = useApi<R>(`/w/${slug}/fronts`);
  const [open, setOpen] = useState<Front | null>(null);
  return (
    <Page title={t("fronts")}>
      <Async q={q} isEmpty={(d) => !d.fronts.length}>
        {(d) => {
          const products = [...new Map(d.fronts.map((f) => [f.product.code, f.product])).values()];
          const markets = [...new Map(d.fronts.map((f) => [f.market.code, f.market])).values()];
          return (
            <div className="tablewrap">
              <table>
                <thead>
                  <tr>
                    <th />
                    {markets.map((m) => <th key={m.code}>{m.name}</th>)}
                  </tr>
                </thead>
                <tbody>
                  {products.map((p) => (
                    <tr key={p.code}>
                      <th>{p.name}</th>
                      {markets.map((m) => {
                        const f = d.fronts.find((x) => x.product.code === p.code && x.market.code === m.code);
                        return (
                          <td key={m.code}>
                            {f && (
                              <button className="card front" style={{ width: "100%" }} onClick={() => setOpen(f)}>
                                <Badge v={f.state} />
                                <div className="bar"><i style={{ width: `${(f.readiness_done / f.readiness_total) * 100}%` }} /></div>
                                <div className="small muted">
                                  {t("readiness")} {f.readiness_done}/{f.readiness_total} · {t("volume")}: {f.authorized_daily_volume}
                                </div>
                              </button>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }}
      </Async>
      {open && q.data && (
        <Editor key={open.id} f={open} criteria={q.data.readiness_criteria} onClose={() => setOpen(null)} onSaved={() => { setOpen(null); q.reload(); }} />
      )}
    </Page>
  );
}

function Editor({ f, criteria, onClose, onSaved }: { f: Front; criteria: string[]; onClose: () => void; onSaved: () => void }) {
  const { slug, can } = useWs();
  const { t } = useI18n();
  const [s, setS] = useState({ ...f, readiness: { ...f.readiness } });
  const [err, setErr] = useState<ApiError | null>(null);
  const ro = !can("fronts.write");
  const allReady = criteria.every((k) => s.readiness[k]);
  const save = async () => {
    setErr(null);
    try {
      await api(`/w/${slug}/fronts/${f.id}`, {
        method: "PATCH",
        body: { state: s.state, readiness: s.readiness, authorized_daily_volume: s.authorized_daily_volume, owner: s.owner ?? "", next_decision: s.next_decision ?? "" },
      });
      onSaved();
    } catch (e) {
      setErr(e as ApiError);
    }
  };
  return (
    <aside className="drawer" role="dialog" aria-label={`${f.product.name} × ${f.market.name}`}>
      <h1>{f.product.name} × {f.market.name}</h1>
      {f.note && <div className="notice">{f.note}</div>}
      <label>
        {t("state")}
        <select disabled={ro} value={s.state} onChange={(e) => setS({ ...s, state: e.target.value })}>
          {STATES.map((x) => <option key={x}>{x}</option>)}
        </select>
      </label>
      <fieldset className="card" disabled={ro}>
        <legend>{t("readiness")}</legend>
        {criteria.map((k) => (
          <label key={k} className="check">
            <input type="checkbox" checked={!!s.readiness[k]} onChange={(e) => setS({ ...s, readiness: { ...s.readiness, [k]: e.target.checked } })} />
            {k.replace(/_/g, " ")}
          </label>
        ))}
      </fieldset>
      <label>
        {t("volume")}
        <input type="number" min={0} disabled={ro || !allReady || ["radar", "pausada", "bloqueada"].includes(s.state)}
          value={s.authorized_daily_volume} onChange={(e) => setS({ ...s, authorized_daily_volume: Number(e.target.value) || 0 })} />
      </label>
      <label>
        {t("owner")}
        <input disabled={ro} value={s.owner ?? ""} onChange={(e) => setS({ ...s, owner: e.target.value })} />
      </label>
      <label>
        {t("next_decision")}
        <textarea disabled={ro} value={s.next_decision ?? ""} onChange={(e) => setS({ ...s, next_decision: e.target.value })} />
      </label>
      {err && <ErrorBox e={err} />}
      <div className="row">
        {!ro && <button className="btn" onClick={save}>{t("save")}</button>}
        <button className="btn ghost" onClick={onClose}>{t("cancel")}</button>
      </div>
    </aside>
  );
}
