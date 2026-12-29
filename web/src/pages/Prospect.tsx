import { useEffect, useState } from "react";
import { api, ApiError, upload } from "../api";
import { useWs } from "../App";
import { useI18n } from "../i18n";
import { Async, Badge, ErrorBox, Page, useApi } from "../ui";

type Setor = "fintech" | "agro" | "retail";
type Perfil = { nome: string; icp: Icp; fonte: string; abordagem: string; palavras_chave: string[]; excluir: string[];
  cnaes: { codigo: string; peso: number; descricao: string }[] };
type Icp = { limiar: number; capital_maximo: number | null; capital_minimo?: number | null; max_funcionarios: number | null; ufs: string[]; buscar_decisor: boolean; lote_enriquecimento: number };
type Visao = { modo: string; icp: Icp; busca_configurada: boolean; cnaes: { codigo: string; peso: number; descricao: string }[]; peso_total: number;
  palavras_chave: string[]; resumo: { por_estagio: Record<string, number>; por_uf: { uf: string; n: number }[]; suprimidos: number; pendentes_enriquecimento: number; total: number };
  verticais: Record<Setor, Perfil>; por_vertical: Record<string, Record<string, number>>;
  lotes: { id: number; vertical?: string; fonte: string; referencia: string | null; stats: Record<string, number>; por: string; em: string }[] };
type Lead = { id: string; vertical: string; cnpj: string; razao_social: string; nome_fantasia: string | null; uf: string | null; municipio: string | null; capital_social: number | null;
  match_cnae: number; motivo_match: string; palavra_chave: string | null; score: number; stage: string; decisor: string | null; decisor_qualificacao: string | null;
  telefone: string | null; email: string | null; suprimido: boolean; enriquecido: boolean; site: string | null; confianca: string | null;
  ja_chamado?: boolean | null; ja_chamado_certeza?: string | null; ja_chamado_onde?: string | null; ja_chamado_em?: string | null };
type Historico = { chamado?: boolean; conhecido?: boolean; certeza?: string | null; ultimo?: string | null;
  canais?: { canal: string; onde: string; quando: string | null; certeza: string; chamado: boolean }[];
  apollo?: { nome?: string; cargo?: string; linkedin?: string | null; sequencia?: boolean };
  chatwoot_vivo?: { chamado: boolean; conversas?: number; em?: string } };
type Detalhe = Lead & { historico?: Historico; historico_em?: string | null; score_reasons: string[]; cnaes_alvo: { codigo: string; peso: number; descricao: string }[]; telefones: { bruto: string; status: string; tipo: string | null; e164: string | null; nove_adicionado: boolean }[];
  enrichment: Record<string, any>; discard_reason: string | null; decided_by: string | null; account_id: string | null; inicio_atividade: string | null };

const ESTAGIOS = ["filtrado", "validado", "enriquecido", "aprovado", "descartado"];
const KIND: Record<string, string> = { aprovado: "ok", enriquecido: "tracked", validado: "muted", filtrado: "muted", descartado: "bad" };
const cnpjFmt = (c: string) => c.replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/, "$1.$2.$3/$4-$5");
const brl = (v: number | null) => (v == null ? "—" : v.toLocaleString("pt-BR", { style: "currency", currency: "BRL", maximumFractionDigits: 0 }));

