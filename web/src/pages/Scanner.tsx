import { useState } from "react";
import { api, ApiError, upload } from "../api";
import { useWs } from "../App";
import { useI18n } from "../i18n";
import { Async, Badge, ErrorBox, Page, useApi } from "../ui";

type Achado = { nivel: "ruim" | "atencao" | "bom" | "info"; area: string; texto: string };
type Caixa = { account_id: number; account: string; id: number; name: string; channel: string; phone?: string | null; email?: string | null;
  janela?: Record<string, number>; primeira_resposta_mediana_min?: number | null };
type Abertura = { account_id: number; inbox_id: number; inbox: string; abertura: string; exemplo: string; enviadas: number;
  read?: number; delivered?: number; failed?: number; resposta_humana?: number; positivo?: number; optout?: number; reclamacao?: number; robo?: number;
  taxa_resposta: number; taxa_positiva: number; taxa_optout: number; taxa_reclamacao: number; taxa_falha: number; taxa_leitura: number };
type Numero = { inbox_id: number; inbox: string; display_phone_number?: string; verified_name?: string; quality_rating?: string;
  messaging_limit_tier?: string; status?: string; calling?: string; name_status?: string; erro?: string };
type Modelo = { waba_id: string; name: string; category: string; status: string; language: string; quality?: string; rejected_reason?: string };
type Snap = { id: number; generated_at: string; window_days: number; source: string; created_by: string; conversas: number;
  accounts: { id: number; name: string; total?: number; open?: number; unassigned?: number }[]; inboxes: Caixa[]; openings: Abertura[];
  findings: Achado[]; meta_numbers: Numero[]; meta_templates: Modelo[]; labels: Record<string, Record<string, number>>;
  stages: Record<string, Record<string, Record<string, number>>>; calls: Record<string, Record<string, number>> };
type Visao = { live_disponivel: boolean; rodando: boolean; snapshot: Snap | null; historico?: { id: number; generated_at: string; window_days: number; por: string }[] };
type ConvResumo = { account_id: number; inbox_id: number; id: number; status: string; labels: string[]; contato: string; telefone: string | null;
  iniciada_por: string; ultima_atividade: number; classes: Record<string, number>; sem_resposta_nossa: boolean; ultima: string; mensagens: number };
type Msg = { t: number; de: "nos" | "contato"; status?: string; classe?: string | null; texto: string; autor?: string };

const pct = (x?: number) => (x === undefined || x === null ? "—" : `${(x * 100).toFixed(1)}%`);
const NIVEL: Record<string, string> = { ruim: "bad", atencao: "warn", bom: "ok", info: "muted" };
const QUAL: Record<string, string> = { GREEN: "ok", YELLOW: "warn", RED: "bad" };
const quando = (t?: number) => (t ? new Date(t * 1000).toLocaleString() : "—");

