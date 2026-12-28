import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ApiError, upload } from "../api";
import { useWs } from "../App";
import { Async, Badge, ErrorBox, Page, Spark, useApi } from "../ui";

type Totais = Record<string, number | null>;
type Resumo = { code: string; nome: string; cor: string; ativo: boolean; atuacoes: string[]; proposta?: string; totais_30d: Totais; totais_90d: Totais;
  historico: { conversas: number; de: string | null; ate: string | null }; metas_ok: number; metas_fora: number; metas_sem_dado: number;
  serie: { dia: string; conversas: number; conversoes: number }[] };
type Lista = { verticais: Resumo[]; atuacoes_disponiveis: { id: string; nome: string }[]; binary_plat: boolean; polimata: boolean };
type Meta = { id: string; metrica: string; periodo: string; alvo: number; direcao: string; unidade: string; ativo: boolean; origem: string;
  valor: number | null; dia: string | null; fonte: string | null; status: string };
type Tarefa = { id: string; tipo: string; executor?: string; quantidade: number | null; agenda: { dias: string; horarios?: string[]; intervalo_min?: number; janela?: string }; params?: Record<string, any>; ativa?: boolean };
type IA = { id: string; versao: number; nome: string; motor: string; modelo: string; prompt: string; status: string; autor: string; motivo: string | null; remoto: Record<string, any>; criado_em: string };
type Acao = Record<string, any> & { tipo: string; valido?: boolean; erro?: string | null; aplicada?: boolean };
type Orq = { id: string; alvo: string; prompt: string; resposta: string | null; acoes: Acao[]; status: string; origem: string; por: string; criado_em: string };
type Instr = { id: string; vertical: string | null; origem: string; texto: string; status: string; por: string; orquestracao_id: string | null; criado_em: string };
type Pais = { codigo: string; nome: string; idioma: string; fuso: string; moeda: string; atuacoes: string[]; caixas: { conta: number; caixa: number }[];
  sufixo: string; status: string; frentes?: { id: string; nome: string; modo: string; metas_ok: number; metas_fora: number }[];
  metricas?: Record<string, number>; dias?: number; taxa_resposta?: number | null; taxa_reuniao?: number | null; compartilha_leituras_com?: string[] };
const BANDEIRA = (c: string) => c.length === 2 ? String.fromCodePoint(...[...c.toUpperCase()].map((x) => 0x1f1a5 + x.charCodeAt(0))) : "🌐";

function Paises({ d, mudou }: { d: Detalhe; mudou: () => void }) {
  const { slug, can } = useWs();
  const [edit, setEdit] = useState(false);
  const [novo, setNovo] = useState({ codigo: "", nome: "" });
  const [err, setErr] = useState<ApiError | null>(null);
  const salvar = async (lista: Pais[]) => {
    setErr(null);
    try {
      await api(`/w/${slug}/verticais/${d.vertical.code}`, { method: "PATCH", body: { paises: lista.map(({ frentes, metricas, dias, taxa_resposta, taxa_reuniao, compartilha_leituras_com, ...p }) => p) } });
      setNovo({ codigo: "", nome: "" }); mudou();
    } catch (e) { setErr(e as ApiError); }
  };
  const lista = d.paises || [];
  const nomeAt = Object.fromEntries(d.atuacoes_disponiveis.map((a) => [a.id, a.nome]));
  return (
    <section style={{ marginBottom: 20 }}>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "baseline" }}>
        <h3 style={{ margin: 0 }}>Países ({lista.length})</h3>
        {can("executor.write") && <button className="btn ghost sm" onClick={() => setEdit(!edit)}>{edit ? "Fechar edição" : "Editar países"}</button>}
      </div>
      {err && <ErrorBox e={err} />}
      <div className="grid" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))", gap: 12, marginTop: 10 }}>
        {lista.map((p) => (
          <div key={p.codigo} className="card tight">
            <div className="row" style={{ justifyContent: "space-between" }}>
              <strong style={{ fontSize: 18 }}>{BANDEIRA(p.codigo)} {p.nome}</strong>
              <Badge v={p.status} kind={p.status === "ativo" ? "ok" : "muted"} />
            </div>
            <div className="small muted">{[p.idioma, p.moeda, p.fuso].filter(Boolean).join(" · ")}</div>
            <div className="row" style={{ gap: 16, margin: "8px 0" }}>
              <div><div className="eyebrow">Resposta</div><strong>{pct(p.taxa_resposta)}</strong></div>
              <div><div className="eyebrow">Reunião</div><strong>{pct(p.taxa_reuniao)}</strong></div>
              <div><div className="eyebrow">Disparos {p.dias}d</div><strong>{(p.metricas?.disparos ?? p.metricas?.conversas_iniciadas ?? 0).toLocaleString("pt-BR")}</strong></div>
            </div>
            {!!p.compartilha_leituras_com?.length && <div className="small muted">números somados com {p.compartilha_leituras_com.join(", ")} (mesma planilha)</div>}
            <ul className="small" style={{ margin: "6px 0 0", paddingLeft: 16 }}>
              {(p.frentes || []).map((f) => <li key={f.id}>{f.nome} · <span className="mono">{f.modo}</span>{f.metas_fora ? ` · ${f.metas_fora} meta(s) fora` : ""}</li>)}
            </ul>
            {!!p.caixas.length && <div className="small muted" style={{ marginTop: 4 }}>Caixas: {p.caixas.map((c) => `${c.conta}/${c.caixa}`).join(", ")}</div>}
            {edit && (
              <div style={{ marginTop: 8 }}>
                <div className="small">Frentes:</div>
                {d.atuacoes_disponiveis.map((a) => (
                  <label key={a.id} className="small" style={{ display: "block" }}>
                    <input type="checkbox" checked={p.atuacoes.includes(a.id)} onChange={(e) => salvar(lista.map((x) => x.codigo !== p.codigo ? x
                      : { ...x, atuacoes: e.target.checked ? [...x.atuacoes, a.id] : x.atuacoes.filter((y) => y !== a.id) }))} /> {nomeAt[a.id]}
                  </label>))}
                <div className="row" style={{ gap: 6, marginTop: 6 }}>
                  <select value={p.status} onChange={(e) => salvar(lista.map((x) => x.codigo === p.codigo ? { ...x, status: e.target.value } : x))}>
                    {["ativo", "planejado", "pausado"].map((s) => <option key={s}>{s}</option>)}</select>
                  <button className="btn ghost sm" onClick={() => window.confirm(`Tirar ${p.nome} da vertical?`) && salvar(lista.filter((x) => x.codigo !== p.codigo))}>Remover</button>
                </div>
              </div>
            )}
          </div>
        ))}
        {edit && (
          <div className="card tight">
            <strong>Adicionar país</strong>
            <input placeholder="Código (ex.: PT)" maxLength={2} value={novo.codigo} onChange={(e) => setNovo({ ...novo, codigo: e.target.value.toUpperCase() })} />
            <input placeholder="Nome (ex.: Portugal)" value={novo.nome} onChange={(e) => setNovo({ ...novo, nome: e.target.value })} />
            <button className="btn sm" disabled={novo.codigo.length !== 2 || !novo.nome}
              onClick={() => salvar([...lista, { codigo: novo.codigo, nome: novo.nome, idioma: "", fuso: "", moeda: "", atuacoes: [], caixas: [], sufixo: "", status: "planejado" }])}>Adicionar</button>
          </div>
        )}
      </div>
    </section>
  );
}

type Detalhe = {
  paises: Pais[];
  vertical: { code: string; nome: string; cor: string; ativo: boolean; produto: Record<string, any>; icp: Record<string, any>; atuacoes: string[];
    chatwoot: { caixas?: { conta: number; caixa: number }[]; etiquetas?: string[] }; radar_produto: string | null; marcas: string[]; atualizado_por: string };
  metricas: { serie: ({ dia: string } & Record<string, number>)[]; totais: Record<string, Totais>; historico: Resumo["historico"];
    atuacoes: { id: string; nome: string; modo: string; metas_ok: number; metas_fora: number; leituras: Record<string, number> }[] };
  metas: Meta[]; rotina: { versao: number; texto: string; autor: string; motivo: string | null; criado_em: string } | null;
  rotina_historico: { versao: number; autor: string; motivo: string | null; em: string }[];
  planos: Record<string, { id: string; nome: string; versao: number; tarefas: Tarefa[]; tetos: Record<string, number>; fuso: string; modo: string; propostas: number }>;
  ias: Record<string, IA[]>; importacoes: { id: string; arquivo: string; tipo: string; resumo: Record<string, any>; por: string; em: string }[];
  orquestracoes: Orq[]; instrucoes: Instr[]; autonomia_claude: string; tipos_tarefa: Record<string, { executor: string; risco: string; descricao: string }>;
  atuacoes_disponiveis: { id: string; nome: string }[];
};

const pct = (x: number | null | undefined, d = 1) => (x == null ? "—" : `${(x * 100).toFixed(d).replace(".", ",")}%`);
const n0 = (x: number | null | undefined) => (x == null ? "—" : Math.round(x).toLocaleString("pt-BR"));
const quando = (s?: string | number | null) => (s == null ? "—" : new Date(typeof s === "number" ? s * 1000 : s).toLocaleString("pt-BR"));
const KIND: Record<string, string> = { ok: "ok", fora: "bad", sem_dado: "muted", inativa: "muted", on: "ok", dry_run: "warn", off: "muted",
  ativa: "ok", teste: "warn", arquivada: "muted", substituida: "muted", proposta: "warn", aplicada: "ok", parcial: "warn", pendente: "warn",
  processada: "ok", registrada: "tracked", descartada: "muted", falhou: "bad" };

export default function Verticais() {
  const { code } = useParams();
  return code ? <Detalhe code={code} /> : <ListaVerticais />;
}