export default function Prospect() {
  const { slug, can } = useWs();
  const { t } = useI18n();
  const q = useApi<Visao>(`/w/${slug}/prospect`);
  const [stage, setStage] = useState("");
  const [busca, setBusca] = useState("");
  const [pagina, setPagina] = useState(1);
  const [aberto, setAberto] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const [icp, setIcp] = useState(false);
  const [setor, setSetor] = useState<Setor>("fintech");
  const [chamado, setChamado] = useState<"" | "true" | "false">("");
  const qs = new URLSearchParams({ limite: "50", pagina: String(pagina), vertical: setor, ...(stage ? { stage } : {}), ...(busca ? { q: busca } : {}), ...(chamado ? { chamado } : {}) });
  const leads = useApi<{ total: number; itens: Lead[] }>(`/w/${slug}/prospect/leads?${qs}`);
  const escreve = can("prospect.write");
  async function importar(f: File | undefined) {
    if (!f) return;
    setBusy(true); setErr(null); setMsg(null);
    try {
      const r = await upload<{ stats: Record<string, number> }>(`/w/${slug}/prospect/importar`, { arquivo: f, referencia: f.name, vertical: setor });
      const s = r.stats;
      setMsg(`${s.linhas_arquivo} linhas · ${s.fora_do_icp} fora do ICP · ${s.novos} novos · ${s.atualizados} atualizados · ${s.tel_validos} telefones válidos (${s.nove_adicionado} com 9º dígito corrigido) · ${s.suprimidos} em supressão.`);
      q.reload(); leads.reload();
    } catch (e) { setErr(e as ApiError); } finally { setBusy(false); }
  }
  async function enriquecer() {
    setBusy(true); setErr(null); setMsg(null);
    try {
      const r = await api<{ modo: string; pendentes: number; enriquecidos: number; nota?: string; descartados_porte?: number }>(`/w/${slug}/prospect/enriquecer`, { method: "POST", body: { vertical: setor } });
      setMsg(r.nota ?? `${r.enriquecidos} leads enriquecidos${r.descartados_porte ? `, ${r.descartados_porte} descartados por porte` : ""}.`);
      q.reload(); leads.reload();
    } catch (e) { setErr(e as ApiError); } finally { setBusy(false); }
  }
  const acoes = escreve && (
    <>
      <label className="btn sm ghost" style={{ cursor: "pointer" }}>Importar CSV de CNPJ<input type="file" accept=".csv,text/csv" hidden disabled={busy} onChange={(e) => importar(e.target.files?.[0])} /></label>
      <button className="btn sm ghost" disabled={busy} onClick={enriquecer}>Enriquecer próximos</button>
      <button className="btn sm ghost" onClick={() => setIcp(true)}>ICP</button>
      <a className="btn sm ghost" href={`/api/w/${slug}/prospect/exportar.csv`}>Exportar aprovados</a>
    </>
  );
  return (
    <Page k="prospect" title={t("prospect")} art={null} actions={acoes}>
      {msg && <div className="notice" role="status">{msg}</div>}
      <BaseReceita onFim={() => { q.reload(); leads.reload(); }} />
      {err && <ErrorBox e={err} />}
      <Async q={q}>
        {(v) => (
          <>
            <div className="row" role="tablist" aria-label="Setor" style={{ gap: 8, marginBottom: 12 }}>
              {(["fintech", "agro", "retail"] as Setor[]).map((x) => (
                <button key={x} role="tab" aria-selected={setor === x} className={`btn sm ${setor === x ? "" : "ghost"}`}
                  onClick={() => { setSetor(x); setPagina(1); setStage(""); setIcp(false); }}>
                  {v.verticais?.[x]?.nome ?? x} · {(v.por_vertical?.[x]?.total ?? 0).toLocaleString()}
                </button>))}
            </div>
            {setor !== "fintech" && v.verticais?.[setor] && (
              <div className="notice" style={{ marginBottom: 12 }}><strong>Regras do {v.verticais[setor].nome}:</strong> {v.verticais[setor].abordagem}</div>)}
            <div className="grid" style={{ marginBottom: 16 }}>
              {ESTAGIOS.map((s) => (
                <button key={s} className="card tight" style={{ textAlign: "left", cursor: "pointer", outline: stage === s ? "2px solid var(--mint)" : undefined }}
                  aria-pressed={stage === s} onClick={() => { setPagina(1); setStage(stage === s ? "" : s); }}>
                  <div className="eyebrow">{s}</div><strong>{((setor === "fintech" && !v.por_vertical ? v.resumo.por_estagio[s] : v.por_vertical?.[setor]?.[s]) ?? 0).toLocaleString()}</strong>
                </button>
              ))}
              <div className="card tight"><div className="eyebrow">Enriquecimento</div><strong><Badge v={v.modo} kind={v.modo === "on" ? "ok" : v.modo === "off" ? "muted" : "warn"} /></strong>
                <div className="small muted">{v.resumo.pendentes_enriquecimento} na fila · busca {v.busca_configurada ? "configurada" : "sem chave (BX_BRAVE_KEY)"} · {v.resumo.suprimidos} suprimidos</div></div>
            </div>
            {(() => { const p = v.verticais?.[setor]; const i = p?.icp ?? v.icp; const peso = p ? p.cnaes.reduce((a, c) => a + c.peso, 0) : v.peso_total;
              return <div className="small muted" style={{ marginBottom: 8 }}>ICP {p?.nome ?? ""}: {p?.cnaes.length ?? v.cnaes.length} CNAEs alvo ≥ {Math.round(i.limiar * 100)}% do peso ({peso} pontos) ou palavra-chave do setor{i.capital_minimo ? ` · capital a partir de ${brl(i.capital_minimo)}` : ""}{i.capital_maximo != null ? ` · capital até ${brl(i.capital_maximo)}` : ""} · até {i.max_funcionarios ?? "∞"} funcionários{i.ufs.length ? ` · UFs ${i.ufs.join(", ")}` : ""}. Sem CPF, sem data broker e sem checagem não oficial de WhatsApp.</div>; })()}
            {icp && <IcpForm v={v} setor={setor} fechar={() => { setIcp(false); q.reload(); }} />}
          </>
        )}
      </Async>
      <div className="row" style={{ gap: 8, margin: "8px 0" }}>
        <input placeholder="Razão social, fantasia ou CNPJ" value={busca} onChange={(e) => { setPagina(1); setBusca(e.target.value); }} />
        <select value={chamado} onChange={(e) => { setPagina(1); setChamado(e.target.value as "" | "true" | "false"); }} aria-label="Já chamados">
          <option value="">Todos</option><option value="false">Nunca chamados</option><option value="true">Já chamados</option>
        </select>
      </div>
      <Async q={leads} isEmpty={(d) => !d.itens.length}>
        {(d) => (
          <>
            <div className="small muted">{d.total.toLocaleString()} leads</div>
            <div className="tablewrap"><table>
              <thead><tr><th>Empresa</th><th>UF</th><th>Score</th><th>CNAE</th><th>Decisor</th><th>Contato</th><th>Estágio</th></tr></thead>
              <tbody>{d.itens.map((l) => (
                <tr key={l.id}>
                  <td><button className="link" onClick={() => setAberto(l.id)}>{l.nome_fantasia || l.razao_social}</button><div className="small muted">{cnpjFmt(l.cnpj)}</div></td>
                  <td>{l.uf ?? "—"}</td><td><strong>{l.score}</strong></td>
                  <td className="small">{Math.round(l.match_cnae * 100)}%{l.palavra_chave ? ` · "${l.palavra_chave}"` : ""}</td>
                  <td className="small">{l.decisor ?? "—"}<div className="muted">{l.decisor_qualificacao ?? ""}</div></td>
                  <td className="small">{l.telefone ?? "—"}<div className="muted">{l.email ?? ""}{l.site ? ` · ${l.site}` : ""}</div></td>
                  <td><Badge v={l.stage} kind={KIND[l.stage]} />{l.suprimido && <Badge v="supressão" kind="bad" />}
                    {l.ja_chamado && <div className="small" title={l.ja_chamado_onde ?? ""}><Badge v={`já chamado${l.ja_chamado_certeza === "provavel" ? "?" : ""}`} kind="warn" /> <span className="muted">{l.ja_chamado_onde}{l.ja_chamado_em ? ` · ${l.ja_chamado_em}` : ""}</span></div>}</td>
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
      {aberto && <Gaveta id={aberto} escreve={escreve} fechar={() => setAberto(null)} mudou={() => { q.reload(); leads.reload(); }} />}
    </Page>
  );
}

function IcpForm({ v, setor, fechar }: { v: Visao; setor: Setor; fechar: () => void }) {
  const { slug, can } = useWs();
  const perfil = v.verticais?.[setor];
  const base = perfil?.icp ?? v.icp;
  const [f, setF] = useState({ ...base, capital_minimo: base.capital_minimo ?? null, ufs: base.ufs.join(",") });
  const [err, setErr] = useState<ApiError | null>(null);
  async function salvar() {
    setErr(null);
    try {
      await api(`/w/${slug}/prospect/icp`, { method: "PUT", body: { ...f, vertical: setor, capital_minimo: f.capital_minimo === null || String(f.capital_minimo) === "" ? null : Number(f.capital_minimo), limiar: Number(f.limiar), capital_maximo: f.capital_maximo === null || String(f.capital_maximo) === "" ? null : Number(f.capital_maximo),
        max_funcionarios: f.max_funcionarios === null || String(f.max_funcionarios) === "" ? null : Number(f.max_funcionarios), lote_enriquecimento: Number(f.lote_enriquecimento),
        ufs: f.ufs.split(",").map((s) => s.trim()).filter(Boolean) } });
      fechar();
    } catch (e) { setErr(e as ApiError); }
  }
  return (
    <div className="card" style={{ marginBottom: 12 }}>
      <h3>ICP da prospecção · {perfil?.nome ?? "Fintech OS"}</h3>
      <div className="grid">
        <label className="small">Limiar de aderência CNAE (0,35 = 35%)<input type="number" step="0.05" min="0.05" max="1" value={f.limiar} onChange={(e) => setF({ ...f, limiar: Number(e.target.value) })} /></label>
        {setor !== "fintech" && <label className="small">Capital social mínimo (R$)<input type="number" value={f.capital_minimo ?? ""} onChange={(e) => setF({ ...f, capital_minimo: e.target.value === "" ? null : Number(e.target.value) })} /></label>}
        <label className="small">Capital social máximo (R$)<input type="number" value={f.capital_maximo ?? ""} onChange={(e) => setF({ ...f, capital_maximo: e.target.value === "" ? null : Number(e.target.value) })} /></label>
        <label className="small">Máx. funcionários (LinkedIn)<input type="number" value={f.max_funcionarios ?? ""} onChange={(e) => setF({ ...f, max_funcionarios: e.target.value === "" ? null : Number(e.target.value) })} /></label>
        <label className="small">UFs (vazio = Brasil todo)<input value={f.ufs} onChange={(e) => setF({ ...f, ufs: e.target.value })} placeholder="SP,RJ,MG" /></label>
        <label className="small">Lote de enriquecimento<input type="number" min="1" max="200" value={f.lote_enriquecimento} onChange={(e) => setF({ ...f, lote_enriquecimento: Number(e.target.value) })} /></label>
        <label className="small"><input type="checkbox" checked={f.buscar_decisor} onChange={(e) => setF({ ...f, buscar_decisor: e.target.checked })} /> buscar LinkedIn do decisor</label>
      </div>
      <details className="small"><summary>CNAEs alvo e pesos ({(perfil?.cnaes ?? v.cnaes).reduce((a, c) => a + c.peso, 0)} pontos)</summary>
        <ul>{(perfil?.cnaes ?? v.cnaes).map((c) => <li key={c.codigo}>{c.codigo} · peso {c.peso} · {c.descricao}</li>)}</ul>
        <div className="muted">Palavras-chave: {(perfil?.palavras_chave ?? v.palavras_chave).join(", ")}</div>
        {perfil?.excluir?.length ? <div className="muted">Fora do ICP: {perfil.excluir.join(", ")}</div> : null}
      </details>
      {err && <ErrorBox e={err} />}
      <div className="row" style={{ gap: 8 }}>
        {can("prospect.write") && <button className="btn sm" onClick={salvar}>Salvar ICP</button>}
        <button className="btn sm ghost" onClick={fechar}>Fechar</button>
      </div>
    </div>
  );
}

function Gaveta({ id, escreve, fechar, mudou }: { id: string; escreve: boolean; fechar: () => void; mudou: () => void }) {
  const { slug } = useWs();
  const q = useApi<Detalhe>(`/w/${slug}/prospect/leads/${id}`);
  const [motivo, setMotivo] = useState("");
  const [err, setErr] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const [mail, setMail] = useState<{ assunto: string; texto: string } | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  async function rascunhar() {
    if (!mail) return;
    setBusy(true); setErr(null);
    try { await api(`/w/${slug}/prospect/leads/${id}/email`, { method: "POST", body: mail }); setMail(null); setAviso("E-mail na fila de aprovação (Executor → Saídas). Só sai depois que você aprovar e com a integração email em on."); }
    catch (e) { setErr(e as ApiError); } finally { setBusy(false); }
  }
  async function decidir(acao: "aprovar" | "descartar" | "reabrir") {
    setBusy(true); setErr(null);
    try { await api(`/w/${slug}/prospect/leads/${id}/decisao`, { method: "POST", body: { acao, motivo: motivo || null } }); q.reload(); mudou(); }
    catch (e) { setErr(e as ApiError); } finally { setBusy(false); }
  }
  async function enriquecer() {
    setBusy(true); setErr(null);
    try { await api(`/w/${slug}/prospect/enriquecer`, { method: "POST", body: { ids: [id] } }); q.reload(); mudou(); }
    catch (e) { setErr(e as ApiError); } finally { setBusy(false); }
  }
  async function esquecer() {
    if (!window.confirm("Apagar este lead (eliminação LGPD)?")) return;
    try { await api(`/w/${slug}/prospect/leads/${id}`, { method: "DELETE" }); mudou(); fechar(); } catch (e) { setErr(e as ApiError); }
  }
  return (
    <>
      <div className="scrim" onClick={fechar} />
      <aside className="drawer" role="dialog" aria-label="Lead" style={{ width: "min(640px, 100%)" }}>
        <Async q={q}>
          {(l) => (
            <>
              <div className="eyebrow">{cnpjFmt(l.cnpj)} · {l.uf ?? ""} {l.municipio ?? ""}</div>
              <h1>{l.nome_fantasia || l.razao_social} <Badge v={l.stage} kind={KIND[l.stage]} /></h1>
              <div className="small muted">{l.razao_social} · capital {brl(l.capital_social)} · início {l.inicio_atividade ?? "—"}</div>
              {l.suprimido && <div className="notice">Contato em lista de supressão (opt-out): não vira conta nem é contatado.</div>}
              <HistoricoBox h={l.historico} em={l.historico_em} />
              <div><strong>Score {l.score}</strong><ul className="small">{l.score_reasons.map((r, i) => <li key={i}>{r}</li>)}</ul></div>
              <div className="small"><strong>CNAEs alvo</strong>: {l.cnaes_alvo.map((c) => `${c.codigo} (peso ${c.peso}) ${c.descricao}`).join(" · ") || "nenhum (entrou por palavra-chave)"}</div>
              <div className="small"><strong>Decisor</strong>: {l.decisor ?? "não identificado"} {l.decisor_qualificacao ? `· ${l.decisor_qualificacao}` : ""}</div>
              <div className="small"><strong>Telefones da Receita</strong>: {l.telefones.map((p, i) => <span key={i}>{p.e164 ?? p.bruto} <Badge v={p.status + (p.tipo ? ` · ${p.tipo}` : "") + (p.nove_adicionado ? " · 9º dígito" : "")} kind={p.status === "valido" ? "ok" : "warn"} /> </span>)}{!l.telefones.length && "—"} · e-mail {l.email ?? "—"}</div>
              {l.enrichment && Object.keys(l.enrichment).length > 0 && (
                <div className="card tight small">
                  <strong>Enriquecimento</strong> (confiança {l.enrichment.confianca ?? "—"})
                  <ul>{["site_oficial", "telefone_comercial", "whatsapp_publico", "linkedin_empresa", "linkedin_decisor", "porte_linkedin"].filter((k) => l.enrichment[k]).map((k) => (
                    <li key={k}>{k.replace(/_/g, " ")}: {String(l.enrichment[k])}{l.enrichment.fontes?.[k] && <> · <a className="link" href={l.enrichment.fontes[k]} target="_blank" rel="noopener noreferrer">fonte</a></>}</li>))}</ul>
                  {l.enrichment.motivo && <div>{l.enrichment.motivo}</div>}
                  <div className="muted">{(l.enrichment.buscas ?? []).length} buscas</div>
                </div>
              )}
              {l.discard_reason && <div className="small">Descartado: {l.discard_reason}</div>}
              {l.decided_by && <div className="small muted">Decisão: {l.decided_by}</div>}
              {err && <ErrorBox e={err} />}
              {aviso && <div className="notice ok" role="status">{aviso}</div>}
              {escreve && mail && (
                <div className="card tight" style={{ display: "grid", gap: 6 }}>
                  <input aria-label="Assunto" placeholder="Assunto" value={mail.assunto} onChange={(e) => setMail({ ...mail, assunto: e.target.value })} />
                  <textarea aria-label="Texto do e-mail" rows={6} placeholder="Texto do e-mail" value={mail.texto} onChange={(e) => setMail({ ...mail, texto: e.target.value })} />
                  <div className="row" style={{ gap: 8 }}>
                    <button className="btn sm" disabled={busy || mail.assunto.length < 3 || mail.texto.length < 10} onClick={rascunhar}>Mandar para aprovação</button>
                    <button className="btn sm ghost" onClick={() => setMail(null)}>Cancelar</button>
                  </div>
                </div>
              )}
              {escreve && (
                <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                  {l.stage !== "aprovado" && l.stage !== "descartado" && <>
                    {!l.enriquecido && <button className="btn sm ghost" disabled={busy} onClick={enriquecer}>Enriquecer</button>}
                    <button className="btn sm" disabled={busy || l.suprimido} onClick={() => decidir("aprovar")}>Aprovar → CRM</button>
                    <input placeholder="Motivo do descarte" value={motivo} onChange={(e) => setMotivo(e.target.value)} />
                    <button className="btn sm ghost" disabled={busy || !motivo} onClick={() => decidir("descartar")}>Descartar</button>
                  </>}
                  {l.stage === "descartado" && <button className="btn sm ghost" disabled={busy} onClick={() => decidir("reabrir")}>Reabrir</button>}
                  {l.account_id && <a className="btn sm ghost" href={`/w/${slug}/accounts/${l.account_id}`}>Abrir conta</a>}
                  {l.email && !l.suprimido && !mail && <button className="btn sm ghost" onClick={() => setMail({ assunto: "", texto: "" })}>Escrever e-mail</button>}
                  <button className="btn sm ghost" onClick={esquecer}>Apagar (LGPD)</button>
                </div>
              )}
              <button className="btn ghost" onClick={fechar}>Fechar</button>
            </>
          )}
        </Async>
      </aside>
    </>
  );
}


type EstadoReceita = { rodando?: boolean; interrompido?: boolean; fase?: string; arquivo?: string | null; mes?: string; erro?: string;
  inicio?: string; fim?: string; feitos?: string[]; verticais?: string[]; outro_workspace?: boolean; automatico?: boolean;
  pipeline?: { enriquecendo?: boolean; vertical?: string; ultima?: string;
    por_setor?: Record<string, { enriquecidos?: number; pendentes?: number; nota?: string; erro?: string; modo?: string; via?: string; em?: string }> };
  resultado?: Record<string, { candidatos: number; importados: number; novos?: number; atualizados?: number }> };

const NOMES: Record<string, string> = { fintech: "Fintech", agro: "Agro", retail: "Retail" };

function BaseReceita({ onFim }: { onFim: () => void }) {
  const { slug, can } = useWs();
  const q = useApi<EstadoReceita>(`/w/${slug}/receita/estado`);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const e = q.data;
  const rodando = !!e?.rodando;
  useEffect(() => {
    if (!rodando) return;
    const t = setInterval(() => q.reload(), 15000);
    return () => clearInterval(t);
  }, [rodando]); // eslint-disable-line react-hooks/exhaustive-deps
  const [antes, setAntes] = useState<string | undefined>();
  useEffect(() => { if (antes && antes !== "concluido" && e?.fase === "concluido") onFim(); setAntes(e?.fase); }, [e?.fase]); // eslint-disable-line react-hooks/exhaustive-deps
  async function baixar() {
    if (!window.confirm("Baixar agora a base de CNPJ da Receita Federal?\n\n• São ~5 GB: leva algumas horas e roda no servidor (pode fechar a tela).\n• Filtra Fintech, Agro e Retail de uma vez e importa os melhores de cada setor.\n• Se o servidor reiniciar, continua de onde parou.\n• Nada é enviado a ninguém.")) return;
    setBusy(true); setErr(null);
    try { await api(`/w/${slug}/receita/baixar`, { method: "POST", body: {} }); q.reload(); }
    catch (x) { setErr((x as ApiError).message); } finally { setBusy(false); }
  }
  const partes = (e?.feitos ?? []).length;
  async function apolloSync() {
    setBusy(true); setErr(null);
    try {
      const r = await api<{ contatos: number; contas: number; em_sequencia: number; ja_chamados: number }>(`/w/${slug}/apollo/sincronizar`, { method: "POST", body: {} });
      setErr(`Apollo: ${r.contatos} contatos, ${r.contas} contas, ${r.em_sequencia} em sequência. ${r.ja_chamados} leads já chamados em algum canal.`);
      onFim();
    } catch (x) { setErr((x as ApiError).message); } finally { setBusy(false); }
  }
  return (
    <section className="card" style={{ marginBottom: 16 }}>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        <div>
          <strong>Pipeline do agente · Receita Federal → filtro do setor → decisor e telefone → enriquecimento → sua aprovação</strong>
          <div className="small muted" role="status">
            {!e ? "…" : e.outro_workspace ? "Rodando para outro workspace." :
              rodando ? `Agente baixando a base ${e.mes ?? "do último mês"}: ${e.fase}${e.arquivo ? ` · ${e.arquivo}` : ""} · ${partes} de 30 partes.` :
              e.fase === "erro" ? `A última tentativa parou com erro (${e.erro}). O agente tenta de novo sozinho.` :
              e.interrompido ? "O download parou no meio; o agente retoma sozinho de onde parou." :
              e.fase === "concluido" ? `Base ${e.mes} importada: ${Object.entries(e.resultado ?? {}).map(([v, r]) => `${NOMES[v] ?? v} ${r.importados} (de ${r.candidatos})`).join(", ")}. Base nova: o agente baixa sozinho todo mês.` :
              e.automatico ? "O agente baixa a base da Receita sozinho (verifica a cada 12 h) e segue o pipeline em cada setor." :
              "Rotina automática desligada para este workspace."}
          </div>
          {e?.pipeline?.por_setor && <div className="small muted">
            {e.pipeline.enriquecendo ? `Enriquecendo agora: ${NOMES[e.pipeline.vertical ?? ""] ?? e.pipeline.vertical}. ` : ""}
            {Object.entries(e.pipeline.por_setor).map(([v, r]) => `${NOMES[v] ?? v}: ${r.erro ? `erro (${r.erro})` : r.nota ?? `${r.enriquecidos ?? 0} enriquecidos`}`).join(" · ")}
          </div>}
        </div>
        <div className="row" style={{ gap: 8 }}>
          {can("fronts.write") && <button className="btn sm ghost" disabled={busy} onClick={apolloSync}>Sincronizar Apollo</button>}
          {can("fronts.write") && !rodando && !e?.outro_workspace &&
            <button className="btn sm ghost" disabled={busy} onClick={baixar}>{busy ? "Iniciando…" : "Rodar agora"}</button>}
        </div>
      </div>
      {err && <div className="small" role="alert" style={{ color: "var(--danger, #c33)", marginTop: 8 }}>{err}</div>}
    </section>
  );
}


function HistoricoBox({ h, em }: { h?: Historico; em?: string | null }) {
  if (!h || !em) return <div className="small muted">Já chamamos? O agente ainda vai checar em todos os canais.</div>;
  return (
    <div className={h.chamado ? "notice" : "small"} style={{ marginBottom: 8 }}>
      <strong>{h.chamado ? `Já chamado${h.certeza === "provavel" ? " (provável)" : ""}${h.ultimo ? ` · último contato ${h.ultimo}` : ""}` :
        h.conhecido ? "Conhecido, mas nunca chamado" : "Nunca chamado em nenhum canal"}</strong>
      {!!h.canais?.length && <ul className="small">{h.canais.map((c, i) => <li key={i}>{c.onde}{c.quando ? ` · ${c.quando}` : ""}{c.chamado ? " · chamamos" : " · sem mensagem nossa"}{c.certeza === "provavel" ? " (provável)" : ""}</li>)}</ul>}
      {h.apollo && <div className="small">Apollo: {h.apollo.nome}{h.apollo.cargo ? ` · ${h.apollo.cargo}` : ""}{h.apollo.linkedin ? <> · <a href={h.apollo.linkedin} target="_blank" rel="noreferrer">LinkedIn</a></> : null}{h.apollo.sequencia ? " · já em sequência no Apollo" : ""}</div>}
      <div className="small muted">Checado em {em.slice(0, 10)}: Chatwoot (WhatsApp, e-mail, Instagram), executor, CRM e Apollo{h.chatwoot_vivo ? ` · conferido ao vivo no Chatwoot em ${h.chatwoot_vivo.em}` : ""}.</div>
    </div>
  );
}