export default function Scanner() {
  const { slug, can } = useWs();
  const { t } = useI18n();
  const q = useApi<Visao>(`/w/${slug}/scanner`);
  const [aba, setAba] = useState<"achados" | "disparos" | "caixas" | "conversas" | "numeros" | "etapas">("achados");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  async function importar(f: File | undefined) {
    if (!f) return;
    setBusy(true); setErr(null); setMsg(null);
    try {
      const r = await upload<{ gravados: Record<string, number> }>(`/w/${slug}/scanner/importar`, { arquivo: f });
      setMsg(`Snapshot importado (${Object.keys(r.gravados).join(", ")}).`); q.reload();
    } catch (e) { setErr(e as ApiError); } finally { setBusy(false); }
  }
  async function rodar() {
    setBusy(true); setErr(null); setMsg(null);
    try { await api(`/w/${slug}/scanner/rodar?dias=30`, { method: "POST" }); setMsg("Varredura iniciada em segundo plano (somente leitura). Atualize em alguns minutos."); q.reload(); }
    catch (e) { setErr(e as ApiError); } finally { setBusy(false); }
  }
  const acoes = can("scanner.write") && (
    <>
      <label className="btn sm ghost" style={{ cursor: "pointer" }}>
        Importar snapshot<input type="file" accept="application/json,.json" hidden disabled={busy} onChange={(e) => importar(e.target.files?.[0])} />
      </label>
      {q.data?.live_disponivel && <button className="btn sm" disabled={busy || q.data.rodando} onClick={rodar}>{q.data.rodando ? "Varrendo…" : "Varrer agora"}</button>}
    </>
  );
  return (
    <Page k="scanner" title={t("scanner")} art={null} actions={acoes}>
      {msg && <div className="notice" role="status">{msg}</div>}
      {err && <ErrorBox e={err} />}
      <Async q={q}>
        {(v) => !v.snapshot ? (
          <div className="state">Nenhuma varredura ainda. {v.live_disponivel ? "Use \"Varrer agora\"." : "Importe um snapshot gerado por `bx scanner` (o token do Chatwoot não fica neste servidor)."}</div>
        ) : (
          <>
            <Resumo s={v.snapshot} />
            <div className="row tabs" role="tablist">
              {([["achados", `Bem e mal (${v.snapshot.findings.length})`], ["disparos", `Disparos (${v.snapshot.openings.length})`],
                 ["caixas", `Caixas e e-mail (${v.snapshot.inboxes.length})`], ["conversas", `Conversas (${v.snapshot.conversas})`],
                 ["numeros", "Números, modelos e ligação"], ["etapas", "Etapas e etiquetas"]] as const).map(([k, l]) => (
                <button key={k} role="tab" aria-selected={aba === k} className={`btn sm ${aba === k ? "" : "ghost"}`} onClick={() => setAba(k)}>{l}</button>
              ))}
            </div>
            {aba === "achados" && <Achados s={v.snapshot} />}
            {aba === "disparos" && <Disparos s={v.snapshot} />}
            {aba === "caixas" && <Caixas s={v.snapshot} />}
            {aba === "conversas" && <Conversas s={v.snapshot} />}
            {aba === "numeros" && <Numeros s={v.snapshot} />}
            {aba === "etapas" && <Etapas s={v.snapshot} />}
          </>
        )}
      </Async>
    </Page>
  );
}

function Resumo({ s }: { s: Snap }) {
  const ruins = s.findings.filter((f) => f.nivel === "ruim").length;
  const bons = s.findings.filter((f) => f.nivel === "bom").length;
  const pend = s.inboxes.reduce((a, i) => a + (i.janela?.sem_resposta_nossa ?? 0), 0);
  return (
    <div className="grid" style={{ marginBottom: 18 }}>
      <div className="card tight"><div className="eyebrow">Varredura</div><strong>{new Date(s.generated_at).toLocaleString()}</strong>
        <div className="small muted">janela de {s.window_days} dias · {s.created_by} · fonte {s.source}</div></div>
      {s.accounts.map((a) => (
        <div key={a.id} className="card tight"><div className="eyebrow">Conta {a.id}</div><strong>{a.name}</strong>
          <div className="small muted">{a.total?.toLocaleString() ?? "—"} conversas · {a.open?.toLocaleString() ?? "—"} abertas · {a.unassigned?.toLocaleString() ?? "—"} sem dono</div></div>
      ))}
      <div className="card tight"><div className="eyebrow">Achados</div><strong>{ruins} problemas · {bons} pontos fortes</strong>
        <div className="small muted">{pend} conversas com pessoa esperando resposta nossa</div></div>
    </div>
  );
}

function Achados({ s }: { s: Snap }) {
  if (!s.findings.length) return <div className="state">Nenhum achado nesta janela.</div>;
  return (
    <div className="tablewrap"><table>
      <thead><tr><th>Nível</th><th>Área</th><th>O que vimos</th></tr></thead>
      <tbody>{s.findings.map((f, i) => (
        <tr key={i}><td><Badge v={f.nivel} kind={NIVEL[f.nivel]} /></td><td>{f.area}</td><td>{f.texto}</td></tr>
      ))}</tbody>
    </table></div>
  );
}