// ------------------------------------------------------------------ lista
function ListaVerticais() {
  const { slug, can } = useWs();
  const nav = useNavigate();
  const q = useApi<Lista>(`/w/${slug}/verticais`);
  const [nova, setNova] = useState<{ code: string; nome: string } | null>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  const [pac, setPac] = useState<string | null>(null);
  async function aplicarPacote(f: File) {
    setErr(null); setPac(null);
    try {
      const r = await api<Record<string, any>>(`/w/${slug}/verticais/pacote`, { method: "POST", body: JSON.parse(await f.text()) });
      setPac(`Pacote aplicado: ${r.produto} ajustes de produto/caixas, ${r.metas} metas, ${r.aprendizados} aprendizados, ${r.variantes} variantes do placar, ` +
        `${r.leituras} leituras e ${r.instrucoes} regras.${r.ignoradas?.length ? ` Ignoradas (outro workspace): ${r.ignoradas.join(", ")}.` : ""}`);
      q.reload();
    } catch (e) { setErr(e instanceof ApiError ? e : new ApiError(422, "arquivo não é um JSON válido")); }
  }
  async function criar() {
    if (!nova) return;
    setErr(null);
    try { await api(`/w/${slug}/verticais`, { method: "POST", body: nova }); nav(`/w/${slug}/verticais/${nova.code}`); }
    catch (e) { setErr(e as ApiError); }
  }
  return (
    <Page k="verticais" title="Verticais" art={null}
      actions={can("executor.write") && <>
        <button className="btn ghost" onClick={() => setNova({ code: "", nome: "" })}>Nova vertical</button>
        <label className="btn ghost" style={{ cursor: "pointer" }}>Aplicar pacote de conhecimento
          <input type="file" accept=".json" style={{ display: "none" }} onChange={(e) => { const f = e.target.files?.[0]; if (f) aplicarPacote(f); e.target.value = ""; }} /></label>
      </>}>
      {pac && <div className="notice ok" role="status">{pac}</div>}
      {err && !nova && <ErrorBox e={err} />}
      {nova && (
        <div className="card row">
          <input aria-label="Código" placeholder="código (ex.: saude)" value={nova.code} style={{ maxWidth: 220 }}
            onChange={(e) => setNova({ ...nova, code: e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "") })} />
          <input aria-label="Nome" placeholder="nome (ex.: Health OS)" value={nova.nome} onChange={(e) => setNova({ ...nova, nome: e.target.value })} />
          <button className="btn sm" disabled={nova.code.length < 2 || nova.nome.length < 2} onClick={criar}>Criar</button>
          <button className="btn sm ghost" onClick={() => setNova(null)}>Cancelar</button>
          {err && <ErrorBox e={err} />}
        </div>
      )}
      <Async q={q}>
        {(d) => (
          <>
            <div className="vgrid">
              {d.verticais.map((v) => (
                <Link key={v.code} to={`/w/${slug}/verticais/${v.code}`} className="card vcard" data-vertical={v.cor} style={{ textDecoration: "none" }}>
                  <div className="eyebrow" style={{ marginBottom: 0 }}>{v.atuacoes.length} atuações · {n0(v.historico.conversas)} conversas no histórico</div>
                  <h3>{v.nome}</h3>
                  <p className="muted small" style={{ margin: 0, minHeight: 40 }}>{v.proposta ?? "Produto ainda não descrito."}</p>
                  {(() => {
                    const c30 = (v.totais_30d.conversas_iniciadas ?? 0) + (v.totais_30d.conversas_recebidas ?? 0);
                    const [t, j] = c30 > 0 ? [v.totais_30d, "30d"] : [v.totais_90d, "90d"];
                    return (
                      <div className="row" style={{ gap: 22, alignItems: "flex-end" }}>
                        <div><div className="num">{n0((t.conversas_iniciadas ?? 0) + (t.conversas_recebidas ?? 0))}</div><div className="small muted">conversas {j}</div></div>
                        <div><div className="num">{pct(t.taxa_resposta)}</div><div className="small muted">resposta</div></div>
                        <div><div className="num">{n0(t.conversoes)}</div><div className="small muted">conversões</div></div>
                      </div>
                    );
                  })()}
                  <Spark values={v.serie.slice(-90).map((x) => x.conversas)} label={`conversas por dia em ${v.nome}`} />
                  <div className="row small">
                    <Badge v={`${v.metas_ok} metas ok`} kind="ok" /> <Badge v={`${v.metas_fora} fora`} kind={v.metas_fora ? "bad" : "muted"} />
                    <Badge v={`${v.metas_sem_dado} sem dado`} kind="muted" />
                  </div>
                </Link>
              ))}
            </div>
            <div className="row small muted">
              Binary plat (abliterated): {d.binary_plat ? <Badge v="conectada" kind="ok" /> : <Badge v="sem chave" kind="warn" />}
              · Polímata: {d.polimata ? <Badge v="conectado" kind="ok" /> : <Badge v="não configurado" kind="warn" />}
            </div>
          </>
        )}
      </Async>
    </Page>
  );
}

// ------------------------------------------------------------------ detalhe
const ABAS = [["visao", "Produto e ICP"], ["metricas", "Métricas"], ["metas", "Metas"], ["campanhas", "Campanhas anteriores"], ["aprendizados", "Aprendizados"], ["mensagens", "Mensagens e logs"],
  ["chats", "Chats"], ["radar", "Radar"], ["conteudo", "Conteúdo"], ["rotina", "Rotina"], ["ia", "IA"], ["importar", "Importar histórico"]] as const;
type Aba = (typeof ABAS)[number][0];

function Detalhe({ code }: { code: string }) {
  const { slug } = useWs();
  const q = useApi<Detalhe>(`/w/${slug}/verticais/${code}`);
  const [aba, setAba] = useState<Aba>(() => (new URLSearchParams(location.search).get("aba") as Aba) || "visao");
  useEffect(() => { const u = new URL(location.href); u.searchParams.set("aba", aba); history.replaceState(null, "", u); }, [aba]);
  const v = q.data?.vertical;
  return (
    <div data-vertical={v?.cor ?? "mint"}>
      <Page title={v?.nome ?? "Vertical"} art={null} eyebrow={`Vertical · ${code}`}
        lead={v?.produto?.proposta ?? "Carregando…"}
        actions={<Link className="btn ghost sm" to={`/w/${slug}/verticais`}>Todas as verticais</Link>}>
        {q.data && <Paises d={q.data} mudou={q.reload} />}
        <div className="vtabs" role="tablist">
          {ABAS.map(([k, l]) => <button key={k} role="tab" aria-selected={aba === k} onClick={() => setAba(k)}>{l}</button>)}
        </div>
        <Async q={q}>
          {(d) => (
            <>
              {aba === "visao" && <Visao d={d} mudou={q.reload} />}
              {aba === "metricas" && <Metricas d={d} />}
              {aba === "metas" && <Metas d={d} mudou={q.reload} />}
              {aba === "campanhas" && <CampanhasV code={code} />}
              {aba === "aprendizados" && <Aprendizados code={code} />}
              {aba === "mensagens" && <Logs code={code} />}
              {aba === "chats" && <Chats code={code} />}
              {aba === "radar" && <RadarV d={d} />}
              {aba === "conteudo" && <Conteudo d={d} />}
              {aba === "rotina" && <Rotina d={d} mudou={q.reload} />}
              {aba === "ia" && <IAs d={d} mudou={q.reload} />}
              {aba === "importar" && <Importar d={d} mudou={q.reload} />}
            </>
          )}
        </Async>
      </Page>
    </div>
  );
}

// ------------------------------------------------------------------ produto e ICP
const CAMPOS_PRODUTO: [string, string, boolean][] = [["nome", "Nome", false], ["problema", "Problema", false], ["proposta", "Proposta", false],
  ["modulos", "Módulos", true], ["precos", "Preços", true], ["provas", "Provas", true], ["fonte", "Fonte", false]];
const CAMPOS_ICP: [string, string, boolean][] = [["segmentos", "Segmentos", true], ["cargos", "Cargos", true], ["porte", "Porte", false],
  ["mercados", "Mercados", true], ["dores", "Dores", true], ["gatilhos", "Gatilhos", true], ["desqualificar", "Desqualificar", true], ["fonte", "Fonte", false]];

function Visao({ d, mudou }: { d: Detalhe; mudou: () => void }) {
  const { slug, can } = useWs();
  const v = d.vertical;
  const [ed, setEd] = useState(false);
  const [f, setF] = useState(() => ({ produto: { ...v.produto }, icp: { ...v.icp }, atuacoes: [...v.atuacoes], marcas: v.marcas.join(", "),
    caixas: (v.chatwoot.caixas ?? []).map((c) => `${c.conta}/${c.caixa}`).join("\n"), etiquetas: (v.chatwoot.etiquetas ?? []).join(", "),
    radar_produto: v.radar_produto ?? "", cor: v.cor, nome: v.nome }));
  const [err, setErr] = useState<ApiError | null>(null);
  async function salvar() {
    setErr(null);
    const caixas = f.caixas.split(/\s+/).filter(Boolean).map((x) => { const [a, b] = x.split("/").map(Number); return { conta: a, caixa: b }; });
    try {
      await api(`/w/${slug}/verticais/${v.code}`, { method: "PATCH", body: { nome: f.nome, cor: f.cor, produto: f.produto, icp: f.icp, atuacoes: f.atuacoes,
        marcas: f.marcas.split(",").map((x) => x.trim()).filter(Boolean), radar_produto: f.radar_produto || null,
        chatwoot: { caixas, etiquetas: f.etiquetas.split(",").map((x) => x.trim()).filter(Boolean) } } });
      setEd(false); mudou();
    } catch (e) { setErr(e as ApiError); }
  }
  const bloco = (titulo: string, campos: [string, string, boolean][], obj: Record<string, any>, set: (o: Record<string, any>) => void) => (
    <div className="card">
      <div className="eyebrow">{titulo}</div>
      {campos.map(([k, l, lista]) => (
        <div key={k} style={{ marginBottom: 14 }}>
          <div className="small muted">{l}</div>
          {ed ? (lista
            ? <textarea aria-label={l} rows={3} value={(obj[k] ?? []).join("\n")} onChange={(e) => set({ ...obj, [k]: e.target.value.split("\n").filter((x) => x.trim()) })} />
            : <input aria-label={l} value={obj[k] ?? ""} onChange={(e) => set({ ...obj, [k]: e.target.value })} />)
            : lista ? <div className="chips">{(obj[k] ?? []).length ? (obj[k] as string[]).map((x) => <span key={x} className="chip">{x}</span>) : <span className="muted">—</span>}</div>
              : <div style={{ fontSize: k === "proposta" ? 18 : 15 }}>{obj[k] || <span className="muted">—</span>}</div>}
        </div>
      ))}
    </div>
  );
  return (
    <>
      {can("executor.write") && (
        <div className="row">{ed ? <><button className="btn sm" onClick={salvar}>Salvar</button><button className="btn sm ghost" onClick={() => setEd(false)}>Cancelar</button></>
          : <button className="btn sm ghost" onClick={() => setEd(true)}>Editar produto, ICP e ligações</button>}{err && <ErrorBox e={err} />}</div>
      )}
      <div className="grid two">
        {bloco("Produto", CAMPOS_PRODUTO, f.produto, (o) => setF({ ...f, produto: o }))}
        {bloco("ICP", CAMPOS_ICP, f.icp, (o) => setF({ ...f, icp: o }))}
      </div>
      <div className="card">
        <div className="eyebrow">Ligações da vertical</div>
        {ed ? (
          <div className="field-row">
            <label>Nome<input value={f.nome} onChange={(e) => setF({ ...f, nome: e.target.value })} /></label>
            <label>Cor<select value={f.cor} onChange={(e) => setF({ ...f, cor: e.target.value })}>{["mint", "lime", "agro", "sky", "coral", "purple"].map((c) => <option key={c}>{c}</option>)}</select></label>
            <label>Radar (produto)<select value={f.radar_produto} onChange={(e) => setF({ ...f, radar_produto: e.target.value })}>
              <option value="">—</option>{["fintech", "agro", "retail", "ai", "tech_ops", "sales_platform"].map((c) => <option key={c}>{c}</option>)}</select></label>
            <label>Marcas de conteúdo (vírgula)<input value={f.marcas} onChange={(e) => setF({ ...f, marcas: e.target.value })} /></label>
            <label>Caixas do Chatwoot (conta/caixa, uma por linha)<textarea rows={4} value={f.caixas} onChange={(e) => setF({ ...f, caixas: e.target.value })} /></label>
            <label>Etiquetas do Chatwoot (vírgula)<input value={f.etiquetas} onChange={(e) => setF({ ...f, etiquetas: e.target.value })} /></label>
            <fieldset><legend>Atuações do executor</legend>
              {d.atuacoes_disponiveis.map((a) => (
                <label key={a.id} className="check"><input type="checkbox" checked={f.atuacoes.includes(a.id)}
                  onChange={(e) => setF({ ...f, atuacoes: e.target.checked ? [...f.atuacoes, a.id] : f.atuacoes.filter((x) => x !== a.id) })} />{a.nome}</label>))}
            </fieldset>
          </div>
        ) : (
          <div className="grid">
            <div><div className="small muted">Atuações</div><div className="chips">{v.atuacoes.map((a) => <span key={a} className="chip">{d.atuacoes_disponiveis.find((x) => x.id === a)?.nome ?? a}</span>)}</div></div>
            <div><div className="small muted">Caixas do Chatwoot</div><div className="chips">{(v.chatwoot.caixas ?? []).map((c) => <span key={`${c.conta}/${c.caixa}`} className="chip">conta {c.conta} · caixa {c.caixa}</span>)}</div></div>
            <div><div className="small muted">Marcas de conteúdo</div><div className="chips">{v.marcas.map((m) => <span key={m} className="chip">{m}</span>)}</div></div>
            <div><div className="small muted">Radar</div>{v.radar_produto ?? "—"}</div>
          </div>
        )}
      </div>
    </>
  );
}

