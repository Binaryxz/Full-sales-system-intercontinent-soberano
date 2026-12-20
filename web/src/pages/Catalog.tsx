import { useState } from "react";
import { api, ApiError } from "../api";
import { useWs } from "../App";
import { useI18n } from "../i18n";
import { Async, Badge, ErrorBox, Page, useApi } from "../ui";

type Item = { id: string; kind: string; key: string; version: number; title: string; status: string; product: string | null; market: string | null; channel: string | null; language: string | null; claims: string[]; source: Record<string, string>; approved_by: string | null };
type Detail = { id: string; title: string; status: string; content: unknown; source: Record<string, string>; claims: string[] };

export default function Catalog() {
  const { slug } = useWs();
  const { t } = useI18n();
  const [kind, setKind] = useState("");
  const q = useApi<{ items: Item[] }>(`/w/${slug}/catalog${kind ? `?kind=${kind}` : ""}`);
  const [open, setOpen] = useState<string | null>(null);
  const kinds = ["template", "experiment", "knowledge", "playbook", "learning", "prompt", "play"];
  return (
    <Page
      k="catalog"
      art="rings"
      title={t("catalog")}
      actions={
        <select aria-label="tipo" style={{ width: 220 }} value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">{t("all")}</option>
          {kinds.map((k) => <option key={k}>{k}</option>)}
        </select>
      }
    >
      <Async q={q} isEmpty={(d) => !d.items.length}>
        {(d) => (
          <div className="tablewrap">
            <table>
              <thead><tr><th>Tipo</th><th>Título</th><th>Escopo</th><th>{t("status")}</th><th>{t("source")}</th></tr></thead>
              <tbody>
                {d.items.map((i) => (
                  <tr key={i.id}>
                    <td><Badge v={i.kind} kind="radar" /></td>
                    <td>
                      <button className="link" onClick={() => setOpen(i.id)}>{i.title}</button>
                      {i.claims.length > 0 && <div className="small" style={{ color: "var(--warn)" }}>⚠ {i.claims.length} alegação(ões)</div>}
                    </td>
                    <td className="small">{[i.product, i.market, i.channel, i.language].filter(Boolean).join(" · ") || "—"}</td>
                    <td><Badge v={i.status} /></td>
                    <td className="small muted">{i.source?.repo}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Async>
      {open && <ItemDrawer id={open} onClose={() => setOpen(null)} onDone={() => { setOpen(null); q.reload(); }} />}
    </Page>
  );
}

function ItemDrawer({ id, onClose, onDone }: { id: string; onClose: () => void; onDone: () => void }) {
  const { slug, can } = useWs();
  const { t } = useI18n();
  const q = useApi<Detail>(`/w/${slug}/catalog/${id}`);
  const [comment, setComment] = useState("");
  const [err, setErr] = useState<ApiError | null>(null);
  const decide = async (decision: "approve" | "reject") => {
    setErr(null);
    try {
      await api(`/w/${slug}/catalog/${id}/decision`, { method: "POST", body: { decision, comment } });
      onDone();
    } catch (e) {
      setErr(e as ApiError);
    }
  };
  return (
    <>
    <div className="scrim" onClick={onClose} />
    <aside className="drawer" role="dialog" aria-label="item">
      <Async q={q}>
        {(d) => (
          <>
            <h1>{d.title}</h1>
            <Badge v={d.status} />
            <div className="small muted">{Object.entries(d.source).map(([k, v]) => `${k}: ${v}`).join(" · ")}</div>
            {d.claims.length > 0 && (
              <div className="notice bad">
                {t("claims_need_evidence")}
                <ul>{d.claims.map((c, i) => <li key={i}>{c}</li>)}</ul>
              </div>
            )}
            <div className="term-h">Conteúdo</div>
            <pre>{typeof d.content === "string" ? d.content : JSON.stringify(d.content, null, 2)}</pre>
            {can("catalog.approve") && (
              <>
                <label>
                  {t("evidence")}
                  <textarea value={comment} onChange={(e) => setComment(e.target.value)} />
                </label>
                {err && <ErrorBox e={err} />}
                <div className="row">
                  <button className="btn" disabled={d.claims.length > 0 && !comment.trim()} onClick={() => decide("approve")}>{t("approve")}</button>
                  <button className="btn danger" onClick={() => decide("reject")}>{t("reject")}</button>
                </div>
              </>
            )}
          </>
        )}
      </Async>
      <button className="btn ghost" onClick={onClose}>{t("cancel")}</button>
    </aside>
    </>
  );
}
