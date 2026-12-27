import { useState } from "react";
import { api, ApiError } from "../api";
import { useWs } from "../App";
import { useI18n } from "../i18n";
import { Async, Badge, ErrorBox, Page, useApi } from "../ui";

type Metricas = { reach?: number; plays?: number; saves?: number; shares?: number; comments?: number; follows?: number; avg_watch_s?: number; t_horas?: number } | null;
type Post = {
  id: string; marca: string; status: string; plataforma: "instagram" | "youtube"; tema: string | null; criado: string; atualizado: string;
  publicado_em: string | null; permalink: string | null; agendado_para: string | null; aprovacao: { por?: string; em?: string; rejeitado?: string };
  factcheck_aprovado: boolean | null; duracao_s: number | null; tem_video: boolean; tem_capa: boolean; legenda: string | null;
  hashtags: string[]; issues: string[]; metricas: Metricas;
};
type Detalhe = Post & { metricas_serie: (NonNullable<Metricas>)[]; eventos: { ts: string; nivel: string; msg: string }[];
  roteiro: { titulo?: string; gancho?: string; cta?: string; fontes?: unknown[] }; factcheck: { aprovado?: boolean; problemas?: unknown[] } };
type Marca = { slug: string; nome: string; plataforma: string; autonomia: string; posts_por_dia: number; conta_conectada: boolean;
  status: Record<string, number>; publicados_7d: number };
type Visao = { disponivel: boolean; motivo?: string; modo: string; pode_aprovar: boolean; kill_switch_fabrica?: boolean;
  etapas: string[]; marcas: Marca[]; aguardando: Post[]; recentes: Post[] };

const STATUS_KIND: Record<string, string> = { publicado: "ok", aprovado: "tracked", aguardando_aprovacao: "warn", rejeitado: "bad",
  bloqueado: "bad", falhou: "bad" };
const ROTULO: Record<string, string> = { aguardando_aprovacao: "aguardando aprovação" };
const when = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString() : "—");
const n = (v: number | undefined) => (v === undefined || v === null ? "—" : v.toLocaleString());

export default function Social() {
  const { slug } = useWs();
  const { t } = useI18n();
  const [aba, setAba] = useState<"fila" | "publicados" | "producao">("fila");
  const [marca, setMarca] = useState("");
  const [aberto, setAberto] = useState<string | null>(null);
  const q = useApi<Visao>(`/w/${slug}/social`);
  return (
    <Page k="social" title={t("social")} art="wave" top={q.data && <Barra v={q.data} />}>
      <Async q={q}>
        {(v) => !v.disponivel ? (
          <div className="state" data-testid="social-off">
            <strong>Fábrica de conteúdo não conectada.</strong> {v.motivo}
          </div>
        ) : (
          <>
            <div className="grid" style={{ marginBottom: 18 }}>
              {v.marcas.map((m) => (
                <button key={m.slug} className="card tight" style={{ textAlign: "left", cursor: "pointer", outline: marca === m.slug ? "2px solid var(--mint)" : undefined }} aria-pressed={marca === m.slug} onClick={() => setMarca(marca === m.slug ? "" : m.slug)}>
                  <div className="eyebrow">{m.plataforma} · {m.autonomia}</div>
                  <strong>{m.nome}</strong>
                  <div className="small muted">{m.publicados_7d} publicados em 7 dias · {m.status.aguardando_aprovacao ?? 0} aguardando</div>
                  {!m.conta_conectada && m.plataforma === "instagram" && <Badge v="sem conta" kind="bad" />}
                </button>
              ))}
            </div>
            <div className="row tabs" role="tablist">
              {([["fila", `Aguardando aprovação (${v.aguardando.length})`], ["publicados", "Publicados"], ["producao", "Em produção"]] as const).map(([k, l]) => (
                <button key={k} role="tab" aria-selected={aba === k} className={`btn sm ${aba === k ? "" : "ghost"}`} onClick={() => setAba(k)}>{l}</button>
              ))}
            </div>
            {aba === "fila" && <Lista itens={v.aguardando.filter((p) => !marca || p.marca === marca)} abrir={setAberto} vazio="Nada aguardando aprovação." />}
            {aba === "publicados" && <Lista itens={v.recentes.filter((p) => !marca || p.marca === marca)} abrir={setAberto} vazio="Nenhum post publicado ainda." />}
            {aba === "producao" && <Producao slug={slug} marca={marca} abrir={setAberto} />}
          </>
        )}
      </Async>
      {aberto && q.data && <Gaveta id={aberto} v={q.data} fechar={() => { setAberto(null); q.reload(); }} />}
    </Page>
  );
}