// ------------------------------------------------------------------ métricas
function Metricas({ d }: { d: Detalhe }) {
  const [jan, setJan] = useState<"7d" | "30d" | "90d">("30d");
  const t = d.metricas.totais[jan] ?? {};
  const serie = d.metricas.serie;
  const K: [string, string, (x: any) => string, string?][] = [
    ["conversas_iniciadas", "Conversas iniciadas", n0], ["conversas_recebidas", "Conversas recebidas", n0], ["taxa_resposta", "Taxa de resposta", pct, "sobre as iniciadas"],
    ["taxa_positiva", "Resposta positiva", pct], ["conversoes", "Conversões", n0, "reunião, contrato, pagamento"], ["taxa_conversao", "Taxa de conversão", pct],
    ["optout", "Pedidos de SAIR", n0], ["mensagens_enviadas", "Mensagens enviadas", n0], ["disparos", "Disparos (planilha)", n0], ["reunioes", "Reuniões", n0]];
  return (
    <>
      <div className="row">
        <div className="vtabs">{(["7d", "30d", "90d"] as const).map((j) => <button key={j} aria-selected={jan === j} onClick={() => setJan(j)}>{j}</button>)}</div>
        <span className="small muted">Histórico importado: {n0(d.metricas.historico.conversas)} conversas · {quando(d.metricas.historico.de)} → {quando(d.metricas.historico.ate)}</span>
      </div>
      <div className="kpis">
        {K.map(([k, l, fmt, s]) => <div key={k} className="card kpi"><div className="l">{l}</div><div className="v">{fmt(t[k])}</div>{s && <div className="s">{s}</div>}</div>)}
        {Object.keys(t).filter((k) => !K.some(([x]) => x === k) && !!t[k]).sort().map((k) => (
          <div key={k} className="card kpi"><div className="l">{k.replace(/_/g, " ")}</div><div className="v">{k.startsWith("taxa") ? pct(t[k]) : n0(t[k])}</div><div className="s">planilha, diário ou legado</div></div>))}
      </div>
      <div className="grid two">
        <div className="card"><div className="eyebrow">Conversas por dia</div><Spark values={serie.map((x) => (x.conversas_iniciadas ?? 0) + (x.conversas_recebidas ?? 0))} label="conversas por dia" />
          <div className="eyebrow" style={{ marginTop: 18 }}>Taxa de resposta por dia</div><Spark values={serie.map((x) => x.taxa_resposta ?? 0)} label="taxa de resposta por dia" /></div>
        <div className="card"><div className="eyebrow">Conversões por dia</div><Spark values={serie.map((x) => x.conversoes ?? 0)} label="conversões por dia" />
          <div className="eyebrow" style={{ marginTop: 18 }}>SAIR por dia</div><Spark values={serie.map((x) => x.optout ?? 0)} label="pedidos de sair por dia" /></div>
      </div>
      <div className="tablewrap"><table>
        <thead><tr><th>Atuação do executor</th><th>Modo</th><th>Metas</th><th>Últimas leituras</th></tr></thead>
        <tbody>{d.metricas.atuacoes.map((a) => (
          <tr key={a.id}><td>{a.nome}</td><td><Badge v={a.modo} kind={KIND[a.modo]} /></td>
            <td><Badge v={`${a.metas_ok} ok`} kind="ok" /> <Badge v={`${a.metas_fora} fora`} kind={a.metas_fora ? "bad" : "muted"} /></td>
            <td className="small">{Object.entries(a.leituras).map(([k, x]) => `${k}: ${x < 1 && x > 0 ? pct(x) : n0(x)}`).join(" · ") || "—"}</td></tr>))}</tbody>
      </table></div>
    </>
  );
}

// ------------------------------------------------------------------ metas
function Metas({ d, mudou }: { d: Detalhe; mudou: () => void }) {
  const { slug, can } = useWs();
  const code = d.vertical.code;
  const [nova, setNova] = useState({ metrica: "", alvo: "", direcao: "min", periodo: "dia", unidade: "" });
  const [err, setErr] = useState<ApiError | null>(null);
  const w = can("executor.write");
  async function salvar(body: Record<string, unknown>) {
    setErr(null);
    try { await api(`/w/${slug}/verticais/${code}/metas`, { method: "POST", body }); mudou(); } catch (e) { setErr(e as ApiError); }
  }
  async function remover(id: string) {
    if (!window.confirm("Remover esta meta?")) return;
    try { await api(`/w/${slug}/verticais/${code}/metas/${id}`, { method: "DELETE" }); mudou(); } catch (e) { setErr(e as ApiError); }
  }
  return (
    <>
      {err && <ErrorBox e={err} />}
      <div className="tablewrap"><table>
        <thead><tr><th>Métrica</th><th>Meta</th><th>Realizado</th><th>Status</th><th>Origem</th>{w && <th></th>}</tr></thead>
        <tbody>{d.metas.map((m) => (
          <tr key={m.id}>
            <td>{m.metrica}<div className="small muted">por {m.periodo}</div></td>
            <td>{w ? <span className="row" style={{ gap: 6, flexWrap: "nowrap" }}>{m.direcao === "min" ? "≥" : "≤"}
              <input aria-label={`alvo ${m.metrica}`} type="number" step="any" style={{ width: 100 }} defaultValue={m.alvo}
                onBlur={(e) => Number(e.target.value) !== m.alvo && salvar({ ...m, alvo: Number(e.target.value) })} />{m.unidade}</span>
              : `${m.direcao === "min" ? "≥" : "≤"} ${m.alvo} ${m.unidade}`}</td>
            <td>{m.valor == null ? "—" : m.valor < 1 && m.metrica.startsWith("taxa") ? pct(m.valor) : n0(m.valor)}<div className="small muted">{m.dia ?? ""} {m.fonte ?? ""}</div></td>
            <td><Badge v={m.status.replace("_", " ")} kind={KIND[m.status]} /></td>
            <td className="small muted">{m.origem}</td>
            {w && <td className="row" style={{ flexWrap: "nowrap" }}><button className="btn sm ghost" onClick={() => salvar({ ...m, ativo: !m.ativo })}>{m.ativo ? "Desativar" : "Ativar"}</button>
              <button className="btn sm ghost" onClick={() => remover(m.id)}>Remover</button></td>}
          </tr>))}</tbody>
      </table></div>
      {w && (
        <div className="card row">
          <input aria-label="Métrica" placeholder="métrica (ex.: reunioes, taxa_resposta)" value={nova.metrica} onChange={(e) => setNova({ ...nova, metrica: e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "") })} style={{ maxWidth: 260 }} />
          <select aria-label="Direção" value={nova.direcao} onChange={(e) => setNova({ ...nova, direcao: e.target.value })} style={{ maxWidth: 150 }}><option value="min">no mínimo</option><option value="max">no máximo</option></select>
          <input aria-label="Alvo" placeholder="alvo" type="number" step="any" value={nova.alvo} onChange={(e) => setNova({ ...nova, alvo: e.target.value })} style={{ maxWidth: 110 }} />
          <select aria-label="Período" value={nova.periodo} onChange={(e) => setNova({ ...nova, periodo: e.target.value })} style={{ maxWidth: 140 }}><option value="dia">por dia</option><option value="semana">por semana</option><option value="mes">por mês</option></select>
          <input aria-label="Unidade" placeholder="unidade" value={nova.unidade} onChange={(e) => setNova({ ...nova, unidade: e.target.value })} style={{ maxWidth: 120 }} />
          <button className="btn sm" disabled={nova.metrica.length < 2 || nova.alvo === ""} onClick={() => salvar({ ...nova, alvo: Number(nova.alvo) }).then(() => setNova({ ...nova, metrica: "", alvo: "" }))}>Adicionar meta</button>
          <div className="small muted" style={{ width: "100%" }}>Medidas automáticas: conversas_iniciadas, conversas_recebidas, respostas, taxa_resposta, positivas, taxa_positiva, conversoes, taxa_conversao, optout, taxa_optout, reunioes, mensagens_enviadas. Planilhas importadas trazem as colunas delas (ex.: disparos, ligacoes).</div>
        </div>
      )}
    </>
  );
}

