import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useWs } from "../App";
import { fmtDate, useI18n } from "../i18n";
import { Icon } from "../icons";
import { Async, Badge, Page, useApi } from "../ui";

type L = { total: number; items: { id: string; name: string; country: string | null; source: string | null; score: number | null; owner: string | null; people: number }[] };

export default function Accounts() {
  const { slug } = useWs();
  const { t } = useI18n();
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const r = useApi<L>(`/w/${slug}/accounts?limit=100${term ? `&q=${encodeURIComponent(term)}` : ""}`);
  return (
    <Page
      k="accounts"
      art="wave"
      title={t("accounts")}
      actions={
        <form className="row" onSubmit={(e) => { e.preventDefault(); setTerm(q.trim()); }}>
          <input aria-label={t("search")} placeholder={t("search")} value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 280 }} />
          <button className="btn ghost">{t("search")}</button>
        </form>
      }
    >
      <Async q={r} isEmpty={(d) => !d.items.length}>
        {(d) => (
          <div className="tablewrap">
            <table>
              <thead>
                <tr><th>Conta</th><th>País</th><th>{t("source")}</th><th className="num">Score</th><th className="num">{t("people")}</th><th>{t("owner")}</th></tr>
              </thead>
              <tbody>
                {d.items.map((a) => (
                  <tr key={a.id}>
                    <td><Link to={`/w/${slug}/accounts/${a.id}`}>{a.name}</Link></td>
                    <td>{a.country ?? "—"}</td>
                    <td>{a.source ?? "—"}</td>
                    <td className="num">{a.score ?? "—"}</td>
                    <td className="num">{a.people}</td>
                    <td>{a.owner ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="small muted" style={{ padding: 8 }}>{d.total}</div>
          </div>
        )}
      </Async>
    </Page>
  );
}

type A = {
  account: { name: string; country: string | null; source: string | null; score: number | null; score_reasons: unknown; owner: string | null };
  people: { id: string; name: string | null; persona: string | null; phone: string | null; email: string | null }[];
  conversations: { id: string; channel: string; system: string; status: string | null; labels: string[]; deep_link: string | null; last_inbound_at: string | null; human_takeover_until: string | null }[];
  timeline: { at: string; direction: string; author: string; channel: string; body: string | null; status: string | null }[];
  consents: { channel: string; purpose: string; status: string; jurisdiction: string | null; granted_at: string; expires_at: string | null }[];
  pii_masked: boolean;
};

export function Account360() {
  const { slug } = useWs();
  const { id } = useParams();
  const { t, lang } = useI18n();
  const r = useApi<A>(`/w/${slug}/accounts/${id}`);
  return (
    <Page k="accounts" art={null} title={r.data?.account.name ?? t("accounts")} actions={<Link className="btn ghost sm" to={`/w/${slug}/accounts`}>← {t("back")}</Link>}>
      <Async q={r}>
        {(a) => (
          <>
            {a.pii_masked && <div className="notice warn"><Icon name="shield" size={18} />{t("pii_masked")}</div>}
            <div className="grid">
              <div className="card"><div className="muted small">País</div><div className="metric v" style={{ fontSize: 22 }}>{a.account.country ?? "—"}</div></div>
              <div className="card"><div className="muted small">{t("source")}</div>{a.account.source ?? "—"}</div>
              <div className="card"><div className="muted small">Score</div>{a.account.score ?? "—"}</div>
              <div className="card"><div className="muted small">{t("owner")}</div>{a.account.owner ?? "—"}</div>
            </div>
            <div className="card">
              <h2>{t("people")}</h2>
              {a.people.length ? (
                <table><tbody>{a.people.map((p) => (
                  <tr key={p.id}><td>{p.name ?? "—"}</td><td>{p.persona ?? ""}</td><td>{p.phone ?? "—"}</td><td>{p.email ?? "—"}</td></tr>
                ))}</tbody></table>
              ) : <div className="muted">{t("empty")}</div>}
            </div>
            <div className="card">
              <h2>{t("conversations")}</h2>
              {a.conversations.length ? (
                <table><tbody>{a.conversations.map((c) => (
                  <tr key={c.id}>
                    <td>{c.channel} · {c.system}</td>
                    <td>{c.status && <Badge v={c.status} kind="radar" />} {c.labels.map((l) => <Badge key={l} v={l} kind="radar" />)}</td>
                    <td>{c.human_takeover_until && <Badge v="humano" kind="partial" />}</td>
                    <td>{c.deep_link ? <a href={c.deep_link} target="_blank" rel="noreferrer noopener">abrir ↗</a> : ""}</td>
                  </tr>
                ))}</tbody></table>
              ) : <div className="muted">{t("empty")}</div>}
            </div>
            <div className="card">
              <h2>{t("consents")}</h2>
              {a.consents.length ? (
                <table><tbody>{a.consents.map((c, i) => (
                  <tr key={i}><td>{c.channel}</td><td>{c.purpose}</td><td><Badge v={c.status} kind={c.status === "granted" ? "ok" : "error"} /></td><td>{c.jurisdiction ?? ""}</td><td>{fmtDate(c.granted_at, lang)}</td></tr>
                ))}</tbody></table>
              ) : <div className="muted">{t("empty")}</div>}
            </div>
            <div className="card">
              <h2>{t("timeline")}</h2>
              {a.timeline.length ? (
                <table><tbody>{a.timeline.map((m, i) => (
                  <tr key={i}>
                    <td className="small muted" style={{ whiteSpace: "nowrap" }}>{fmtDate(m.at, lang)}</td>
                    <td><Badge v={m.direction === "in" ? "←" : "→"} kind={m.direction === "in" ? "radar" : "ok"} /> <span className="small muted">{m.author} · {m.channel}</span></td>
                    <td>{m.body}</td>
                  </tr>
                ))}</tbody></table>
              ) : <div className="muted">{t("empty")}</div>}
            </div>
          </>
        )}
      </Async>
    </Page>
  );
}