function Barra({ v }: { v: Visao }) {
  return (
    <div className="notice" role="status" style={{ marginBottom: 18, flexWrap: "wrap", alignItems: "center" }}>
      Aprovação pelo painel: <Badge v={v.modo} kind={v.modo === "on" ? "ok" : v.modo === "dry_run" ? "warn" : "muted"} />
      {v.modo === "off" && " · só leitura (ligue a integração social em Integrações)"}
      {v.modo === "dry_run" && " · simulação: registra na auditoria sem mexer na fábrica"}
      {v.kill_switch_fabrica && <> · <Badge v="kill switch da fábrica ligado" kind="bad" /></>}
      {!v.pode_aprovar && " · seu papel só visualiza"}
    </div>
  );
}

function Lista({ itens, abrir, vazio }: { itens: Post[]; abrir: (id: string) => void; vazio: string }) {
  if (!itens.length) return <div className="state">{vazio}</div>;
  return (
    <div className="tablewrap">
      <table>
        <thead><tr><th>Post</th><th>Marca</th><th>Status</th><th>Quando</th><th>Desempenho</th></tr></thead>
        <tbody>
          {itens.map((p) => (
            <tr key={p.id}>
              <td><button className="link" onClick={(e) => { e.stopPropagation(); abrir(p.id); }}>{p.tema ?? p.id}</button>
                {p.duracao_s ? <div className="small muted">{Math.round(p.duracao_s)} s · {p.plataforma}</div> : <div className="small muted">{p.plataforma}</div>}</td>
              <td>{p.marca}</td>
              <td><Badge v={ROTULO[p.status] ?? p.status} kind={STATUS_KIND[p.status] ?? "muted"} /></td>
              <td>{when(p.publicado_em ?? p.atualizado)}</td>
              <td className="small muted">{p.metricas ? `${n(p.metricas.plays)} plays · ${n(p.metricas.reach)} alcance · ${n(p.metricas.saves)} salvos` : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Producao({ slug, marca, abrir }: { slug: string; marca: string; abrir: (id: string) => void }) {
  const st = ["pauta", "roteiro", "factcheck", "narracao", "render", "aprovado", "bloqueado", "falhou", "rejeitado"];
  const q = useApi<{ items: Post[] }>(`/w/${slug}/social/posts?${st.map((s) => `status=${s}`).join("&")}${marca ? `&marca=${marca}` : ""}`);
  return <Async q={q}>{(d) => <Lista itens={d.items} abrir={abrir} vazio="Nada em produção." />}</Async>;
}

function Gaveta({ id, v, fechar }: { id: string; v: Visao; fechar: () => void }) {
  const { slug } = useWs();
  const q = useApi<Detalhe>(`/w/${slug}/social/posts/${id}`);
  const [motivo, setMotivo] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  async function decidir(aprovar: boolean) {
    setBusy(true); setErr(null); setMsg(null);
    try {
      const r = await api<{ status: string; dry_run: boolean; mensagem?: string }>(`/w/${slug}/social/posts/${id}/decisao`,
        { method: "POST", body: { aprovar, motivo: aprovar ? null : motivo } });
      setMsg(r.dry_run ? r.mensagem ?? "Simulação registrada." : `Post ${r.status}. A fábrica publica no próximo ciclo, dentro da janela e da cota.`);
      q.reload();
    } catch (e) { setErr(e as ApiError); } finally { setBusy(false); }
  }
  return (
    <>
    <div className="scrim" onClick={fechar} />
    <aside className="drawer" role="dialog" aria-label="Post" style={{ width: "min(640px, 100%)" }}>
      <Async q={q}>
        {(p) => (
          <>
            <div className="eyebrow">{p.marca} · {p.plataforma}</div>
            <h1>{p.tema ?? p.id} <Badge v={ROTULO[p.status] ?? p.status} kind={STATUS_KIND[p.status] ?? "muted"} /></h1>
            {p.tem_video && <video data-testid="preview" controls preload="metadata" style={{ maxHeight: 420, borderRadius: 12, background: "#000" }}
              src={`/api/w/${slug}/social/posts/${p.id}/midia/video`} poster={p.tem_capa ? `/api/w/${slug}/social/posts/${p.id}/midia/capa` : undefined} />}
            {p.legenda && <pre className="card tight small" style={{ whiteSpace: "pre-wrap", margin: 0 }}>{p.legenda}{p.hashtags.length ? "\n\n" + p.hashtags.map((h) => `#${h}`).join(" ") : ""}</pre>}
            <div className="small muted">
              Fact-check: {p.factcheck_aprovado === true ? "aprovado" : p.factcheck_aprovado === false ? "reprovado" : "—"}
              {p.aprovacao.por && <> · decisão: {p.aprovacao.por} em {when(p.aprovacao.em)}{p.aprovacao.rejeitado && ` (${p.aprovacao.rejeitado})`}</>}
              {p.permalink && <> · <a href={p.permalink} target="_blank" rel="noreferrer noopener">ver publicado</a></>}
            </div>
            {p.issues.length > 0 && <ul className="notice warn small" style={{ display: "block" }}>{p.issues.map((i, k) => <li key={k}>{i}</li>)}</ul>}
            {p.status === "aguardando_aprovacao" && v.pode_aprovar && (
              <div className="card tight" data-testid="decisao">
                <div className="row">
                  <button className="btn" disabled={busy || v.modo === "off"} onClick={() => decidir(true)}>Aprovar publicação</button>
                  <input aria-label="Motivo da rejeição" placeholder="Motivo (obrigatório para rejeitar)" value={motivo} onChange={(e) => setMotivo(e.target.value)} />
                  <button className="btn ghost" disabled={busy || v.modo === "off" || !motivo.trim()} onClick={() => decidir(false)}>Rejeitar</button>
                </div>
                {v.modo === "off" && <div className="small muted" style={{ marginTop: 8 }}>Integração social em off: o painel só mostra. Aprovação continua na fábrica.</div>}
              </div>
            )}
            {msg && <div className="notice ok small" role="status">{msg}</div>}
            {err && <ErrorBox e={err} />}
            {p.metricas_serie.length > 0 && (
              <div className="tablewrap">
                <div className="term-h" style={{ padding: "12px 14px 0" }}>Desempenho</div>
                <table>
                  <thead><tr><th>Após</th><th>Plays</th><th>Alcance</th><th>Salvos</th><th>Compart.</th><th>Coment.</th><th>Seguidores</th></tr></thead>
                  <tbody>{p.metricas_serie.map((m) => (
                    <tr key={m.t_horas}><td>{m.t_horas} h</td><td>{n(m.plays)}</td><td>{n(m.reach)}</td><td>{n(m.saves)}</td><td>{n(m.shares)}</td><td>{n(m.comments)}</td><td>{n(m.follows)}</td></tr>
                  ))}</tbody>
                </table>
              </div>
            )}
            {p.eventos.length > 0 && (
              <div><div className="term-h">Linha do tempo</div><ul className="small" style={{ margin: 0, paddingLeft: 18 }}>{p.eventos.map((e, k) => <li key={k}><span className="muted">{when(e.ts)}</span> {e.msg}</li>)}</ul></div>
            )}
            <div className="row"><button className="btn ghost" onClick={fechar}>Fechar</button></div>
          </>
        )}
      </Async>
    </aside>
    </>
  );
}