// ------------------------------------------------------------------ aprendizados com taxa por versão
type Versao = { id: string; versao: number; texto: string; status: string; origem: string; primeiro_uso: string | null; de: string | null; ate: string | null;
  enviadas: number; respostas: number; positivas: number; conversoes: number; optout: number; taxa_resposta: number | null; taxa_positiva: number | null;
  taxa_conversao: number | null; taxa_optout: number | null; delta_resposta?: number; delta_conversao?: number };
const ETAPA: Record<string, string> = { abertura: "Abertura", followup: "Follow-up", primeira_resposta: "Primeira resposta (inbound)" };
const SEG: Record<string, string> = { adv: "advocacia", cont: "contabilidade" };
const etapaNome = (e: string) => ETAPA[e] ?? (e.startsWith("abertura_") ? `Abertura · ${SEG[e.slice(9)] ?? e.slice(9)} (placar A/B)` : e);

// Evidência de estudo: força do achado + até 4 números (n, p, taxas). Esconde a fonte longa (vai no título).
function Evid({ e }: { e?: Record<string, any> }) {
  if (!e || !Object.keys(e).length) return <>—</>;
  const nums = Object.entries(e).filter(([k]) => k !== "fonte" && k !== "forca").slice(0, 4);
  const forte = String(e.forca ?? "");
  return (<span title={e.fonte ?? ""}>
    {forte && <Badge v={forte.split(" (")[0]} kind={forte.startsWith("forte") ? "ok" : forte.startsWith("fraca") || forte.startsWith("baixa") ? "warn" : "tracked"} />}
    {nums.map(([k, v]) => <div key={k}><span className="muted">{k.replace(/_/g, " ")}:</span> {String(v)}</div>)}
  </span>);
}

const pctV = (x?: number | null) => (x == null ? "—" : `${(x * 100).toFixed(1)}%`);
const CANAL_V: Record<string, string> = { chatwoot: "WhatsApp/Chatwoot", whatsapp_cloud: "Modelo WhatsApp", meta_ads: "Anúncio Meta",
  wati: "WATI", email_brevo: "E-mail" };

function CampanhasV({ code }: { code: string }) {
  const { slug } = useWs();
  const q = useApi<{ campanhas: any[] }>(`/w/${slug}/screening/vertical/${code}`);
  return (
    <Async q={q}>
      {(d) => !d.campanhas.length ? <p className="muted">Nenhuma campanha ligada a esta vertical ainda. O screening dos canais roda sozinho a cada 24 h (Integrações › Screening dos canais).</p> : (
        <div className="tablewrap"><table>
          <thead><tr><th>Canal</th><th>Campanha / modelo</th><th>Volume</th><th>Resultado</th></tr></thead>
          <tbody>{d.campanhas.map((c, i) => (
            <tr key={i}><td>{CANAL_V[c.canal] ?? c.canal}</td>
              <td className="small">{c.nome ?? c.abertura ?? c.caixa}{c.tipo === "modelo" && c.status ? ` · ${c.status}` : ""}</td>
              <td className="mono">{c.enviadas ?? c.impressoes ?? "—"}{c.gasto != null ? ` · ${Number(c.gasto).toFixed(0)} gastos` : ""}</td>
              <td className="small">{c.taxa_resposta != null ? `resposta ${pctV(c.taxa_resposta)} · positiva ${pctV(c.taxa_positiva)} · opt-out ${pctV(c.taxa_optout)}`
                : c.taxa_abertura != null ? `abertura ${pctV(c.taxa_abertura)} · clique ${pctV(c.taxa_clique)}`
                : c.leads != null ? `${c.leads} leads${c.custo_por_lead ? ` · ${c.custo_por_lead}/lead` : ""}` : c.categoria ?? "—"}</td></tr>))}</tbody>
        </table></div>)}
    </Async>
  );
}

function Aprendizados({ code }: { code: string }) {
  const { slug, can } = useWs();
  const [desde, setDesde] = useState("");
  const vq = useApi<{ etapas: Record<string, Versao[]>; min_amostra: number }>(`/w/${slug}/verticais/${code}/versoes${desde ? `?desde=${desde}` : ""}`);
  const [st, setSt] = useState("ativo");
  const aq = useApi<{ itens: { id: string; atuacao: string; tipo: string; texto: string; evidencia: Record<string, any>; peso: number; fonte: string }[] }>(`/w/${slug}/verticais/${code}/aprendizados?status=${st}`);
  const [novo, setNovo] = useState({ tipo: "regra_dono", texto: "" });
  const [err, setErr] = useState<ApiError | null>(null);
  const [filtro, setFiltro] = useState("vertical");
  const [mostrar, setMostrar] = useState(40);
  async function status(id: string, s: string) {
    try { await api(`/w/${slug}/verticais/${code}/versoes/${id}`, { method: "PATCH", body: { status: s } }); vq.reload(); } catch (e) { setErr(e as ApiError); }
  }
  async function criar() {
    try { await api(`/w/${slug}/verticais/${code}/aprendizados`, { method: "POST", body: novo }); setNovo({ ...novo, texto: "" }); aq.reload(); } catch (e) { setErr(e as ApiError); }
  }
  async function arquivar(id: string, s: string) {
    try { await api(`/w/${slug}/executor/aprendizados/${id}`, { method: "PATCH", body: { status: s } }); aq.reload(); } catch (e) { setErr(e as ApiError); }
  }
  const TK: Record<string, string> = { mensagem_vencedora: "ok", funcionou: "ok", mensagem_proibida: "bad", falhou: "bad", mensagem_fraca: "warn", regra_dono: "tracked", trava: "tracked", horario: "tracked" };
  return (
    <>
      {err && <ErrorBox e={err} />}
      <div className="row"><span className="small muted">Relatório de versões desde</span>
        <input type="date" aria-label="Desde" value={desde} onChange={(e) => setDesde(e.target.value)} style={{ maxWidth: 180 }} />
        <span className="small muted">Uma versão é o mesmo texto (nome, número e link ignorados) usado 3+ vezes. Vira aprendizado com 20+ envios.</span></div>
      <Async q={vq} isEmpty={(x) => !Object.keys(x.etapas).length}>
        {(x) => (
          <>{Object.entries(x.etapas).map(([etapa, vs]) => {
            const max = Math.max(...vs.map((v) => v.taxa_resposta ?? 0), 0.01);
            return (
              <div key={etapa} className="tablewrap">
                <table>
                  <thead><tr><th>{etapaNome(etapa)}</th><th className="num">Envios</th><th>Resposta</th><th className="num">Positiva</th><th className="num">Conversão</th><th className="num">SAIR</th><th className="num">Δ vs anterior</th><th>Status</th></tr></thead>
                  <tbody>{vs.map((v) => (
                    <tr key={v.id}>
                      <td style={{ maxWidth: 460 }}><strong>v{v.versao}</strong> <span className="small muted">{v.origem} · {v.de ?? v.primeiro_uso ?? "—"} → {v.ate ?? "—"}</span><div className="small">{v.texto}</div></td>
                      <td className="num">{n0(v.enviadas)}</td>
                      <td style={{ minWidth: 130 }}>{pct(v.taxa_resposta)}<div className="bar rate"><i style={{ width: `${((v.taxa_resposta ?? 0) / max) * 100}%` }} /></div></td>
                      <td className="num">{pct(v.taxa_positiva)}</td><td className="num">{pct(v.taxa_conversao)}</td><td className="num">{pct(v.taxa_optout)}</td>
                      <td className="num">{v.delta_resposta == null ? "—" : <span className={v.delta_resposta >= 0 ? "delta-up" : "delta-down"}>{v.delta_resposta >= 0 ? "+" : ""}{(v.delta_resposta * 100).toFixed(1)} p.p.</span>}</td>
                      <td>{can("executor.write") ? <select aria-label={`status v${v.versao}`} value={v.status} onChange={(e) => status(v.id, e.target.value)}><option>ativa</option><option>teste</option><option>arquivada</option></select> : <Badge v={v.status} kind={KIND[v.status]} />}</td>
                    </tr>))}</tbody>
                </table>
              </div>
            );
          })}</>
        )}
      </Async>
      <div className="row"><div className="vtabs">{["ativo", "arquivado"].map((s) => <button key={s} aria-selected={st === s} onClick={() => setSt(s)}>{s === "ativo" ? "Aprendizados ativos" : "Arquivados"}</button>)}</div>
        <select aria-label="Origem do aprendizado" value={filtro} onChange={(e) => { setFiltro(e.target.value); setMostrar(40); }} style={{ maxWidth: 300 }}>
          <option value="vertical">desta vertical (histórico e dono)</option><option value="todos">todos, inclusive das atuações</option>
          {[...new Set((aq.data?.itens ?? []).map((l) => l.atuacao))].filter((a) => !a.startsWith("vertical:")).map((a) => <option key={a} value={a}>atuação {a}</option>)}
        </select></div>
      {can("executor.write") && (
        <div className="card row">
          <select aria-label="Tipo" value={novo.tipo} onChange={(e) => setNovo({ ...novo, tipo: e.target.value })} style={{ maxWidth: 200 }}>
            {["regra_dono", "funcionou", "falhou", "mensagem_vencedora", "mensagem_proibida", "objecao", "horario", "observacao"].map((t) => <option key={t}>{t}</option>)}</select>
          <input style={{ flex: 1, minWidth: 240 }} placeholder="O que aprendemos (com número, se tiver)" value={novo.texto} onChange={(e) => setNovo({ ...novo, texto: e.target.value })} />
          <button className="btn sm" disabled={novo.texto.length < 3} onClick={criar}>Registrar</button>
        </div>
      )}
      <Async q={aq} isEmpty={(x) => !x.itens.length}>
        {(x0) => {
          const todos = x0.itens.filter((l) => filtro === "todos" || (filtro === "vertical" ? l.atuacao === `vertical:${code}` : l.atuacao === filtro));
          const x = { itens: todos.slice(0, mostrar) };
          return (<>
          {!todos.length && <div className="state">Nada aqui ainda. Importe o histórico desta vertical ou escolha "todos".</div>}
          {todos.length > 0 && <div className="tablewrap"><table>
            <thead><tr><th>Tipo</th><th>Aprendizado</th><th>Resultado (taxa da versão)</th><th>Fonte</th>{can("executor.write") && <th></th>}</tr></thead>
            <tbody>{x.itens.map((l) => (
              <tr key={l.id}>
                <td><Badge v={l.tipo.replace(/_/g, " ")} kind={TK[l.tipo] ?? "muted"} /><div className="small muted">{l.atuacao.replace("vertical:", "vertical ")}</div></td>
                <td style={{ maxWidth: 440 }}>{l.texto}</td>
                <td className="small">{l.evidencia?.enviadas ? <>
                  {l.evidencia.versao ? <strong>v{l.evidencia.versao} · </strong> : null}n={n0(l.evidencia.enviadas)} · resposta {pct(l.evidencia.taxa_resposta)}
                  {l.evidencia.media_etapa != null && <> (média {pct(l.evidencia.media_etapa)})</>} · conversão {pct(l.evidencia.taxa_conversao)} · SAIR {pct(l.evidencia.taxa_optout ?? l.evidencia.taxa_reclamacao)}</>
                  : l.evidencia?.melhor ? `${l.evidencia.melhor[0]}h: ${pct(l.evidencia.melhor[2] / l.evidencia.melhor[1])} vs ${l.evidencia.pior[0]}h: ${pct(l.evidencia.pior[2] / l.evidencia.pior[1])}` : l.evidencia?.rotina ?? <Evid e={l.evidencia} />}</td>
                <td className="small muted">{l.fonte}</td>
                {can("executor.write") && <td><button className="btn sm ghost" onClick={() => arquivar(l.id, st === "ativo" ? "arquivado" : "ativo")}>{st === "ativo" ? "Arquivar" : "Reativar"}</button></td>}
              </tr>))}</tbody>
          </table></div>}
          {todos.length > mostrar && <button className="btn ghost sm" onClick={() => setMostrar(mostrar + 60)}>Ver mais ({todos.length - mostrar})</button>}
          </>);
        }}
      </Async>
    </>
  );
}

