import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError, stream } from "../api";
import { useWs } from "../App";
import { Badge, ErrorBox, useApi } from "../ui";

type Lista = { conversas: { id: string; titulo: string; atualizada_em: string }[]; modelo: string; configurada: boolean };
type Msg = { de: string; texto: string; turno: number; anexos?: string[] };
type Acao = { ferramenta: string; entrada: Record<string, unknown>; ok: boolean; erro?: string; turno?: number };
type Serie = { nome: string; pontos: { x: string; y: number }[] };
type Art = {
  id: string; tipo: "grafico" | "aprovacao" | "roteiro"; turno: number;
  modelo?: string; formato?: string; gancho?: string; cta?: string; legenda?: string; hashtags?: string[]; checar?: string[];
  cenas?: { segundos: number; narracao: string; visual: string; texto_tela: string }[];
  titulo?: string; grafico?: "barra" | "linha"; unidade?: string; series?: Serie[];
  acao?: string; argumentos?: Record<string, unknown>; resumo?: string; status?: string; resultado?: unknown; erro?: string;
};

const NOMES: Record<string, string> = {
  panorama: "leu o panorama", ler_vertical: "leu a vertical", definir_modo: "mudou um modo", pausar_tudo: "pausou o envio",
  criar_meta: "ajustou uma meta", registrar_instrucao: "registrou instrução", orquestrar: "acionou a orquestradora",
  reunioes_a_partir: "definiu a data das reuniões", grafico: "desenhou um gráfico", executores: "leu os executores",
  modelos_disponiveis: "leu os modelos", polimata: "consultou o Polímata", propor: "fez uma proposta",
  binary_plat: "usou a Binary plat", roteiro_video: "escreveu um roteiro (Opus)", screening: "leu o screening",
  sistema: "usou o sistema", codigo: "consultou o código (GitHub)",
};
const ACOES: Record<string, string> = {
  trocar_modelo_executor: "Trocar o modelo de um executor", treinar_executor: "Treinar executor na Forja (Polímata)",
  aplicar_pacote: "Aplicar pacote de conhecimento", criar_ia_polimata: "Criar IA no Polímata",
  instalar_preset_plat: "Instalar preset na Binary plat", agente_plat: "Rodar o agente da Binary plat",
  chamar_sistema: "Executar no sistema", mudar_codigo: "Mudar o código (abre tarefa e PR no GitHub)",
};
const SUGESTOES = [
  "Como está cada vertical e cada país? Mostra num gráfico onde a conversão é melhor e pior.",
  "Lista os executores, o modelo de cada um e o que poderia ser treinado no Polímata.",
  "Qual versão de mensagem converte mais em cada frente, e com que amostra?",
  "Propõe treinar o SDR da Fintech com os aprendizados dos estudos.",
  "O que a base da Binary plat sabe sobre objeções de preço? Guarda este anexo na base.",
  "Escreve um roteiro de Reels de 30s da Fintech com os números que funcionaram.",
];
const CORES = ["var(--mint)", "#7fb6ff", "#f2c94c", "#ef8a62", "#b28dff", "#5fd4c4", "#d9d9d9", "#ff7aa8"];

// ---------------------------------------------------------------- markdown mínimo (sem HTML cru)
function inline(t: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*|_[^_\s][^_]*_)/g;
  let last = 0, m: RegExpExecArray | null, k = 0;
  while ((m = re.exec(t))) {
    if (m.index > last) out.push(t.slice(last, m.index));
    const s = m[0];
    if (s.startsWith("**")) out.push(<strong key={k++}>{s.slice(2, -2)}</strong>);
    else if (s.startsWith("`")) out.push(<code key={k++}>{s.slice(1, -1)}</code>);
    else out.push(<em key={k++}>{s.slice(1, -1)}</em>);
    last = m.index + s.length;
  }
  if (last < t.length) out.push(t.slice(last));
  return out;
}

