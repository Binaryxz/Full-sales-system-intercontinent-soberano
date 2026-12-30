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
    <Page k="social" title={t("social")} art="wave" top={q.data?.disponivel && <Barra v={q.data} />}>
      <PostsAgente />
      <Async q={q}>
        {(v) => !v.disponivel ? (
          <div className="notice small" data-testid="social-off" style={{ display: "block" }}>
            <strong>Vídeo ainda não é produzido aqui.</strong> A fábrica de vídeo não está instalada neste servidor. Post de imagem funciona pela fila acima.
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

type PostA = { id: string; marca: string; status: string; tema: string | null; gancho: string | null; legenda: string | null; cta: string | null;
  criado: string; motivo: string | null; tem_imagem: boolean; erro: string | null; incerto: boolean; permalink: string | null; publicado_em: string | null };
type Conta = { id: string; usuario: string | null };
type Insta = { modo: string; token: boolean; faltam: string[]; erro: string | null; contas: Conta[]; para_ligar: Conta[] };
type Fila = { pode_aprovar: boolean; aprovar: PostA[]; prontos: PostA[]; publicados: PostA[] };

function PostsAgente() {
  const { slug, can } = useWs();
  const q = useApi<Fila>(`/w/${slug}/social/agente`);
  const ig = useApi<Insta>(`/w/${slug}/social/instagram`);
  const [aba, setAba] = useState<"aprovar" | "prontos" | "publicados">("aprovar");
  const [msg, setMsg] = useState<string | null>(null);
  const [gerando, setGerando] = useState(false);
  async function gerar() {
    setGerando(true); setMsg("Escrevendo os posts. Pode levar até um minuto.");
    try {
      const r = await api<{ status: string; resultado: { pautas?: number }; erro: string | null }>(`/w/${slug}/executor/rodar`,
        { method: "POST", body: { atuacao: "social_conteudo", tarefa: "pautas" } });
      setMsg(r.status === "executada" ? `${r.resultado.pautas ?? 0} posts novos para aprovar.`
        : r.status === "simulada" ? "O executor está em simulação, então nada foi criado. Ligue em Começar o dia > Ligar tudo."
        : `Não saiu nenhum post: ${r.erro ?? "a IA não respondeu"}.`);
      setAba("aprovar");
    } catch (e) {
      const x = e as ApiError;
      setMsg([0, 502, 504].includes(x.status) ? "Está demorando mais que o normal. Clique em Atualizar daqui a pouco." : `Falhou: ${x.message}`);
    } finally { setGerando(false); q.reload(); }
  }
  return (
    <section className="card" style={{ marginBottom: 18 }} data-testid="posts-agente">
      <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
        <h2 style={{ margin: 0 }}>Posts do agente</h2>
        <div className="row">
          {slug === "binary" && can("executor.write") && <button className="btn sm" disabled={gerando} onClick={gerar}>{gerando ? "Escrevendo..." : "Gerar posts agora"}</button>}
          <button className="btn sm ghost" onClick={() => q.reload()}>Atualizar</button>
        </div>
      </div>
      {msg && <div className="small" role="status" style={{ marginTop: 8 }}>{msg}</div>}
      <Async q={ig}>{(v) => <Instagram v={v} feito={ig.reload} />}</Async>
      <Async q={q}>{(f) => (
        <>
          <div className="row tabs" role="tablist" style={{ marginTop: 12 }}>
            {([["aprovar", "Para aprovar"], ["prontos", "Prontos para postar"], ["publicados", "Publicados"]] as const).map(([k, l]) => (
              <button key={k} role="tab" aria-selected={aba === k} className={`btn sm ${aba === k ? "" : "ghost"}`} onClick={() => setAba(k)}>{l} ({f[k].length})</button>))}
          </div>
          {!f[aba].length && <div className="state">{aba === "aprovar" ? "Nenhum post esperando você. Clique em Gerar posts agora." : aba === "prontos" ? "Nenhum post aprovado esperando publicação." : "Nenhum post marcado como publicado."}</div>}
          <div style={{ display: "grid", gap: 12 }}>{f[aba].map((p) => <CartaoPost key={p.id} p={p} pode={f.pode_aprovar} contas={ig.data?.contas ?? []} feito={q.reload} />)}</div>
        </>)}
      </Async>
    </section>
  );
}

function Instagram({ v, feito }: { v: Insta; feito: () => void }) {
  const { slug } = useWs();
  const [err, setErr] = useState<string | null>(null);
  const [posts, setPosts] = useState<{ id: string; legenda: string; permalink: string; em: string; curtidas: number | null; comentarios: number | null; alcance: number | null; salvos: number | null }[] | null>(null);
  async function ligar(id: string, l: boolean) {
    setErr(null);
    try { await api(`/w/${slug}/social/instagram/contas`, { method: "POST", body: { conta_id: id, ligar: l } }); feito(); } catch (e) { setErr((e as ApiError).message); }
  }
  async function ver(id: string) {
    setErr(null);
    try { setPosts((await api<{ itens: NonNullable<typeof posts> }>(`/w/${slug}/social/instagram/${id}/posts`)).itens); } catch (e) { setErr((e as ApiError).message); }
  }
  return (
    <div className="card tight" style={{ marginTop: 12 }} data-testid="instagram">
      <strong>Instagram</strong>
      {!v.token && <div className="small">Falta o token da Meta. Guarde no cofre, no campo "Meta · token normal".</div>}
      {v.erro && <div className="small" role="alert">A Meta respondeu: {v.erro}</div>}
      {v.token && v.faltam.length > 0 && <div className="small">O token guardado não tem estas permissões: {v.faltam.join(", ")}. Gere um token com elas e guarde no cofre, no campo "Meta · token normal".</div>}
      {v.contas.map((c) => <div key={c.id} className="row" style={{ gap: 8, marginTop: 6 }}><span>@{c.usuario}</span>
        <button className="btn sm ghost" onClick={() => ver(c.id)}>Ver desempenho</button><button className="btn sm ghost" onClick={() => ligar(c.id, false)}>Desligar</button></div>)}
      {v.para_ligar.map((c) => <div key={c.id} className="row" style={{ gap: 8, marginTop: 6 }}><span>@{c.usuario}</span><button className="btn sm" onClick={() => ligar(c.id, true)}>Ligar aqui</button></div>)}
      {v.contas.length > 0 && v.modo !== "on" && <div className="small">Publicação em {v.modo}: ligue em Começar o dia, Ligar tudo.</div>}
      {posts && <div className="tablewrap"><table><thead><tr><th>Post</th><th>Alcance</th><th>Curtidas</th><th>Comentários</th><th>Salvos</th></tr></thead>
        <tbody>{posts.map((p) => <tr key={p.id}><td className="small"><a href={p.permalink} target="_blank" rel="noreferrer noopener">{p.legenda || when(p.em)}</a></td>
          <td>{p.alcance ?? "—"}</td><td>{p.curtidas ?? "—"}</td><td>{p.comentarios ?? "—"}</td><td>{p.salvos ?? "—"}</td></tr>)}</tbody></table></div>}
      {err && <div className="small" role="alert">Falhou: {err}</div>}
    </div>
  );
}

/** Arte simples com o gancho do post (1080x1350). Quem tem arte própria envia a dela. */
async function arte(texto: string, marca: string): Promise<Blob> {
  const c = document.createElement("canvas"); c.width = 1080; c.height = 1350;
  const g = c.getContext("2d")!;
  const f = g.createLinearGradient(0, 0, 1080, 1350); f.addColorStop(0, "#06231a"); f.addColorStop(1, "#04100c");
  g.fillStyle = f; g.fillRect(0, 0, 1080, 1350);
  g.fillStyle = "#9debca"; g.fillRect(90, 120, 72, 8);
  let corpo = 92, linhas: string[] = [];
  for (; corpo > 40; corpo -= 6) {
    g.font = `600 ${corpo}px "Inter Tight", Inter, sans-serif`; linhas = [""];
    for (const w of texto.split(/\s+/)) { const t = (linhas[linhas.length - 1] + " " + w).trim(); if (g.measureText(t).width > 900 && linhas[linhas.length - 1]) linhas.push(w); else linhas[linhas.length - 1] = t; }
    if (linhas.length * corpo * 1.18 <= 860 && linhas.every((l) => g.measureText(l).width <= 900)) break;
  }
  g.fillStyle = "#f1f7f4"; g.textBaseline = "top";
  linhas.forEach((l, i) => g.fillText(l, 90, 200 + i * corpo * 1.18));
  g.fillStyle = "#9debca"; g.font = '500 34px "JetBrains Mono", monospace'; g.fillText(marca.startsWith("core") ? "CORE" : "BINARY XZ", 90, 1210);
  return new Promise((ok, no) => c.toBlob((b) => (b ? ok(b) : no(new Error("arte"))), "image/jpeg", 0.92));
}

/** Qualquer imagem vira JPEG numa proporção que o Instagram aceita (4:5 a 1.91:1), com fundo quando precisa. */
async function preparar(file: File): Promise<Blob> {
  const b = await createImageBitmap(file);
  const r = Math.min(Math.max(b.width / b.height, 0.8), 1.91), W = 1080, Hh = Math.round(W / r);
  const c = document.createElement("canvas"); c.width = W; c.height = Hh;
  const g = c.getContext("2d")!; g.fillStyle = "#04100c"; g.fillRect(0, 0, W, Hh);
  const k = Math.min(W / b.width, Hh / b.height); g.drawImage(b, (W - b.width * k) / 2, (Hh - b.height * k) / 2, b.width * k, b.height * k);
  return new Promise((ok, no) => c.toBlob((x) => (x ? ok(x) : no(new Error("imagem"))), "image/jpeg", 0.92));
}

function CartaoPost({ p, pode, contas, feito }: { p: PostA; pode: boolean; contas: Conta[]; feito: () => void }) {
  const { slug } = useWs();
  const [leg, setLeg] = useState(p.legenda ?? "");
  const [extra, setExtra] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [copiado, setCopiado] = useState(false);
  const [busy, setBusy] = useState(false);
  const [conta, setConta] = useState("");
  const [v, setV] = useState(0);
  const alvo = conta || contas[0]?.id || "";
  async function imagem(fonte: File | null) {
    setBusy(true); setErr(null);
    try {
      const blob = fonte ? await preparar(fonte) : await arte(p.gancho || p.tema || "", p.marca);
      const fd = new FormData(); fd.append("arquivo", blob, "post.jpg");
      const r = await fetch(`/api/w/${slug}/social/agente/${p.id}/imagem`, { method: "POST", body: fd, credentials: "same-origin", headers: { "X-BX-CSRF": "1" } });
      if (!r.ok) throw new Error((await r.json().catch(() => null))?.detail ?? `erro ${r.status}`);
      setV(v + 1); feito();
    } catch (e) { setErr((e as Error).message || "não consegui ler a imagem"); } finally { setBusy(false); }
  }
  function publicar() {
    const nome = contas.find((c) => c.id === alvo)?.usuario;
    if (window.confirm(`Publicar agora em @${nome}?`)) manda(`/social/agente/${p.id}/instagram`, { conta_id: alvo, confirmo: true });
  }
  async function manda(path: string, body: unknown) {
    setBusy(true); setErr(null);
    try { await api(`/w/${slug}${path}`, { method: "POST", body }); feito(); }
    catch (e) { setErr((e as ApiError).message); if ((e as ApiError).status === 502) feito(); } finally { setBusy(false); }
  }
  const decidir = (aprovar: boolean) => manda(`/executor/outbox/${p.id}/decisao`,
    { aprovar, motivo: aprovar ? null : extra.trim(), texto: aprovar && leg.trim() && leg !== p.legenda ? leg : null });
  async function copiar() {
    try { await navigator.clipboard.writeText([p.legenda, p.cta].filter(Boolean).join("\n\n")); setCopiado(true); setTimeout(() => setCopiado(false), 2000); }
    catch { setErr("O navegador não deixou copiar. Selecione o texto e copie."); }
  }
  const novo = p.status === "aguardando_aprovacao", pronto = p.status === "aprovado" || p.status === "em_envio";
  return (
    <div className="card tight">
      <div className="eyebrow">{p.marca} · {when(p.publicado_em ?? p.criado)}</div>
      <strong>{p.tema ?? "Post"}</strong>
      {p.gancho && <div className="small muted">Gancho: {p.gancho}</div>}
      {novo && pode ? <textarea aria-label="Legenda" rows={5} maxLength={4000} value={leg} onChange={(e) => setLeg(e.target.value)} style={{ width: "100%", marginTop: 8 }} />
        : <div className="small" style={{ whiteSpace: "pre-wrap", marginTop: 8 }}>{p.legenda ?? "Sem legenda."}</div>}
      {p.cta && <div className="small muted" style={{ marginTop: 6 }}>Chamada: {p.cta}</div>}
      {p.tem_imagem && <img src={`/api/w/${slug}/social/agente/${p.id}/imagem?v=${v}`} alt={`Imagem do post: ${p.tema ?? ""}`} style={{ display: "block", width: 180, borderRadius: 10, marginTop: 8 }} />}
      {(novo || pronto) && pode && <div className="row" style={{ marginTop: 8, flexWrap: "wrap" }}>
        <button className="btn sm ghost" disabled={busy} onClick={() => imagem(null)}>{p.tem_imagem ? "Refazer arte" : "Criar arte"}</button>
        <label className="btn sm ghost">Enviar imagem<input type="file" accept="image/*" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) imagem(f); }} /></label></div>}
      {pronto && p.erro && <div className="small" role="alert">Última tentativa: {p.erro}</div>}
      {novo && pode && <div className="row" style={{ marginTop: 10, flexWrap: "wrap" }}>
        <button className="btn sm" disabled={busy} onClick={() => decidir(true)}>Aprovar</button>
        <input aria-label="Motivo da rejeição" placeholder="Motivo (para rejeitar)" value={extra} onChange={(e) => setExtra(e.target.value)} />
        <button className="btn sm ghost" disabled={busy || !extra.trim()} onClick={() => decidir(false)}>Rejeitar</button></div>}
      {pronto && <div className="row" style={{ marginTop: 10, flexWrap: "wrap" }}>
        {pode && contas.length > 0 && <>
          {contas.length > 1 && <select aria-label="Conta" value={alvo} onChange={(e) => setConta(e.target.value)}>{contas.map((c) => <option key={c.id} value={c.id}>@{c.usuario}</option>)}</select>}
          <button className="btn sm" disabled={busy || !p.tem_imagem} title={p.tem_imagem ? "" : "Crie ou envie a imagem antes"} onClick={publicar}>{busy ? "Aguarde..." : p.incerto ? "Conferir e publicar" : "Publicar no Instagram"}</button></>}
        <button className="btn sm ghost" onClick={copiar}>{copiado ? "Copiado" : "Copiar legenda"}</button>
        {pode && <><input aria-label="Link do post" placeholder="Link do post (opcional)" value={extra} onChange={(e) => setExtra(e.target.value)} />
          <button className="btn sm ghost" disabled={busy} onClick={() => manda(`/social/agente/${p.id}/publicado`, { permalink: extra.trim() || null })}>Já postei</button></>}</div>}
      {p.permalink && <a className="small" href={p.permalink} target="_blank" rel="noreferrer noopener">ver publicado</a>}
      {err && <div className="small" role="alert" style={{ marginTop: 6 }}>Falhou: {err}</div>}
    </div>
  );
}