// ------------------------------------------------------------------ mensagens e logs
function Logs({ code }: { code: string }) {
  const { slug } = useWs();
  const q = useApi<{ eventos: { em: string; por: string; acao: string; alvo: string; detalhe: any }[]; execucoes: { em: string; atuacao: string; tarefa: string; status: string; modo: string; resultado: any; erro: string | null }[];
    mensagens: { em: string; atuacao: string; tipo: string; status: string; destino: string | null; texto: string | null; motivo: string | null }[] }>(`/w/${slug}/verticais/${code}/logs`);
  const [aba, setAba] = useState<"mensagens" | "execucoes" | "eventos">("mensagens");
  return (
    <Async q={q}>
      {(d) => (
        <>
          <div className="vtabs">{([["mensagens", `Mensagens (${d.mensagens.length})`], ["execucoes", `Execuções (${d.execucoes.length})`], ["eventos", `Eventos (${d.eventos.length})`]] as const)
            .map(([k, l]) => <button key={k} aria-selected={aba === k} onClick={() => setAba(k)}>{l}</button>)}</div>
          {aba === "mensagens" && (d.mensagens.length ? <div className="tablewrap"><table>
            <thead><tr><th>Quando</th><th>Atuação</th><th>Texto</th><th>Status</th></tr></thead>
            <tbody>{d.mensagens.map((m, i) => <tr key={i}><td className="small">{quando(m.em)}</td><td className="small">{m.atuacao}<div className="muted">{m.tipo} · {m.destino}</div></td>
              <td style={{ maxWidth: 520, whiteSpace: "pre-wrap" }}>{m.texto ?? "—"}{m.motivo && <div className="small muted">motivo: {m.motivo}</div>}</td><td><Badge v={m.status.replace(/_/g, " ")} kind={m.status === "enviado" ? "ok" : m.status === "rejeitado" ? "bad" : "warn"} /></td></tr>)}</tbody>
          </table></div> : <div className="state">Nenhuma mensagem gerada pelo executor nesta vertical ainda.</div>)}
          {aba === "execucoes" && <div className="tablewrap"><table>
            <thead><tr><th>Quando</th><th>Atuação · tarefa</th><th>Modo</th><th>Status</th><th>Resultado</th></tr></thead>
            <tbody>{d.execucoes.map((r, i) => <tr key={i}><td className="small">{quando(r.em)}</td><td className="small">{r.atuacao}<div><strong>{r.tarefa}</strong></div></td>
              <td><Badge v={r.modo} kind={KIND[r.modo]} /></td><td><Badge v={r.status} kind={r.status === "executada" ? "ok" : r.status === "falhou" ? "bad" : "muted"} /></td>
              <td className="small mono" style={{ maxWidth: 420, wordBreak: "break-word" }}>{JSON.stringify(r.resultado).slice(0, 260)}{r.erro && <div className="delta-down">{r.erro}</div>}</td></tr>)}</tbody>
          </table></div>}
          {aba === "eventos" && <div className="tablewrap"><table>
            <thead><tr><th>Quando</th><th>Quem</th><th>Ação</th><th>Detalhe</th></tr></thead>
            <tbody>{d.eventos.map((e, i) => <tr key={i}><td className="small">{quando(e.em)}</td><td className="small">{e.por}</td><td>{e.acao}<div className="small muted">{e.alvo}</div></td>
              <td className="small mono" style={{ maxWidth: 460, wordBreak: "break-word" }}>{JSON.stringify(e.detalhe).slice(0, 260)}</td></tr>)}</tbody>
          </table></div>}
        </>
      )}
    </Async>
  );
}

// ------------------------------------------------------------------ chats
type ConvItem = { fonte: string; id: string; contato: string | null; canal: string; ultima: string | null; iniciada_por: string | null; respondeu: boolean;
  positivo: boolean; converteu: boolean; optout: boolean; mensagens: number; previa: string; ultima_de: string | null; etiquetas?: string[] };

function Chats({ code }: { code: string }) {
  const { slug } = useWs();
  const [f, setF] = useState({ fonte: "todas", resultado: "", q: "" });
  const [busca, setBusca] = useState("");
  const q = useApi<{ total: number; itens: ConvItem[]; chatwoot_caixas: number; chatwoot_ao_vivo: boolean }>(
    `/w/${slug}/verticais/${code}/conversas?fonte=${f.fonte}${f.resultado ? `&resultado=${f.resultado}` : ""}${f.q ? `&q=${encodeURIComponent(f.q)}` : ""}&limite=100`);
  const [sel, setSel] = useState<ConvItem | null>(null);
  const cq = useApi<{ contato: string | null; mensagens: { t: string | number | null; de: string; texto: string }[]; deep_link?: string; ao_vivo?: boolean; abertura?: { versao: number; texto: string } | null; etiquetas?: string[] }>(
    sel ? `/w/${slug}/verticais/${code}/conversas/${sel.fonte === "importada" ? `importada/${sel.id}` : `chatwoot/${sel.id}`}` : null);
  const fim = useRef<HTMLDivElement>(null);
  useEffect(() => { fim.current?.scrollIntoView({ block: "end" }); }, [cq.data]);
  return (
    <>
      <div className="row">
        <div className="vtabs">{[["todas", "Todas"], ["importadas", "Histórico importado"], ["chatwoot", "Chatwoot"]].map(([k, l]) => <button key={k} aria-selected={f.fonte === k} onClick={() => setF({ ...f, fonte: k })}>{l}</button>)}</div>
        <select aria-label="Resultado" value={f.resultado} onChange={(e) => setF({ ...f, resultado: e.target.value })} style={{ maxWidth: 200 }}>
          <option value="">qualquer resultado</option><option value="respondeu">respondeu</option><option value="positivo">positivo</option><option value="converteu">converteu</option><option value="optout">pediu para sair</option><option value="sem_resposta">sem resposta</option></select>
        <form onSubmit={(e) => { e.preventDefault(); setF({ ...f, q: busca }); }} style={{ display: "flex", gap: 8 }}><input aria-label="Buscar contato" placeholder="buscar contato" value={busca} onChange={(e) => setBusca(e.target.value)} style={{ maxWidth: 220 }} /></form>
      </div>
      <Async q={q}>
        {(d) => (
          <div className="split">
            <div className="card tight convlist" aria-label="Conversas">
              <div className="small muted" style={{ padding: "0 10px 8px" }}>{n0(d.total)} conversas · {d.chatwoot_caixas} caixas do Chatwoot ligadas {d.chatwoot_ao_vivo ? "· ao vivo" : "· última varredura"}</div>
              {d.itens.map((c) => (
                <button key={`${c.fonte}-${c.id}`} aria-current={sel?.id === c.id && sel?.fonte === c.fonte} onClick={() => setSel(c)}>
                  <div className="row" style={{ justifyContent: "space-between", flexWrap: "nowrap" }}><strong>{c.contato || "sem nome"}</strong><span className="small muted">{quando(c.ultima)}</span></div>
                  <div className="small muted" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.ultima_de === "nos" ? "Nós: " : ""}{c.previa}</div>
                  <div className="row" style={{ gap: 4, marginTop: 4 }}><Badge v={c.fonte} kind="muted" />{c.converteu && <Badge v="converteu" kind="ok" />}{c.positivo && <Badge v="positivo" kind="tracked" />}
                    {c.optout && <Badge v="SAIR" kind="bad" />}{!c.respondeu && <Badge v="sem resposta" kind="warn" />}</div>
                </button>))}
              {!d.itens.length && <div className="state">Sem conversas. Importe o histórico ou ligue caixas do Chatwoot na aba Produto e ICP.</div>}
            </div>
            <div className="card">
              {!sel ? <div className="muted">Escolha uma conversa.</div> : (
                <Async q={cq}>
                  {(c) => (
                    <>
                      <div className="row" style={{ justifyContent: "space-between" }}>
                        <h3>{c.contato || "Contato"}</h3>
                        <div className="row">{c.ao_vivo && <Badge v="ao vivo" kind="ok" />}{c.deep_link && <a className="btn sm ghost" href={c.deep_link} target="_blank" rel="noreferrer">Abrir no Chatwoot</a>}</div>
                      </div>
                      {c.abertura && <div className="small muted">Abertura usada: v{c.abertura.versao}</div>}
                      <div className="chatlog">
                        {c.mensagens.map((m, i) => <div key={i} className={`bubble ${m.de === "nos" ? "nos" : "contato"}`}>{m.texto}<span className="t">{quando(m.t)}</span></div>)}
                        <div ref={fim} />
                      </div>
                    </>
                  )}
                </Async>
              )}
            </div>
          </div>
        )}
      </Async>
    </>
  );
}