export function Md({ texto }: { texto: string }) {
  const linhas = texto.replace(/\r/g, "").split("\n");
  const blocos: ReactNode[] = [];
  let i = 0, k = 0;
  while (i < linhas.length) {
    const l = linhas[i];
    if (l.startsWith("```")) {
      const cod: string[] = [];
      for (i++; i < linhas.length && !linhas[i].startsWith("```"); i++) cod.push(linhas[i]);
      i++;
      blocos.push(<pre key={k++}><code>{cod.join("\n")}</code></pre>);
      continue;
    }
    const h = /^(#{1,4})\s+(.*)$/.exec(l);
    if (h) { const N = Math.min(h[1].length + 2, 6); const Tag = `h${N}` as "h3"; blocos.push(<Tag key={k++}>{inline(h[2])}</Tag>); i++; continue; }
    if (/^\s*\|.*\|\s*$/.test(l)) {
      const rows: string[][] = [];
      for (; i < linhas.length && /^\s*\|.*\|\s*$/.test(linhas[i]); i++) {
        if (/^\s*\|[\s:|-]+\|\s*$/.test(linhas[i])) continue;
        rows.push(linhas[i].trim().slice(1, -1).split("|").map((c) => c.trim()));
      }
      blocos.push(<div key={k++} className="tablewrap"><table><thead><tr>{rows[0].map((c, j) => <th key={j}>{inline(c)}</th>)}</tr></thead>
        <tbody>{rows.slice(1).map((r, a) => <tr key={a}>{r.map((c, j) => <td key={j}>{inline(c)}</td>)}</tr>)}</tbody></table></div>);
      continue;
    }
    if (/^\s*([-*•]|\d+[.)])\s+/.test(l)) {
      const ord = /^\s*\d/.test(l);
      const itens: string[] = [];
      for (; i < linhas.length && /^\s*([-*•]|\d+[.)])\s+/.test(linhas[i]); i++) itens.push(linhas[i].replace(/^\s*([-*•]|\d+[.)])\s+/, ""));
      const L = ord ? "ol" : "ul";
      blocos.push(<L key={k++}>{itens.map((t, j) => <li key={j}>{inline(t)}</li>)}</L>);
      continue;
    }
    if (!l.trim()) { i++; continue; }
    const par: string[] = [linhas[i++]];   // sempre avança: linha incompleta (texto ao vivo) não trava o laço
    for (; i < linhas.length && linhas[i].trim() && !/^(#{1,4}\s|```|\s*\||\s*([-*•]|\d+[.)])\s)/.test(linhas[i]); i++) par.push(linhas[i]);
    blocos.push(<p key={k++}>{par.map((p, j) => <Fragment key={j}>{j > 0 && <br />}{inline(p)}</Fragment>)}</p>);
  }
  return <div className="md">{blocos}</div>;
}