function Disparos({ s }: { s: Snap }) {
  const [aberto, setAberto] = useState<number | null>(null);
  if (!s.openings.length) return <div className="state">Nenhuma abertura com 5+ envios na janela.</div>;
  return (
    <>
      <p className="small muted">Cada linha é uma mensagem de abertura (o 1º texto nosso da conversa, com nome e números normalizados). Resposta humana exclui robô de atendimento; reclamação é ofensa/denúncia/"não pedi"; SAIR é opt-out.</p>
      <div className="tablewrap"><table>
        <thead><tr><th>Abertura</th><th>Caixa</th><th>Envios</th><th>Lidas</th><th>Falha</th><th>Resposta humana</th><th>Positiva</th><th>SAIR</th><th>Reclamação</th><th>Robô</th></tr></thead>
        <tbody>{s.openings.map((o, i) => (
          <tr key={i}>
            <td style={{ maxWidth: 360 }}><button className="link" onClick={() => setAberto(aberto === i ? null : i)}>{o.abertura.slice(0, 80)}{o.abertura.length > 80 ? "…" : ""}</button>
              {aberto === i && <pre className="card tight small" style={{ whiteSpace: "pre-wrap", marginTop: 6 }}>{o.exemplo}</pre>}</td>
            <td>{o.inbox}</td><td>{o.enviadas}</td><td>{pct(o.taxa_leitura)}</td>
            <td>{o.taxa_falha >= 0.2 ? <Badge v={pct(o.taxa_falha)} kind="bad" /> : pct(o.taxa_falha)}</td>
            <td>{o.taxa_resposta >= 0.08 ? <Badge v={pct(o.taxa_resposta)} kind="ok" /> : pct(o.taxa_resposta)}</td>
            <td>{pct(o.taxa_positiva)}</td>
            <td>{o.taxa_optout >= 0.03 ? <Badge v={pct(o.taxa_optout)} kind="warn" /> : pct(o.taxa_optout)}</td>
            <td>{o.taxa_reclamacao >= 0.01 ? <Badge v={pct(o.taxa_reclamacao)} kind="bad" /> : pct(o.taxa_reclamacao)}</td>
            <td>{o.robo ?? 0}</td>
          </tr>
        ))}</tbody>
      </table></div>
    </>
  );
}

function Caixas({ s }: { s: Snap }) {
  return (
    <div className="tablewrap"><table>
      <thead><tr><th>Conta / caixa</th><th>Canal</th><th>Ativas</th><th>Iniciadas por nós</th><th>Por eles</th><th>Recebidas</th><th>Enviadas</th><th>Falhas</th><th>Com pessoa</th><th>Positivas</th><th>SAIR</th><th>Esperando nós</th><th>1ª resposta (mediana)</th></tr></thead>
      <tbody>{s.inboxes.map((i) => { const j = i.janela ?? {}; return (
        <tr key={i.id}>
          <td>{i.account}<div className="small muted">{i.id} · {i.name} {i.phone ?? i.email ?? ""}</div></td>
          <td>{i.channel}</td><td>{j.conversas_ativas ?? 0}</td><td>{j.outbound_iniciadas ?? 0}</td><td>{j.inbound_iniciadas ?? 0}</td>
          <td>{j.msgs_in ?? 0}</td><td>{j.msgs_out ?? 0}</td><td>{j.out_failed ?? 0}</td><td>{j.conversas_com_humano ?? 0}</td>
          <td>{j.conversas_positivas ?? 0}</td><td>{j.conversas_optout ?? 0}</td>
          <td>{(j.sem_resposta_nossa ?? 0) >= 5 ? <Badge v={String(j.sem_resposta_nossa)} kind="bad" /> : j.sem_resposta_nossa ?? 0}</td>
          <td>{i.primeira_resposta_mediana_min == null ? "—" : `${i.primeira_resposta_mediana_min} min`}</td>
        </tr>); })}</tbody>
    </table></div>
  );
}