// ------------------------------------------------------------------ radar do segmento
function RadarV({ d }: { d: Detalhe }) {
  const { slug, can } = useWs();
  const code = d.vertical.code;
  const q = useApi<{ produto: string | null; itens: { id: string; nome: string; site: string | null; categoria: string; mercados: string[]; status: string; prioridade: boolean; preco: string | null; notas: string | null; fontes: number }[] }>(`/w/${slug}/verticais/${code}/radar`);
  const [nova, setNova] = useState({ name: "", website: "", notes: "" });
  const [err, setErr] = useState<ApiError | null>(null);
  async function add() {
    setErr(null);
    try { await api(`/w/${slug}/radar/competitors`, { method: "POST", body: { name: nova.name, website: nova.website || null, notes: nova.notes || null, products: [d.vertical.radar_produto], status: "tracked" } }); setNova({ name: "", website: "", notes: "" }); q.reload(); }
    catch (e) { setErr(e as ApiError); }
  }
  async function remover(id: string, nome: string) {
    if (!window.confirm(`Tirar ${nome} do radar? (fica arquivada, dá para reativar)`)) return;
    try { await api(`/w/${slug}/radar/competitors/${id}`, { method: "DELETE" }); q.reload(); } catch (e) { setErr(e as ApiError); }
  }
  if (!d.vertical.radar_produto) return <div className="state">Escolha o produto do radar na aba Produto e ICP.</div>;
  return (
    <>
      {err && <ErrorBox e={err} />}
      {can("radar.write") && (
        <div className="card row">
          <input aria-label="Empresa" placeholder="empresa" value={nova.name} onChange={(e) => setNova({ ...nova, name: e.target.value })} style={{ maxWidth: 240 }} />
          <input aria-label="Site" placeholder="https://site" value={nova.website} onChange={(e) => setNova({ ...nova, website: e.target.value })} style={{ maxWidth: 260 }} />
          <input aria-label="Notas" placeholder="por que acompanhar" value={nova.notes} onChange={(e) => setNova({ ...nova, notes: e.target.value })} />
          <button className="btn sm" disabled={nova.name.length < 2} onClick={add}>Adicionar ao radar</button>
        </div>
      )}
      <Async q={q} isEmpty={(x) => !x.itens.length}>
        {(x) => (
          <div className="vgrid">
            {x.itens.map((c) => (
              <article key={c.id} className="card">
                <div className="row" style={{ justifyContent: "space-between" }}><h3>{c.nome}</h3>{c.prioridade && <Badge v="prioridade" kind="warn" />}</div>
                <div className="small muted">{c.categoria} · {c.mercados.join(", ") || "—"} · {c.fontes} fonte(s)</div>
                {c.site && <a className="small" href={c.site} target="_blank" rel="noreferrer">{c.site}</a>}
                {c.preco && <div className="small">Preço: {c.preco}</div>}
                {c.notas && <p className="small muted">{c.notas.slice(0, 220)}</p>}
                <div className="row"><Link className="btn sm ghost" to={`/w/${slug}/radar`}>Abrir no radar</Link>
                  {can("radar.write") && <button className="btn sm ghost" onClick={() => remover(c.id, c.nome)}>Remover</button>}</div>
              </article>))}
          </div>
        )}
      </Async>
    </>
  );
}

// ------------------------------------------------------------------ conteúdo e redes
function Conteudo({ d }: { d: Detalhe }) {
  const { slug } = useWs();
  const marcas = d.vertical.marcas;
  const [marca, setMarca] = useState(marcas[0] ?? "");
  const q = useApi<{ items: { id: string; marca: string; status: string; tema: string; publicado_em: string | null; permalink: string | null; legenda: string | null; metricas: any }[] }>(
    marca ? `/w/${slug}/social/posts?marca=${encodeURIComponent(marca)}&limite=30` : null);
  const pautas = useApi<{ itens: { id: string; conteudo: Record<string, any>; status: string; criado_em: string }[] }>(
    d.vertical.atuacoes.some((a) => a.includes("conteudo")) ? `/w/${slug}/executor/outbox?status=aguardando_aprovacao&atuacao=${d.vertical.atuacoes.find((a) => a.includes("conteudo"))}` : null);
  return (
    <>
      {marcas.length ? <div className="vtabs">{marcas.map((m) => <button key={m} aria-selected={marca === m} onClick={() => setMarca(m)}>{m}</button>)}</div>
        : <div className="state">Nenhuma marca de conteúdo ligada a esta vertical (aba Produto e ICP).</div>}
      {marca && (
        <Async q={q} isEmpty={(x) => !x.items.length}>
          {(x) => (
            <div className="vgrid">{x.items.map((p) => (
              <article key={p.id} className="card">
                <div className="row" style={{ justifyContent: "space-between" }}><Badge v={p.status.replace(/_/g, " ")} kind={p.status === "publicado" ? "ok" : "warn"} /><span className="small muted">{quando(p.publicado_em)}</span></div>
                <h3 style={{ fontSize: 18, margin: "10px 0 6px" }}>{p.tema}</h3>
                <p className="small muted" style={{ whiteSpace: "pre-wrap" }}>{(p.legenda ?? "").slice(0, 240)}</p>
                <div className="row">{p.permalink && <a className="btn sm ghost" href={p.permalink} target="_blank" rel="noreferrer">Ver post</a>}<Link className="btn sm ghost" to={`/w/${slug}/social`}>Fila e aprovação</Link></div>
              </article>))}</div>
          )}
        </Async>
      )}
      {pautas.data && (
        <div className="card"><div className="eyebrow">Pautas da Binary plat aguardando aprovação</div>
          {pautas.data.itens.length ? pautas.data.itens.map((p) => <div key={p.id} style={{ padding: "10px 0", borderTop: "1px solid var(--line)" }}><strong>{p.conteudo.marca}: {p.conteudo.tema}</strong><div className="small">{p.conteudo.gancho}</div></div>)
            : <div className="muted small">Nenhuma pauta pendente.</div>}
          <Link className="small" to={`/w/${slug}/executor`}>Aprovar no Executor</Link></div>
      )}
      <div className="small muted">Vídeo é produzido só pela sessão Claude (Opus); pautas e legendas, pela Binary plat com o que performou.</div>
    </>
  );
}

// ------------------------------------------------------------------ rotina
function Rotina({ d, mudou }: { d: Detalhe; mudou: () => void }) {
  const { slug, can } = useWs();
  const code = d.vertical.code;
  const [texto, setTexto] = useState(d.rotina?.texto ?? "");
  const [motivo, setMotivo] = useState("");
  const [ver, setVer] = useState<{ versao: number; texto: string } | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  async function salvar() {
    setErr(null);
    try { const r = await api<{ versao: number }>(`/w/${slug}/verticais/${code}/rotina`, { method: "PUT", body: { texto, motivo: motivo || null } }); setMsg(`Rotina salva como v${r.versao}.`); setMotivo(""); mudou(); }
    catch (e) { setErr(e as ApiError); }
  }
  async function abrir(v: number) {
    try { setVer(await api(`/w/${slug}/verticais/${code}/rotina/${v}`)); } catch (e) { setErr(e as ApiError); }
  }
  return (
    <>
      {err && <ErrorBox e={err} />}{msg && <div className="notice ok" role="status">{msg}</div>}
      <div className="grid two">
        <div className="card">
          <div className="eyebrow">Rotina escrita · v{d.rotina?.versao ?? 0}</div>
          <textarea className="code" aria-label="Rotina" value={texto} onChange={(e) => setTexto(e.target.value)} readOnly={!can("executor.write")} />
          {can("executor.write") && <div className="row" style={{ marginTop: 10 }}>
            <input aria-label="Motivo" placeholder="motivo da mudança" value={motivo} onChange={(e) => setMotivo(e.target.value)} />
            <button className="btn sm" disabled={texto === d.rotina?.texto || texto.length < 10} onClick={salvar}>Salvar nova versão</button></div>}
        </div>
        <div className="card">
          <div className="eyebrow">Versões</div>
          {d.rotina_historico.map((h) => <div key={h.versao} className="row" style={{ justifyContent: "space-between", padding: "8px 0", borderTop: "1px solid var(--line)" }}>
            <div><strong>v{h.versao}</strong> <span className="small muted">{h.autor} · {quando(h.em)}</span><div className="small">{h.motivo}</div></div>
            <button className="btn sm ghost" onClick={() => abrir(h.versao)}>Ver</button></div>)}
          {ver && <><div className="eyebrow" style={{ marginTop: 14 }}>v{ver.versao}</div><pre>{ver.texto}</pre>
            {can("executor.write") && <button className="btn sm ghost" style={{ marginTop: 8 }} onClick={() => setTexto(ver.texto)}>Usar como base</button>}</>}
        </div>
      </div>
      <h2>Tarefas que o executor roda</h2>
      {Object.entries(d.planos).map(([aid, p]) => <PlanoEditor key={aid + p.versao} aid={aid} p={p} tipos={d.tipos_tarefa} mudou={mudou} />)}
    </>
  );
}