// ---------------------------------------------------------------- gráfico SVG
function Grafico({ a }: { a: Art }) {
  const series = a.series ?? [];
  const xs = [...new Set(series.flatMap((s) => s.pontos.map((p) => p.x)))];
  const max = Math.max(...series.flatMap((s) => s.pontos.map((p) => p.y)), 0) || 1;
  const W = 640, H = 240, L = 44, B = 34, T = 12, R = 10;
  const iw = W - L - R, ih = H - T - B;
  const y = (v: number) => T + ih - (v / max) * ih;
  const fmt = (v: number) => `${Number.isInteger(v) ? v : v.toFixed(1)}${a.unidade === "%" ? "%" : ""}`;
  const passo = xs.length > 12 ? Math.ceil(xs.length / 12) : 1;
  return (
    <figure className="iachart">
      <figcaption>{a.titulo}{a.unidade && a.unidade !== "%" ? <span className="muted"> · {a.unidade}</span> : null}</figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={a.titulo}>
        {[0, 0.5, 1].map((f) => <g key={f}><line x1={L} x2={W - R} y1={y(max * f)} y2={y(max * f)} className="grid" />
          <text x={L - 6} y={y(max * f) + 4} textAnchor="end">{fmt(max * f)}</text></g>)}
        {a.grafico === "linha"
          ? series.map((s, si) => {
            const pts = s.pontos.map((p) => [L + (xs.length > 1 ? (xs.indexOf(p.x) / (xs.length - 1)) * iw : iw / 2), y(p.y)] as const);
            return <g key={si}><polyline fill="none" stroke={CORES[si % 8]} strokeWidth={2.2} points={pts.map((p) => p.join(",")).join(" ")} />
              {pts.map((p, j) => <circle key={j} cx={p[0]} cy={p[1]} r={3} fill={CORES[si % 8]}><title>{`${s.nome} · ${s.pontos[j].x}: ${fmt(s.pontos[j].y)}`}</title></circle>)}</g>;
          })
          : xs.map((x, xi) => {
            const gw = iw / xs.length, bw = Math.max(3, (gw * 0.72) / series.length);
            return series.map((s, si) => {
              const p = s.pontos.find((q) => q.x === x);
              if (!p) return null;
              const bx = L + xi * gw + gw * 0.14 + si * bw;
              return <rect key={`${xi}-${si}`} x={bx} y={y(p.y)} width={bw - 2} height={T + ih - y(p.y)} rx={3} fill={CORES[si % 8]}>
                <title>{`${s.nome} · ${x}: ${fmt(p.y)}`}</title></rect>;
            });
          })}
        {xs.map((x, xi) => xi % passo ? null : <text key={x} x={a.grafico === "linha" ? L + (xs.length > 1 ? (xi / (xs.length - 1)) * iw : iw / 2) : L + (xi + 0.5) * (iw / xs.length)}
          y={H - 12} textAnchor="middle">{x.length > 12 ? x.slice(0, 11) + "…" : x}</text>)}
      </svg>
      {series.length > 1 && <div className="legend">{series.map((s, si) => <span key={si}><i style={{ background: CORES[si % 8] }} />{s.nome}</span>)}</div>}
    </figure>
  );
}

// ---------------------------------------------------------------- cartão de aprovação
function Roteiro({ a }: { a: Art }) {
  return (
    <div className="iacard iaroteiro">
      <div className="iacardtopo"><strong>{a.titulo}</strong><Badge v={`${a.formato ?? "vídeo"} · ${a.modelo ?? "opus"}`} kind="neutral" /></div>
      {a.gancho && <p><span className="eyebrow">gancho</span> {a.gancho}</p>}
      <ol>{(a.cenas ?? []).map((c, i) => (
        <li key={i}><span className="mono small">{c.segundos}s</span> {c.narracao}
          <div className="small muted">🎬 {c.visual}{c.texto_tela ? ` · na tela: “${c.texto_tela}”` : ""}</div></li>))}</ol>
      {a.cta && <p><span className="eyebrow">cta</span> {a.cta}</p>}
      {a.legenda && <details><summary>Legenda e hashtags</summary><p className="small">{a.legenda}</p>
        <p className="small muted">{(a.hashtags ?? []).map((h) => (h.startsWith("#") ? h : `#${h}`)).join(" ")}</p></details>}
      {!!a.checar?.length && <div className="notice small">Checar antes de publicar: {a.checar.join(" · ")}</div>}
    </div>
  );
}

function Artefato({ a, decidir, travado }: { a: Art; decidir: (id: string, d: "aprovar" | "recusar") => Promise<void>; travado?: boolean }) {
  if (a.tipo === "grafico") return <Grafico a={a} />;
  if (a.tipo === "roteiro") return <Roteiro a={a} />;
  return <Aprovacao a={a} decidir={decidir} travado={travado} />;
}