function Conversas({ s }: { s: Snap }) {
  const { slug } = useWs();
  const [f, setF] = useState({ inbox: "", classe: "", sem: false, q: "" });
  const [pagina, setPagina] = useState(1);
  const [aberta, setAberta] = useState<{ a: number; id: number } | null>(null);
  const qs = new URLSearchParams({ limite: "50", pagina: String(pagina), ...(f.inbox ? { inbox: f.inbox } : {}), ...(f.classe ? { classe: f.classe } : {}),
    ...(f.sem ? { sem_resposta: "true" } : {}), ...(f.q ? { q: f.q } : {}) });
  const q = useApi<{ total: number; itens: ConvResumo[] }>(`/w/${slug}/scanner/conversas?${qs}`);
  return (
    <>
      <div className="row" style={{ gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
        <select aria-label="Caixa" value={f.inbox} onChange={(e) => { setPagina(1); setF({ ...f, inbox: e.target.value }); }}>
          <option value="">Todas as caixas</option>{s.inboxes.map((i) => <option key={i.id} value={i.id}>{i.account} · {i.name}</option>)}
        </select>
        <select aria-label="Tipo de resposta" value={f.classe} onChange={(e) => { setPagina(1); setF({ ...f, classe: e.target.value }); }}>
          <option value="">Qualquer resposta</option>{["positivo", "pergunta", "humano", "negativo", "optout", "reclamacao", "robo"].map((c) => <option key={c}>{c}</option>)}
        </select>
        <label className="small"><input type="checkbox" checked={f.sem} onChange={(e) => { setPagina(1); setF({ ...f, sem: e.target.checked }); }} /> esperando resposta nossa</label>
        <input placeholder="Buscar nome ou texto" value={f.q} onChange={(e) => { setPagina(1); setF({ ...f, q: e.target.value }); }} />
      </div>
      <Async q={q} isEmpty={(d) => !d.itens.length}>
        {(d) => (
          <>
            <div className="small muted">{d.total} conversas</div>
            <div className="tablewrap"><table>
              <thead><tr><th>Contato</th><th>Caixa</th><th>Início</th><th>Respostas</th><th>Última mensagem</th><th>Atividade</th></tr></thead>
              <tbody>{d.itens.map((c) => (
                <tr key={`${c.account_id}-${c.id}`}>
                  <td><button className="link" onClick={() => setAberta({ a: c.account_id, id: c.id })}>{c.contato || `#${c.id}`}</button>
                    <div className="small muted">{c.telefone ?? ""} {c.labels.map((l) => <Badge key={l} v={l} kind="muted" />)}</div></td>
                  <td>{s.inboxes.find((i) => i.id === c.inbox_id)?.name ?? c.inbox_id}</td>
                  <td>{c.iniciada_por === "nos" ? "nós" : "contato"}</td>
                  <td className="small">{Object.entries(c.classes).map(([k, n]) => `${k} ${n}`).join(" · ") || "—"}</td>
                  <td className="small" style={{ maxWidth: 320 }}>{c.sem_resposta_nossa && <Badge v="esperando nós" kind="warn" />} {c.ultima}</td>
                  <td className="small muted">{quando(c.ultima_atividade)}</td>
                </tr>
              ))}</tbody>
            </table></div>
            <div className="row" style={{ gap: 8, marginTop: 10 }}>
              <button className="btn sm ghost" disabled={pagina <= 1} onClick={() => setPagina(pagina - 1)}>Anterior</button>
              <button className="btn sm ghost" disabled={pagina * 50 >= d.total} onClick={() => setPagina(pagina + 1)}>Próxima</button>
            </div>
          </>
        )}
      </Async>
      {aberta && <Historico a={aberta.a} id={aberta.id} fechar={() => setAberta(null)} />}
    </>
  );
}

function Historico({ a, id, fechar }: { a: number; id: number; fechar: () => void }) {
  const { slug } = useWs();
  const q = useApi<{ contato: string; telefone: string | null; email: string | null; labels: string[]; atributos: Record<string, unknown>; historico: Msg[]; deep_link: string }>(`/w/${slug}/scanner/conversas/${a}/${id}`);
  return (
    <>
      <div className="scrim" onClick={fechar} />
      <aside className="drawer" role="dialog" aria-label="Histórico da conversa" style={{ width: "min(640px, 100%)" }}>
        <Async q={q}>
          {(c) => (
            <>
              <div className="eyebrow">Conta {a} · conversa {id}</div>
              <h1>{c.contato || `#${id}`}</h1>
              <div className="small muted">{c.telefone ?? ""} {c.email ?? ""} · <a className="link" href={c.deep_link} target="_blank" rel="noopener noreferrer">abrir no Chatwoot</a></div>
              {Object.keys(c.atributos || {}).length > 0 && <div className="small">{Object.entries(c.atributos).map(([k, v]) => <Badge key={k} v={`${k}: ${String(v)}`} kind="muted" />)}</div>}
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {c.historico.map((m, i) => (
                  <div key={i} className="card tight" style={{ alignSelf: m.de === "nos" ? "flex-end" : "flex-start", maxWidth: "88%" }}>
                    <div className="small muted">{m.de === "nos" ? `nós${m.autor ? ` · ${m.autor}` : ""}${m.status ? ` · ${m.status}` : ""}` : `contato${m.classe ? ` · ${m.classe}` : ""}`} · {quando(m.t)}</div>
                    <div style={{ whiteSpace: "pre-wrap" }}>{m.texto}</div>
                  </div>
                ))}
              </div>
              <button className="btn ghost" onClick={fechar}>Fechar</button>
            </>
          )}
        </Async>
      </aside>
    </>
  );
}

function Numeros({ s }: { s: Snap }) {
  return (
    <>
      <h3>Números do WhatsApp na Meta</h3>
      {!s.meta_numbers.length ? <div className="state">Sem leitura da Meta nesta varredura.</div> : (
        <div className="tablewrap"><table>
          <thead><tr><th>Caixa</th><th>Número</th><th>Qualidade</th><th>Limite</th><th>Status</th><th>Ligação (Calling API)</th></tr></thead>
          <tbody>{s.meta_numbers.map((n) => (
            <tr key={n.inbox_id}><td>{n.inbox}<div className="small muted">{n.verified_name ?? ""}</div></td>
              <td>{n.display_phone_number ?? "—"}</td>
              <td>{n.erro ? <Badge v="sem leitura" kind="warn" /> : <Badge v={n.quality_rating ?? "—"} kind={QUAL[n.quality_rating ?? ""] ?? "muted"} />}</td>
              <td>{n.messaging_limit_tier ?? "—"}</td><td>{n.status ?? n.erro ?? "—"}</td><td>{n.calling ?? "—"}</td></tr>
          ))}</tbody>
        </table></div>
      )}
      <h3>Ligação nas conversas</h3>
      {Object.entries(s.calls).every(([, c]) => !Object.keys(c).length) ? <div className="state">Nenhuma etiqueta de ligação na janela.</div> :
        Object.entries(s.calls).map(([a, c]) => <div key={a} className="small">Conta {a}: {Object.entries(c).map(([k, n]) => <Badge key={k} v={`${k} ${n}`} kind="muted" />)}</div>)}
      <h3>Modelos (templates) na Meta</h3>
      {!s.meta_templates.length ? <div className="state">Sem modelos lidos.</div> : (
        <div className="tablewrap"><table>
          <thead><tr><th>Modelo</th><th>Categoria</th><th>Status</th><th>Idioma</th><th>Qualidade</th></tr></thead>
          <tbody>{s.meta_templates.map((m) => (
            <tr key={`${m.waba_id}-${m.name}-${m.language}`}><td>{m.name}</td><td>{m.category}</td>
              <td><Badge v={m.status} kind={m.status === "APPROVED" ? "ok" : m.status === "REJECTED" ? "bad" : "warn"} />{m.rejected_reason && m.rejected_reason !== "NONE" ? <span className="small muted"> {m.rejected_reason}</span> : null}</td>
              <td>{m.language}</td><td>{m.quality ?? "—"}</td></tr>
          ))}</tbody>
        </table></div>
      )}
    </>
  );
}

function Etapas({ s }: { s: Snap }) {
  return (
    <div className="grid">
      {s.accounts.map((a) => (
        <div key={a.id} className="card">
          <div className="eyebrow">Conta {a.id} · {a.name}</div>
          <h3>Etiquetas</h3>
          <div>{Object.entries(s.labels[String(a.id)] ?? {}).map(([k, n]) => <Badge key={k} v={`${k} ${n}`} kind="muted" />)}{!Object.keys(s.labels[String(a.id)] ?? {}).length && <span className="small muted">nenhuma</span>}</div>
          <h3>Etapas e atributos dos agentes</h3>
          {Object.entries(s.stages[String(a.id)] ?? {}).map(([attr, vals]) => (
            <div key={attr} className="small"><strong>{attr}</strong>: {Object.entries(vals).map(([k, n]) => `${k} ${n}`).join(" · ")}</div>
          ))}
          {!Object.keys(s.stages[String(a.id)] ?? {}).length && <span className="small muted">nenhum atributo de etapa</span>}
        </div>
      ))}
    </div>
  );
}