function PlanoEditor({ aid, p, tipos, mudou }: { aid: string; p: Detalhe["planos"][string]; tipos: Detalhe["tipos_tarefa"]; mudou: () => void }) {
  const { slug, can } = useWs();
  const [ts, setTs] = useState<Tarefa[]>(() => p.tarefas.map((t) => ({ ...t })));
  const [racional, setRacional] = useState("");
  const [err, setErr] = useState<ApiError | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const mudouAlgo = JSON.stringify(ts) !== JSON.stringify(p.tarefas);
  function set(i: number, patch: Partial<Tarefa>) { setTs(ts.map((t, j) => (j === i ? { ...t, ...patch } : t))); }
  async function salvar() {
    setErr(null);
    try {
      const np = await api<{ id: string; versao: number; status: string }>(`/w/${slug}/executor/planos`, { method: "POST", body: { atuacao: aid, tarefas: ts, racional: racional || "edição na rotina da vertical" } });
      if (np.status === "proposto" && can("executor.approve")) await api(`/w/${slug}/executor/planos/${np.id}/decisao`, { method: "POST", body: { aprovar: true, motivo: "editado na rotina da vertical" } });
      setOk(`Plano v${np.versao} ${can("executor.approve") ? "ativo" : "proposto"}.`); mudou();
    } catch (e) { setErr(e as ApiError); }
  }
  return (
    <div className="card">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <div><div className="eyebrow">{p.fuso} · plano v{p.versao}{p.propostas ? ` · ${p.propostas} proposta(s)` : ""}</div><h3>{p.nome}</h3></div><Badge v={p.modo} kind={KIND[p.modo]} />
      </div>
      <div className="tablewrap" style={{ marginTop: 12 }}><table>
        <thead><tr><th>Tarefa</th><th>Quantidade</th><th>Dias</th><th>Horários</th><th>Ativa</th></tr></thead>
        <tbody>{ts.map((t, i) => (
          <tr key={t.id}>
            <td><strong>{t.id}</strong> <span className="small muted">{t.tipo}</span><div className="small muted">{tipos[t.tipo]?.descricao}</div>{t.params?.regra && <div className="small">{t.params.regra}</div>}</td>
            <td>{t.quantidade == null ? "—" : <input aria-label={`quantidade ${t.id}`} type="number" min={0} value={t.quantidade} style={{ width: 90 }} disabled={!can("executor.write")}
              onChange={(e) => set(i, { quantidade: Number(e.target.value) })} />}{p.tetos[t.tipo] != null && <div className="small muted">teto {p.tetos[t.tipo]}</div>}</td>
            <td><input aria-label={`dias ${t.id}`} value={t.agenda.dias} style={{ width: 80 }} disabled={!can("executor.write")} onChange={(e) => set(i, { agenda: { ...t.agenda, dias: e.target.value } })} /></td>
            <td>{t.agenda.horarios ? <input aria-label={`horários ${t.id}`} value={t.agenda.horarios.join(", ")} disabled={!can("executor.write")}
              onChange={(e) => set(i, { agenda: { ...t.agenda, horarios: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) } })} />
              : <span className="small">a cada <input aria-label={`intervalo ${t.id}`} type="number" value={t.agenda.intervalo_min} style={{ width: 70 }} disabled={!can("executor.write")}
                onChange={(e) => set(i, { agenda: { ...t.agenda, intervalo_min: Number(e.target.value) } })} /> min, {t.agenda.janela}</span>}</td>
            <td><input type="checkbox" aria-label={`ativa ${t.id}`} checked={t.ativa !== false} disabled={!can("executor.write")} onChange={(e) => set(i, { ativa: e.target.checked })} style={{ width: 18 }} /></td>
          </tr>))}</tbody>
      </table></div>
      {can("executor.write") && mudouAlgo && <div className="row" style={{ marginTop: 10 }}>
        <input aria-label="Racional" placeholder="por que mudar (fica no histórico)" value={racional} onChange={(e) => setRacional(e.target.value)} />
        <button className="btn sm" onClick={salvar}>Salvar plano</button><button className="btn sm ghost" onClick={() => setTs(p.tarefas.map((t) => ({ ...t })))}>Desfazer</button></div>}
      {err && <ErrorBox e={err} />}{ok && <div className="notice ok">{ok}</div>}
    </div>
  );
}

// ------------------------------------------------------------------ IA: orquestradora, IAs da vertical e instruções do dono
function IAs({ d, mudou }: { d: Detalhe; mudou: () => void }) {
  const { slug, can } = useWs();
  const code = d.vertical.code;
  const [prompt, setPrompt] = useState("");
  const [alvo, setAlvo] = useState<"abliterated" | "polimata">("abliterated");
  const [pipe, setPipe] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiError | null>(null);
  const [atual, setAtual] = useState<Orq | null>(null);
  async function enviar() {
    setErr(null); setBusy(true);
    try { setAtual(await api<Orq>(`/w/${slug}/verticais/${code}/orquestrar`, { method: "POST", body: { prompt, alvo, pipeline_id: pipe || null } })); setPrompt(""); mudou(); }
    catch (e) { setErr(e as ApiError); } finally { setBusy(false); }
  }
  return (
    <>
      <div className="card">
        <div className="eyebrow">IA orquestradora · lê a vertical inteira</div>
        <textarea aria-label="Pedido" rows={4} placeholder="Ex.: Compare as aberturas v1 e v2, suba a meta de reuniões se o histórico permitir e reescreva o prompt do SDR para usar a vencedora."
          value={prompt} onChange={(e) => setPrompt(e.target.value)} disabled={!can("executor.write")} />
        <div className="row" style={{ marginTop: 10 }}>
          <div className="vtabs">{([["abliterated", "Binary plat · abliterated"], ["polimata", "Polímata"]] as const).map(([k, l]) => <button key={k} aria-selected={alvo === k} onClick={() => setAlvo(k)}>{l}</button>)}</div>
          {alvo === "polimata" && <input aria-label="Pipeline" placeholder="pipeline_id do Polímata" value={pipe} onChange={(e) => setPipe(e.target.value)} style={{ maxWidth: 240 }} />}
          <button className="btn" disabled={busy || prompt.length < 3 || !can("executor.write")} onClick={enviar}>{busy ? "Pensando…" : "Enviar"}</button>
        </div>
        <div className="small muted" style={{ marginTop: 8 }}>A resposta vem com ações (meta, aprendizado, rotina, prompt de IA, versão de mensagem para teste, plano, radar, treino, chamada ao Polímata). Nada muda até você aplicar; quantidade acima do teto e texto proibido são recusados.</div>
        {err && <ErrorBox e={err} />}
      </div>
      {atual && <OrqCard o={atual} code={code} aberta mudou={(o) => { setAtual(o); mudou(); }} />}
      {d.orquestracoes.filter((o) => o.id !== atual?.id).length > 0 && (
        <details className="card"><summary>Histórico de pedidos ({d.orquestracoes.length})</summary>
          {d.orquestracoes.filter((o) => o.id !== atual?.id).map((o) => <OrqCard key={o.id} o={o} code={code} mudou={() => mudou()} />)}</details>
      )}
      <h2>IAs que operam a vertical</h2>
      <div className="grid two" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(420px, 1fr))" }}>
        {Object.entries(d.ias).map(([papel, vs]) => <IACard key={papel + vs[0].versao} code={code} papel={papel} vs={vs} mudou={mudou} />)}
      </div>
      {can("executor.write") && <NovaIA code={code} mudou={mudou} />}
      <Instrucoes d={d} mudou={mudou} />
    </>
  );
}