function Aprovacao({ a, decidir, travado }: { a: Art; decidir: (id: string, d: "aprovar" | "recusar") => Promise<void>; travado?: boolean }) {
  const [busy, setBusy] = useState(false);
  const kind = a.status === "aprovada" ? "ok" : a.status === "recusada" ? "muted" : a.status === "falhou" ? "bad" : "warn";
  return (
    <div className="iaaprov">
      <div className="row" style={{ justifyContent: "space-between", gap: 8 }}>
        <strong>{ACOES[a.acao ?? ""] ?? a.acao}</strong><Badge v={a.status ?? ""} kind={kind} />
      </div>
      {a.resumo && <div className="small" style={{ margin: "6px 0" }}>{a.resumo}</div>}
      <div className="small muted">{Object.entries(a.argumentos ?? {}).map(([k, v]) => `${k}: ${typeof v === "string" ? v : JSON.stringify(v)}`).join(" · ")}</div>
      {a.status === "pendente" && (
        <div className="row" style={{ gap: 8, marginTop: 10 }}>
          <button className="btn sm" disabled={busy || travado} onClick={async () => { setBusy(true); await decidir(a.id, "aprovar"); setBusy(false); }}>Aprovar</button>
          <button className="btn ghost sm" disabled={busy || travado} onClick={async () => { setBusy(true); await decidir(a.id, "recusar"); setBusy(false); }}>Recusar</button>
        </div>)}
      {a.status === "falhou" && <div className="small" style={{ color: "var(--bad, #e66)", marginTop: 6 }}>{a.erro}</div>}
      {a.status === "aprovada" && a.resultado != null && <div className="small muted" style={{ marginTop: 6 }}>Feito · {
        typeof a.resultado === "object" ? Object.entries(a.resultado as Record<string, unknown>).filter(([, v]) => v != null && !(Array.isArray(v) && !v.length))
          .map(([k, v]) => `${k.replace(/_/g, " ")}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`).join(" · ").slice(0, 400) : String(a.resultado)}</div>}
    </div>
  );
}

// ---------------------------------------------------------------- página
export default function IAGeral() {
  const { slug } = useWs();
  const q = useApi<Lista>(`/w/${slug}/ia-geral`);
  const [cid, setCid] = useState<string | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [acoes, setAcoes] = useState<Acao[]>([]);
  const [arts, setArts] = useState<Art[]>([]);
  const [texto, setTexto] = useState("");
  const [arquivos, setArquivos] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);
  const [seg, setSeg] = useState(0);
  const [vivo, setVivo] = useState<{ texto: string; acoes: Acao[]; arts: Art[]; usando: boolean } | null>(null);
  const [lado, setLado] = useState(false);
  const [err, setErr] = useState<ApiError | null>(null);
  const fim = useRef<HTMLDivElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const taRef = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { fim.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [msgs, busy, arts.length, vivo?.texto.length, vivo?.arts.length]);
  useEffect(() => { if (!busy) return; setSeg(0); const t = setInterval(() => setSeg((s) => s + 1), 1000); return () => clearInterval(t); }, [busy]);
  useEffect(() => { const t = taRef.current; if (t) { t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 220) + "px"; } }, [texto]);

  function nova() { setCid(null); setMsgs([]); setAcoes([]); setArts([]); setErr(null); setLado(false); }
  async function abrir(id: string) {
    setErr(null); setLado(false);
    try {
      const d = await api<{ mensagens: Msg[]; acoes: Acao[]; artefatos: Art[] }>(`/w/${slug}/ia-geral/${id}`);
      setCid(id); setMsgs(d.mensagens); setAcoes(d.acoes); setArts(d.artefatos ?? []);
    } catch (e) { setErr(e as ApiError); }
  }
  async function enviar(t?: string) {
    const m = (t ?? texto).trim();
    if (!m || busy) return;
    const turno = Math.max(0, ...msgs.map((x) => x.turno)) + 1;
    const anexos = arquivos;
    setErr(null); setBusy(true); setTexto(""); setArquivos([]);
    setMsgs((x) => [...x, { de: "user", texto: m, turno, anexos: anexos.map((f) => f.name) }]);
    type R = { id: string; resposta: string; acoes: Acao[]; artefatos: Art[]; turno: number };
    let final: R | null = null;
    setVivo({ texto: "", acoes: [], arts: [], usando: false });
    try {
      await stream(`/w/${slug}/ia-geral/stream`, { mensagem: m, ...(cid ? { conversa_id: cid } : {}), arquivos: anexos }, (ev) => {
        if (ev.t === "texto") setVivo((v) => v && { ...v, texto: v.texto + ev.d, usando: false });
        else if (ev.t === "etapa") setVivo((v) => v && { ...v, texto: v.texto && !v.texto.endsWith("\n\n") ? v.texto + "\n\n" : v.texto });
        else if (ev.t === "ferramenta") setVivo((v) => v && { ...v, acoes: [...v.acoes, ev], usando: true });
        else if (ev.t === "artefato") setVivo((v) => v && { ...v, arts: [...v.arts, ev.a] });
        else if (ev.t === "erro") throw new ApiError(ev.status ?? 500, ev.detalhe ?? "erro");
        else if (ev.t === "fim") final = ev as R;
      });
      const d = final as R | null;
      if (!d) throw new ApiError(0, "A conexão caiu antes do fim. Abra a conversa na lista para ver se ela terminou.");
      setCid(d.id);
      setMsgs((x) => [...x, { de: "assistant", texto: d.resposta || "(sem texto)", turno: d.turno }]);
      setAcoes((x) => [...x, ...d.acoes]);
      setArts((x) => [...x, ...d.artefatos]);
    } catch (e) {
      setErr(e as ApiError); setMsgs((x) => x.slice(0, -1)); setTexto(m); setArquivos(anexos);
    } finally { setBusy(false); setVivo(null); q.reload(); }
  }
  async function decidir(id: string, decisao: "aprovar" | "recusar") {
    if (!cid) return;
    try {
      const d = await api<{ artefato: Art }>(`/w/${slug}/ia-geral/${cid}/aprovacoes/${id}`, { method: "POST", body: { decisao } });
      setArts((x) => x.map((a) => (a.id === id ? { ...a, ...d.artefato } : a)));
    } catch (e) { setErr(e as ApiError); }
  }

  const pendentes = arts.filter((a) => a.tipo === "aprovacao" && a.status === "pendente").length;
  return (
    <div className={`iageral${lado ? " lado" : ""}`}>
      <aside className="ialista">
        <button className="btn sm" style={{ width: "100%" }} onClick={nova}>+ Nova conversa</button>
        <div className="eyebrow" style={{ marginTop: 18 }}>Conversas</div>
        {(q.data?.conversas ?? []).map((c) => (
          <button key={c.id} className="iaconv" aria-current={c.id === cid} onClick={() => abrir(c.id)}>{c.titulo.slice(0, 70)}</button>
        ))}
        {!q.data?.conversas?.length && <div className="small muted">nenhuma ainda</div>}
      </aside>
      <section className="iamain">
        <header className="iatopo">
          <button className="btn ghost sm iamenu" onClick={() => setLado(!lado)} aria-label="Conversas">☰</button>
          <div><div className="eyebrow" style={{ marginBottom: 2 }}>IA Geral · {q.data?.modelo ?? "Claude"}</div>
            <div className="small muted">comanda verticais, executores, metas, Polímata e conhecimento; ações de risco viram aprovação</div></div>
          {pendentes > 0 && <Badge v={`${pendentes} aguardando você`} kind="warn" />}
        </header>
        {q.data && !q.data.configurada && <div className="notice">Falta a chave do modelo no cofre ({q.data.modelo.startsWith("claude") ? "Anthropic" : "Binary plat"}) — Integrações › Cofre do servidor.</div>}
        <div className="iafeed">
          {!msgs.length && (
            <div className="iavazio">
              <h2>O que fazemos hoje?</h2>
              <div className="iasug">{SUGESTOES.map((s) => <button key={s} onClick={() => enviar(s)}>{s}</button>)}</div>
            </div>
          )}
          {msgs.map((m, i) => {
            const fimTurno = m.de === "assistant" && (i === msgs.length - 1 || msgs[i + 1].turno !== m.turno);
            const usadas = acoes.filter((a) => a.turno === m.turno);
            return (
              <div key={i} className={`iamsg ${m.de === "user" ? "eu" : "ia"}`}>
                {m.de === "user"
                  ? <div className="bolha">{m.anexos?.length ? <div className="iaanexos">{m.anexos.map((n) => <span key={n}>📎 {n}</span>)}</div> : null}<div style={{ whiteSpace: "pre-wrap" }}>{m.texto}</div></div>
                  : <>
                    {fimTurno && usadas.length > 0 && (
                      <details className="iatools"><summary>Usou {usadas.length} ferramenta{usadas.length > 1 ? "s" : ""}{usadas.some((a) => !a.ok) ? " · algumas recusadas" : ""}</summary>
                        <ul>{usadas.map((a, j) => <li key={j} className={a.ok ? "" : "bad"}>{NOMES[a.ferramenta] ?? a.ferramenta}{a.ok ? "" : ` — recusado: ${a.erro}`}</li>)}</ul></details>)}
                    <Md texto={m.texto} />
                    {fimTurno && arts.filter((a) => a.turno === m.turno).map((a) => <Artefato key={a.id} a={a} decidir={decidir} />)}
                  </>}
              </div>
            );
          })}
          {busy && vivo && (
            <div className="iamsg ia" aria-live="polite">
              {vivo.acoes.length > 0 && <div className="iatools ao-vivo">{vivo.acoes.map((a, j) => <span key={j} className={a.ok ? "" : "bad"}>⚙ {NOMES[a.ferramenta] ?? a.ferramenta}{a.ok ? "" : " (recusado)"}</span>)}</div>}
              {vivo.texto && <div className="iacursor"><Md texto={vivo.texto} /></div>}
              {vivo.arts.map((a) => <Artefato key={a.id} a={a} decidir={decidir} travado />)}
              {(!vivo.texto || vivo.usando) && <div className="iapensando"><i /><i /><i /> {vivo.usando ? "usando as ferramentas" : "pensando"} · {seg}s</div>}
            </div>)}
          {err && <ErrorBox e={err} />}
          <div ref={fim} />
        </div>
        <div className="iacompor">
          {arquivos.length > 0 && <div className="iaanexos">{arquivos.map((f, j) => <span key={j}>📎 {f.name}
            <button aria-label={`remover ${f.name}`} onClick={() => setArquivos(arquivos.filter((_, x) => x !== j))}>×</button></span>)}</div>}
          <div className="iacaixa">
            <button className="btn ghost sm" title="Anexar arquivos (PDF, planilha, CSV, JSON, imagem, zip)" aria-label="Anexar" onClick={() => fileRef.current?.click()}>📎</button>
            <input ref={fileRef} type="file" multiple hidden accept=".pdf,.png,.jpg,.jpeg,.webp,.gif,.xlsx,.xlsm,.csv,.tsv,.txt,.md,.json,.jsonl,.zip,.yaml,.yml,.log"
              onChange={(e) => { setArquivos([...arquivos, ...Array.from(e.target.files ?? [])].slice(0, 8)); e.target.value = ""; }} />
            <textarea ref={taRef} rows={1} value={texto} placeholder="Peça qualquer coisa ao sistema…  (Enter envia, Shift+Enter quebra linha)"
              onChange={(e) => setTexto(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); enviar(); } }} />
            <button className="btn sm" disabled={busy || !texto.trim()} onClick={() => enviar()}>Enviar</button>
          </div>
          <div className="small muted" style={{ textAlign: "center", marginTop: 6 }}>Ligar envio real e soltar pausa continuam sendo na tela. Propostas só valem depois do seu Aprovar.</div>
        </div>
      </section>
    </div>
  );
}