function OrqCard({ o, code, aberta, mudou }: { o: Orq; code: string; aberta?: boolean; mudou: (o: Orq) => void }) {
  const { slug, can } = useWs();
  const [sel, setSel] = useState<number[]>(() => o.acoes.map((a, i) => (a.valido && !a.aplicada ? i : -1)).filter((i) => i >= 0));
  const [err, setErr] = useState<ApiError | null>(null);
  async function aplicar() {
    setErr(null);
    try { const r = await api<{ orquestracao: Orq }>(`/w/${slug}/verticais/${code}/orquestracoes/${o.id}/aplicar`, { method: "POST", body: { indices: sel } }); mudou(r.orquestracao); }
    catch (e) { setErr(e as ApiError); }
  }
  const resumo = (a: Acao) => {
    const { tipo, valido, erro, aplicada, resultado, ...r } = a;
    void tipo; void valido; void erro; void aplicada; void resultado;
    return Object.entries(r).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v).slice(0, 300) : String(v).slice(0, 400)}`).join("\n");
  };
  return (
    <details className="card" open={aberta} style={{ marginTop: 10 }}>
      <summary><Badge v={o.status} kind={KIND[o.status]} /> <Badge v={o.alvo} kind="muted" /> <Badge v={o.origem} kind="tracked" /> <span className="small muted">{o.por} · {quando(o.criado_em)}</span>
        <div style={{ marginTop: 6 }}>{o.prompt.slice(0, 200)}</div></summary>
      {o.resposta && <p style={{ whiteSpace: "pre-wrap" }}>{o.resposta}</p>}
      {o.acoes.map((a, i) => (
        <div key={i} className="card tight" style={{ marginTop: 8, opacity: a.valido === false ? .7 : 1 }}>
          <label className="check">
            <input type="checkbox" disabled={!a.valido || a.aplicada || !can("executor.write")} checked={sel.includes(i)} onChange={(e) => setSel(e.target.checked ? [...sel, i] : sel.filter((x) => x !== i))} />
            <strong>{a.tipo.replace(/_/g, " ")}</strong> {a.aplicada ? <Badge v="aplicada" kind="ok" /> : a.valido === false ? <Badge v="recusada" kind="bad" /> : <Badge v="pronta" kind="warn" />}
          </label>
          <pre style={{ marginTop: 6, maxHeight: 200 }}>{resumo(a)}</pre>
          {a.erro && <div className="small delta-down">{a.erro}</div>}
        </div>))}
      {can("executor.write") && o.acoes.some((a) => a.valido && !a.aplicada) && <button className="btn sm" style={{ marginTop: 10 }} disabled={!sel.length} onClick={aplicar}>Aplicar selecionadas</button>}
      {err && <ErrorBox e={err} />}
    </details>
  );
}

function IACard({ code, papel, vs, mudou }: { code: string; papel: string; vs: IA[]; mudou: () => void }) {
  const { slug, can } = useWs();
  const a = vs[0];
  const [prompt, setPrompt] = useState(a.prompt);
  const [modelo, setModelo] = useState(a.modelo);
  const [motivo, setMotivo] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  async function chamar(path: string, body?: unknown, ok?: (r: any) => string) {
    setErr(null); setMsg(null);
    try { const r = await api(path, { method: "POST", body }); setMsg(ok ? ok(r) : "feito"); mudou(); } catch (e) { setErr(e as ApiError); }
  }
  const base = `/w/${slug}/verticais/${code}/ias/${papel}`;
  return (
    <article className="card">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <div><div className="eyebrow">{papel} · v{a.versao} · {a.motor}</div><h3>{a.nome}</h3></div>
        <div className="row">{a.remoto?.prompt_id && <Badge v={`publicado v${a.remoto.publicado_v}`} kind="ok" />}{a.remoto?.treino && <Badge v={a.remoto.treino.simulado ? "treino simulado" : "treinado"} kind="tracked" />}</div>
      </div>
      <textarea className="code" aria-label={`prompt ${papel}`} style={{ minHeight: 180 }} value={prompt} onChange={(e) => setPrompt(e.target.value)} readOnly={!can("executor.write")} />
      {can("executor.write") && <>
        <div className="row" style={{ marginTop: 8 }}>
          <input aria-label="Modelo" value={modelo} onChange={(e) => setModelo(e.target.value)} style={{ maxWidth: 240 }} />
          <input aria-label="Motivo" placeholder="motivo" value={motivo} onChange={(e) => setMotivo(e.target.value)} />
        </div>
        <div className="row" style={{ marginTop: 8 }}>
          <button className="btn sm" disabled={prompt === a.prompt && modelo === a.modelo} onClick={() => chamar(base, { prompt, modelo, motivo: motivo || null }, (r) => `Salva como v${r.versao}.`)}>Salvar versão</button>
          <button className="btn sm ghost" onClick={() => chamar(`${base}/publicar`, undefined, (r) => `Publicado na Binary plat (v${r.versao}).`)}>Publicar na Binary plat</button>
          {can("ai.train") && <button className="btn sm ghost" onClick={() => chamar(`${base}/treinar`, undefined, (r) => `Treino ${r.treino}${r.simulado ? " (simulado: Polímata em dry_run)" : " enviado à Forja"}.`)}>Treinar na Forja</button>}
        </div>
      </>}
      {msg && <div className="notice ok" style={{ marginTop: 8 }}>{msg}</div>}{err && <ErrorBox e={err} />}
      {vs.length > 1 && <details className="small" style={{ marginTop: 8 }}><summary>Versões anteriores</summary>
        {vs.slice(1).map((x) => <div key={x.id} className="row" style={{ justifyContent: "space-between", padding: "6px 0", borderTop: "1px solid var(--line)" }}>
          <span>v{x.versao} · {x.autor} · {quando(x.criado_em)} {x.motivo ? `· ${x.motivo}` : ""}</span>
          {can("executor.write") && <button className="btn sm ghost" onClick={() => chamar(`${base}/restaurar/${x.versao}`, undefined, (r) => `Restaurada como v${r.versao}.`)}>Restaurar</button>}</div>)}</details>}
    </article>
  );
}

function NovaIA({ code, mudou }: { code: string; mudou: () => void }) {
  const { slug } = useWs();
  const [f, setF] = useState({ papel: "", nome: "", prompt: "", motor: "abliterated" });
  const [err, setErr] = useState<ApiError | null>(null);
  async function criar() {
    setErr(null);
    try { await api(`/w/${slug}/verticais/${code}/ias/${f.papel}`, { method: "POST", body: { prompt: f.prompt, nome: f.nome, motor: f.motor, motivo: "criada na tela" } }); setF({ papel: "", nome: "", prompt: "", motor: "abliterated" }); mudou(); }
    catch (e) { setErr(e as ApiError); }
  }
  return (
    <details className="card"><summary>Criar outra IA para esta vertical</summary>
      <div className="field-row" style={{ marginTop: 10 }}>
        <label>Papel<input value={f.papel} placeholder="ex.: objecoes" onChange={(e) => setF({ ...f, papel: e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "") })} /></label>
        <label>Nome<input value={f.nome} onChange={(e) => setF({ ...f, nome: e.target.value })} /></label>
        <label>Motor<select value={f.motor} onChange={(e) => setF({ ...f, motor: e.target.value })}><option value="abliterated">Binary plat · abliterated</option><option value="polimata">Polímata</option></select></label>
      </div>
      <textarea aria-label="Prompt da nova IA" rows={5} style={{ marginTop: 10 }} value={f.prompt} placeholder="O que essa IA faz, com que dados e com quais limites." onChange={(e) => setF({ ...f, prompt: e.target.value })} />
      <button className="btn sm" style={{ marginTop: 10 }} disabled={f.papel.length < 2 || f.prompt.length < 20} onClick={criar}>Criar IA</button>
      {err && <ErrorBox e={err} />}
    </details>
  );
}

function Instrucoes({ d, mudou }: { d: Detalhe; mudou: () => void }) {
  const { slug, can } = useWs();
  const [texto, setTexto] = useState("");
  const [err, setErr] = useState<ApiError | null>(null);
  async function chamar(path: string, method: string, body?: unknown) {
    setErr(null);
    try { await api(path, { method, body }); mudou(); } catch (e) { setErr(e as ApiError); }
  }
  return (
    <div className="card">
      <div className="eyebrow">IA que lê o que você pede ao Claude Opus</div>
      <p className="small muted" style={{ marginTop: 0 }}>
        A sessão Claude (Opus) registra aqui cada pedido seu (<code>POST /api/w/{slug}/instrucoes</code> com token de agente). Com o executor ligado,
        o heartbeat entrega cada instrução à orquestradora, que transforma em mudanças. Autonomia atual: <strong>{d.autonomia_claude === "aplicar" ? "aplica o que é de baixo risco" : "só propõe"}</strong>.
      </p>
      {can("executor.write") && <div className="row"><input aria-label="Nova instrução" placeholder="Escreva uma instrução para esta vertical" value={texto} onChange={(e) => setTexto(e.target.value)} />
        <button className="btn sm" disabled={texto.length < 3} onClick={() => chamar(`/w/${slug}/instrucoes`, "POST", { texto, vertical: d.vertical.code }).then(() => setTexto(""))}>Registrar</button></div>}
      {err && <ErrorBox e={err} />}
      <div style={{ marginTop: 10 }}>
        {d.instrucoes.map((i) => (
          <div key={i.id} className="row" style={{ justifyContent: "space-between", padding: "10px 0", borderTop: "1px solid var(--line)", flexWrap: "nowrap" }}>
            <div><Badge v={i.status} kind={KIND[i.status]} /> <Badge v={i.origem} kind="muted" /> {!i.vertical && <Badge v="todas as verticais" kind="muted" />}
              <div style={{ marginTop: 4 }}>{i.texto}</div><div className="small muted">{i.por} · {quando(i.criado_em)}</div></div>
            {can("executor.write") && ["pendente", "falhou", "registrada"].includes(i.status) && <div className="row" style={{ flexWrap: "nowrap" }}>
              <button className="btn sm ghost" onClick={() => chamar(`/w/${slug}/instrucoes/${i.id}/processar`, "POST")}>Processar agora</button>
              {i.status !== "registrada" && <button className="btn sm ghost" onClick={() => chamar(`/w/${slug}/instrucoes/${i.id}`, "PATCH", { status: "descartada" })}>Descartar</button>}</div>}
          </div>))}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ importar histórico
function Importar({ d, mudou }: { d: Detalhe; mudou: () => void }) {
  const { slug, can } = useWs();
  const code = d.vertical.code;
  const [files, setFiles] = useState<File[]>([]);
  const [meus, setMeus] = useState("Binary XZ");
  const [fmt, setFmt] = useState("dmy");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<Record<string, any> | null>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  const [over, setOver] = useState(false);
  const total = useMemo(() => files.reduce((a, f) => a + f.size, 0), [files]);
  async function enviar() {
    setErr(null); setBusy(true); setRes(null);
    try { setRes(await upload(`/w/${slug}/verticais/${code}/importar`, { arquivos: files, meus_nomes: meus, formato_data: fmt })); setFiles([]); mudou(); }
    catch (e) { setErr(e as ApiError); } finally { setBusy(false); }
  }
  if (!can("executor.write")) return <div className="state">Só admin ou diretor importa histórico.</div>;
  return (
    <>
      <div className="card" onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); setFiles([...files, ...Array.from(e.dataTransfer.files)]); }}
        style={{ borderStyle: "dashed", borderColor: over ? "var(--v)" : undefined, textAlign: "center", padding: 40 }}>
        <div className="eyebrow">Histórico desta vertical</div>
        <h3>Solte aqui as conversas e planilhas</h3>
        <p className="small muted">Exportação do WhatsApp (.txt ou .zip, uma ou várias conversas) · planilha (.csv/.xlsx) de mensagens (data, conversa, direção, texto) ou de totais por dia (data, disparos, respostas, reuniões…) · diário de experimentos (.md, um dia por arquivo) · placar A/B de variantes (.json, como o variantes.json da Core) · JSON do Chatwoot · .zip com tudo junto. Até 300 MB por envio.</p>
        <label className="btn ghost" style={{ display: "inline-flex", cursor: "pointer" }}>Escolher arquivos
          <input type="file" multiple accept=".txt,.md,.zip,.csv,.xlsx,.json" style={{ display: "none" }} onChange={(e) => setFiles([...files, ...Array.from(e.target.files ?? [])])} /></label>
        {files.length > 0 && <div className="chips" style={{ justifyContent: "center", marginTop: 14 }}>{files.map((f, i) => <span key={i} className="chip">{f.name}<button aria-label={`tirar ${f.name}`} onClick={() => setFiles(files.filter((_, j) => j !== i))}>×</button></span>)}</div>}
      </div>
      <div className="card field-row">
        <label>Seus nomes nas conversas (vírgula)<input value={meus} onChange={(e) => setMeus(e.target.value)} /></label>
        <label>Formato da data<select value={fmt} onChange={(e) => setFmt(e.target.value)}><option value="dmy">dia/mês/ano</option><option value="mdy">mês/dia/ano</option></select></label>
        <button className="btn" disabled={!files.length || busy} onClick={enviar}>{busy ? "Lendo…" : `Importar ${files.length} arquivo(s) · ${(total / 1048576).toFixed(1)} MB`}</button>
      </div>
      <div className="small muted">Telefone e e-mail são mascarados ao gravar. Reimportar o mesmo arquivo atualiza, não duplica. Cada importação refaz versões, taxas, métricas e aprendizados da vertical.</div>
      {err && <ErrorBox e={err} />}
      {res && <div className="notice ok" role="status"><div>
        <strong>{res.conversas_novas} conversas novas</strong>, {res.conversas_atualizadas} atualizadas, {res.leituras_planilha} leituras de planilha · {res.variantes_placar ? `${res.variantes_placar} variantes do placar A/B · ` : ""}{res.versoes} versões de mensagem · {res.dias} dias · {res.aprendizados} aprendizados novos.
        {res.avisos?.length > 0 && <ul>{res.avisos.map((a: string, i: number) => <li key={i}>{a}</li>)}</ul>}</div></div>}
      {d.importacoes.length > 0 && <div className="tablewrap"><table>
        <thead><tr><th>Quando</th><th>Arquivos</th><th>Resultado</th><th>Por</th></tr></thead>
        <tbody>{d.importacoes.map((b) => <tr key={b.id}><td className="small">{quando(b.em)}</td><td className="small" style={{ maxWidth: 360 }}>{b.arquivo}</td>
          <td className="small">{b.resumo.conversas_novas ?? 0} novas · {b.resumo.conversas_atualizadas ?? 0} atualizadas · {b.resumo.versoes ?? 0} versões · {b.resumo.leituras_planilha ?? 0} leituras</td><td className="small">{b.por}</td></tr>)}</tbody>
      </table></div>}
    </>
  );
}
