import { useState } from "react";
import { api, ApiError } from "../api";
import { useWs } from "../App";
import { useI18n } from "../i18n";
import { Async, Badge, ErrorBox, Page, useApi } from "../ui";

type Tarefa = { id: string; tipo: string; executor: string; quantidade: number | null; agenda: { dias: string; horarios?: string[]; intervalo_min?: number; janela?: string }; params: Record<string, any>; ativa: boolean };
type Plano = { id: string; atuacao: string; versao: number; status: string; tarefas: Tarefa[]; racional: string; autor: string; autor_tipo: string; decidido_por: string | null; motivo_decisao: string | null; criado_em: string };
type Cred = { nome: string; onde: string; uso?: string; configurada?: boolean };
type Atuacao = { id: string; nome: string; fuso: string; repos: string[]; ferramentas: string[]; credenciais: Cred[]; tetos: Record<string, number>; modo: string;
  plano: Plano | null; propostas: number; ultima_execucao: { tarefa: string; status: string; em: string } | null; metas_fora: number; metas_ok: number; metas_sem_dado: number };
type Visao = { modo: string; config: { autonomia_claude: string; reunioes_a_partir?: string }; heartbeat_ligado: boolean; tick_s: number; instancias: { instancia: string; ultimo: string; vivo: boolean; ticks: number }[];
  tipos: Record<string, { executor: string; risco: string; descricao: string }>; atuacoes: Atuacao[]; outbox: Record<string, number>; binary_plat: { url: string; modelo: string; chave_configurada: boolean } };
type Meta = { id: string; metrica: string; periodo: string; alvo: number; direcao: string; unidade: string; ativo: boolean; origem: string; valor: number | null; dia: string | null; fonte: string | null; status: string };
type Acao = { id: string; atuacao: string; tipo: string; risco: string; destino_ref: string | null; conteudo: Record<string, any>; resultado?: Record<string, any>; status: string; decidido_por: string | null; motivo: string | null; expira_em: string | null; criado_em: string };

const KIND: Record<string, string> = { ok: "ok", fora: "bad", sem_dado: "muted", inativa: "muted", executada: "ok", simulada: "tracked", falhou: "bad", pulada: "muted",
  aguardando_opus: "warn", aguardando_legado: "warn", ativo: "ok", proposto: "warn", rejeitado: "bad", substituido: "muted", on: "ok", dry_run: "warn", off: "muted",
  aguardando_aprovacao: "warn", aprovado: "tracked", enviado: "ok", em_envio: "tracked", expirado: "muted" };
const EXEC: Record<string, string> = { binary_plat: "Binary plat", plataforma: "plataforma", legado: "agente legado", opus: "Claude Opus" };
const quando = (s?: string | null) => (s ? new Date(s).toLocaleString() : "—");
const agenda = (a: Tarefa["agenda"]) => `${a.dias === "1-5" ? "seg–sex" : a.dias === "1-7" ? "todo dia" : `dias ${a.dias}`} ${a.horarios ? a.horarios.join(", ") : `a cada ${a.intervalo_min} min, ${a.janela}`}`;

export default function Executor() {
  const { slug } = useWs();
  const { t } = useI18n();
  const q = useApi<Visao>(`/w/${slug}/executor`);
  const [aba, setAba] = useState<"atuacoes" | "metas" | "planos" | "outbox" | "execucoes" | "aprendizados" | "agentes">("atuacoes");
  const [sel, setSel] = useState<string>("");
  return (
    <Page k="executor" title={t("executor")} art={null} top={q.data && <Topo v={q.data} />}>
      <Async q={q}>
        {(v) => (
          <>
            <div className="row tabs" role="tablist">
              {([["atuacoes", `Atuações (${v.atuacoes.length})`], ["metas", "Metas"], ["planos", `Planos${v.atuacoes.some((a) => a.propostas) ? " •" : ""}`],
                 ["outbox", `Aprovação (${v.outbox.aguardando_aprovacao ?? 0})`], ["execucoes", "Execuções"], ["aprendizados", "Aprendizado"], ["agentes", "Claude e agentes"]] as const).map(([k, l]) => (
                <button key={k} role="tab" aria-selected={aba === k} className={`btn sm ${aba === k ? "" : "ghost"}`} onClick={() => setAba(k)}>{l}</button>
              ))}
              <select aria-label="Atuação" value={sel} onChange={(e) => setSel(e.target.value)}>
                <option value="">Todas as atuações</option>{v.atuacoes.map((a) => <option key={a.id} value={a.id}>{a.nome}</option>)}
              </select>
            </div>
            {aba === "atuacoes" && <Atuacoes v={v} sel={sel} abrir={(id) => { setSel(id); setAba("planos"); }} />}
            {aba === "metas" && <Metas v={v} sel={sel} />}
            {aba === "planos" && <Planos v={v} sel={sel} mudou={q.reload} />}
            {aba === "outbox" && <Outbox sel={sel} mudou={q.reload} />}
            {aba === "execucoes" && <Execucoes v={v} sel={sel} />}
            {aba === "aprendizados" && <Aprendizados v={v} sel={sel} />}
            {aba === "agentes" && <Agentes v={v} mudou={q.reload} />}
          </>
        )}
      </Async>
    </Page>
  );
}

function Topo({ v }: { v: Visao }) {
  const vivo = v.instancias.some((i) => i.vivo);
  return (
    <div className="grid" style={{ marginBottom: 16 }}>
      <div className="card tight"><div className="eyebrow">Executor</div><strong><Badge v={v.modo} kind={KIND[v.modo]} /></strong>
        <div className="small muted">mude em Integrações → executor (off / dry_run / on); kill switch por atuação: integração <code>exec:&lt;id&gt;</code></div></div>
      <div className="card tight"><div className="eyebrow">Heartbeat</div><strong>{!v.heartbeat_ligado ? <Badge v="desligado" kind="muted" /> : vivo ? <Badge v="batendo" kind="ok" /> : <Badge v="parado" kind="bad" />}</strong>
        <div className="small muted">a cada {v.tick_s} s · {v.instancias.length} instância(s){v.instancias[0] ? ` · último ${quando(v.instancias[0].ultimo)}` : ""}</div></div>
      <div className="card tight"><div className="eyebrow">Binary plat</div><strong>{v.binary_plat.modelo}</strong>
        <div className="small muted">{v.binary_plat.chave_configurada ? "chave no cofre" : "sem chave (BX_BINARY_PLAT_KEY): só dry_run"}</div></div>
      <div className="card tight"><div className="eyebrow">Sessão Claude</div><strong>{v.config.autonomia_claude === "aplicar" ? "aplica dentro dos tetos" : "propõe; humano aprova"}</strong>
        <div className="small muted">vídeo: só Opus</div></div>
      <div className="card tight"><div className="eyebrow">Reuniões</div>
        <strong>{v.config.reunioes_a_partir && new Date() < new Date(v.config.reunioes_a_partir + "T00:00:00-03:00")
          ? `a partir de ${v.config.reunioes_a_partir.split("-").reverse().join("/")}` : "agenda livre"}</strong>
        <div className="small muted">o atendimento segue normal</div></div>
    </div>
  );
}

function Atuacoes({ v, sel, abrir }: { v: Visao; sel: string; abrir: (id: string) => void }) {
  return (
    <div className="grid">
      {v.atuacoes.filter((a) => !sel || a.id === sel).map((a) => (
        <article key={a.id} className="card">
          <div className="row" style={{ justifyContent: "space-between", gap: 8 }}>
            <div><div className="eyebrow">{a.repos.join(" · ")}</div><h3 style={{ margin: "4px 0" }}>{a.nome}</h3></div>
            <Badge v={a.modo} kind={KIND[a.modo]} />
          </div>
          <div className="small">Metas: <Badge v={`${a.metas_ok} ok`} kind="ok" /> <Badge v={`${a.metas_fora} fora`} kind={a.metas_fora ? "bad" : "muted"} /> <Badge v={`${a.metas_sem_dado} sem dado`} kind="muted" /></div>
          <div className="small">Plano v{a.plano?.versao ?? "—"} ({a.plano?.autor_tipo}) · {a.plano?.tarefas.length ?? 0} tarefas{a.propostas ? <> · <Badge v={`${a.propostas} proposta(s)`} kind="warn" /></> : null}</div>
          <div className="small muted">Última execução: {a.ultima_execucao ? `${a.ultima_execucao.tarefa} · ${a.ultima_execucao.status} · ${quando(a.ultima_execucao.em)}` : "nenhuma"}</div>
          <details className="small"><summary>Ferramentas e credenciais</summary>
            <ul>{a.ferramentas.map((f) => <li key={f}>{f}</li>)}</ul>
            <div>{a.credenciais.map((c) => <Badge key={c.nome} v={`${c.nome} · ${c.onde}${c.onde === "plataforma" ? (c.configurada ? " ✓" : " ✗") : ""}`} kind={c.onde === "plataforma" ? (c.configurada ? "ok" : "bad") : "muted"} />)}</div>
            <div className="muted">Credencial "legado" fica no cofre do agente de origem; "plataforma" no cofre deste servidor. Nunca na env pública.</div>
          </details>
          <button className="link small" onClick={() => abrir(a.id)}>Ver plano e tarefas</button>
        </article>
      ))}
    </div>
  );
}

function Metas({ v, sel }: { v: Visao; sel: string }) {
  const { slug, can } = useWs();
  const q = useApi<Record<string, Meta[]>>(`/w/${slug}/executor/metas${sel ? `?atuacao=${sel}` : ""}`);
  const [nova, setNova] = useState({ atuacao: sel || v.atuacoes[0]?.id || "", metrica: "", alvo: "", direcao: "min", periodo: "dia", unidade: "" });
  const [err, setErr] = useState<ApiError | null>(null);
  const escreve = can("executor.write");
  async function salvar(body: Record<string, unknown>) {
    setErr(null);
    try { await api(`/w/${slug}/executor/metas`, { method: "POST", body }); q.reload(); } catch (e) { setErr(e as ApiError); }
  }
  async function remover(id: string) {
    if (!window.confirm("Remover esta meta?")) return;
    try { await api(`/w/${slug}/executor/metas/${id}`, { method: "DELETE" }); q.reload(); } catch (e) { setErr(e as ApiError); }
  }
  const nome = (id: string) => v.atuacoes.find((a) => a.id === id)?.nome ?? id;
  return (
    <>
      {err && <ErrorBox e={err} />}
      <Async q={q}>
        {(d) => (
          <div className="tablewrap"><table>
            <thead><tr><th>Atuação</th><th>Métrica</th><th>Meta</th><th>Realizado</th><th>Status</th><th>Origem</th>{escreve && <th></th>}</tr></thead>
            <tbody>{Object.entries(d).flatMap(([at, ms]) => ms.map((m) => (
              <tr key={m.id}>
                <td className="small">{nome(at)}</td>
                <td>{m.metrica}<div className="small muted">por {m.periodo}</div></td>
                <td>{escreve ? (
                  <span className="row" style={{ gap: 4 }}>{m.direcao === "min" ? "≥" : "≤"}
                    <input aria-label={`alvo ${m.metrica}`} style={{ width: 90 }} type="number" step="any" defaultValue={m.alvo}
                      onBlur={(e) => Number(e.target.value) !== m.alvo && salvar({ atuacao: at, metrica: m.metrica, periodo: m.periodo, alvo: Number(e.target.value), direcao: m.direcao, unidade: m.unidade, ativo: m.ativo })} /> {m.unidade}</span>
                ) : `${m.direcao === "min" ? "≥" : "≤"} ${m.alvo} ${m.unidade}`}</td>
                <td>{m.valor ?? "—"}<div className="small muted">{m.dia ?? ""} {m.fonte ?? ""}</div></td>
                <td><Badge v={m.status.replace("_", " ")} kind={KIND[m.status]} /></td>
                <td className="small muted">{m.origem}</td>
                {escreve && <td><button className="btn sm ghost" onClick={() => salvar({ atuacao: at, metrica: m.metrica, periodo: m.periodo, alvo: m.alvo, direcao: m.direcao, unidade: m.unidade, ativo: !m.ativo })}>{m.ativo ? "Desativar" : "Ativar"}</button>
                  <button className="btn sm ghost" onClick={() => remover(m.id)}>Remover</button></td>}
              </tr>)))}</tbody>
          </table></div>
        )}
      </Async>
      {escreve && (
        <div className="card" style={{ marginTop: 12 }}>
          <h3>Nova meta</h3>
          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            <select aria-label="Atuação" value={nova.atuacao} onChange={(e) => setNova({ ...nova, atuacao: e.target.value })}>{v.atuacoes.map((a) => <option key={a.id} value={a.id}>{a.nome}</option>)}</select>
            <input placeholder="métrica (ex.: reunioes)" value={nova.metrica} onChange={(e) => setNova({ ...nova, metrica: e.target.value })} />
            <select aria-label="Direção" value={nova.direcao} onChange={(e) => setNova({ ...nova, direcao: e.target.value })}><option value="min">no mínimo</option><option value="max">no máximo</option></select>
            <input placeholder="alvo" type="number" step="any" style={{ width: 90 }} value={nova.alvo} onChange={(e) => setNova({ ...nova, alvo: e.target.value })} />
            <select aria-label="Período" value={nova.periodo} onChange={(e) => setNova({ ...nova, periodo: e.target.value })}><option value="dia">por dia</option><option value="semana">por semana</option><option value="mes">por mês</option></select>
            <input placeholder="unidade" style={{ width: 80 }} value={nova.unidade} onChange={(e) => setNova({ ...nova, unidade: e.target.value })} />
            <button className="btn sm" disabled={!nova.metrica || nova.alvo === ""} onClick={() => salvar({ ...nova, alvo: Number(nova.alvo) }).then(() => setNova({ ...nova, metrica: "", alvo: "" }))}>Adicionar</button>
          </div>
          <div className="small muted">Métricas que o executor já mede: esperando_resposta, primeira_resposta_min, disparos, lidos, taxa_falha, taxa_resposta_humana, taxa_optout, taxa_reclamacao, ligacoes_feitas, ligacoes_bloqueadas. Outras chegam pelo relato do agente (POST /executor/leituras).</div>
        </div>
      )}
    </>
  );
}

function TabelaTarefas({ tarefas, v }: { tarefas: Tarefa[]; v: Visao }) {
  return (
    <div className="tablewrap"><table>
      <thead><tr><th>Tarefa</th><th>Executor</th><th>Quantidade</th><th>Agenda</th><th>Regras</th></tr></thead>
      <tbody>{tarefas.map((t) => (
        <tr key={t.id}>
          <td><strong>{t.id}</strong> <span className="small muted">{t.tipo}</span><div className="small muted">{v.tipos[t.tipo]?.descricao}</div></td>
          <td><Badge v={EXEC[t.executor] ?? t.executor} kind={t.executor === "opus" ? "warn" : t.executor === "legado" ? "muted" : "tracked"} /> <Badge v={v.tipos[t.tipo]?.risco ?? ""} kind="muted" /></td>
          <td>{t.quantidade ?? "—"}</td>
          <td className="small">{agenda(t.agenda)}</td>
          <td className="small">{Object.entries(t.params || {}).map(([k, val]) => <div key={k}>{k}: {typeof val === "object" ? JSON.stringify(val) : String(val)}</div>)}</td>
        </tr>
      ))}</tbody>
    </table></div>
  );
}

function Planos({ v, sel, mudou }: { v: Visao; sel: string; mudou: () => void }) {
  const { slug, can } = useWs();
  const q = useApi<{ itens: Plano[] }>(`/w/${slug}/executor/planos${sel ? `?atuacao=${sel}` : ""}`);
  const [motivo, setMotivo] = useState("");
  const [err, setErr] = useState<ApiError | null>(null);
  async function decidir(id: string, aprovar: boolean) {
    setErr(null);
    try { await api(`/w/${slug}/executor/planos/${id}/decisao`, { method: "POST", body: { aprovar, motivo: motivo || null } }); setMotivo(""); q.reload(); mudou(); }
    catch (e) { setErr(e as ApiError); }
  }
  return (
    <>
      {err && <ErrorBox e={err} />}
      <Async q={q}>
        {(d) => {
          const props = d.itens.filter((p) => p.status === "proposto");
          const ativos = d.itens.filter((p) => p.status === "ativo");
          return (
            <>
              {props.map((p) => {
                const atual = ativos.find((a) => a.atuacao === p.atuacao);
                return (
                  <article key={p.id} className="card" style={{ marginBottom: 12, outline: "2px solid var(--warn, #e9b949)" }}>
                    <div className="eyebrow">Proposta · {v.atuacoes.find((a) => a.id === p.atuacao)?.nome} · v{p.versao} de {p.autor} ({p.autor_tipo})</div>
                    <p style={{ whiteSpace: "pre-wrap" }}>{p.racional}</p>
                    <Diff antes={atual?.tarefas ?? []} depois={p.tarefas} />
                    <TabelaTarefas tarefas={p.tarefas} v={v} />
                    {can("executor.approve") && (
                      <div className="row" style={{ gap: 8, marginTop: 8 }}>
                        <button className="btn sm" onClick={() => decidir(p.id, true)}>Aprovar e ativar</button>
                        <input placeholder="Motivo (obrigatório para rejeitar)" value={motivo} onChange={(e) => setMotivo(e.target.value)} />
                        <button className="btn sm ghost" disabled={!motivo} onClick={() => decidir(p.id, false)}>Rejeitar</button>
                      </div>
                    )}
                  </article>
                );
              })}
              {ativos.map((p) => (
                <article key={p.id} className="card" style={{ marginBottom: 12 }}>
                  <div className="eyebrow">Plano ativo · v{p.versao} · {p.autor_tipo} · {p.decidido_por ?? ""}</div>
                  <h3 style={{ margin: "4px 0" }}>{v.atuacoes.find((a) => a.id === p.atuacao)?.nome}</h3>
                  <p className="small muted">{p.racional}</p>
                  <TabelaTarefas tarefas={p.tarefas} v={v} />
                  <div className="small muted">Tetos: {Object.entries(v.atuacoes.find((a) => a.id === p.atuacao)?.tetos ?? {}).map(([k, n]) => `${k} ≤ ${n}`).join(" · ")}</div>
                  <Rodar atuacao={p.atuacao} tarefas={p.tarefas} />
                </article>
              ))}
              <details className="small"><summary>Histórico de versões</summary>
                <ul>{d.itens.filter((p) => !["ativo", "proposto"].includes(p.status)).map((p) => (
                  <li key={p.id}>{p.atuacao} v{p.versao} <Badge v={p.status} kind={KIND[p.status]} /> {p.autor} {p.motivo_decisao ? `· ${p.motivo_decisao}` : ""}</li>))}</ul>
              </details>
            </>
          );
        }}
      </Async>
    </>
  );
}

function Diff({ antes, depois }: { antes: Tarefa[]; depois: Tarefa[] }) {
  const linhas: string[] = [];
  const a = new Map(antes.map((t) => [t.id, t]));
  for (const t of depois) {
    const o = a.get(t.id);
    if (!o) linhas.push(`+ nova: ${t.id} (${t.tipo}, ${t.quantidade ?? "—"}, ${agenda(t.agenda)})`);
    else {
      if (o.quantidade !== t.quantidade) linhas.push(`~ ${t.id}: quantidade ${o.quantidade ?? "—"} → ${t.quantidade ?? "—"}`);
      if (JSON.stringify(o.agenda) !== JSON.stringify(t.agenda)) linhas.push(`~ ${t.id}: ${agenda(o.agenda)} → ${agenda(t.agenda)}`);
      if (JSON.stringify(o.params) !== JSON.stringify(t.params)) linhas.push(`~ ${t.id}: parâmetros mudaram`);
      if (o.ativa !== t.ativa) linhas.push(`~ ${t.id}: ${t.ativa ? "ativada" : "desativada"}`);
    }
    a.delete(t.id);
  }
  for (const id of a.keys()) linhas.push(`− removida: ${id}`);
  return <pre className="card tight small" style={{ whiteSpace: "pre-wrap" }}>{linhas.length ? linhas.join("\n") : "Sem mudança nas tarefas."}</pre>;
}

function Rodar({ atuacao, tarefas }: { atuacao: string; tarefas: Tarefa[] }) {
  const { slug, can } = useWs();
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  if (!can("executor.write")) return null;
  async function rodar(tarefa: string) {
    setErr(null); setMsg(`${tarefa}: rodando. A primeira resposta da IA pode levar alguns minutos.`);
    try { const r = await api<{ status: string; resultado: unknown }>(`/w/${slug}/executor/rodar`, { method: "POST", body: { atuacao, tarefa } }); setMsg(`${tarefa}: ${r.status} · ${JSON.stringify(r.resultado).slice(0, 300)}`); }
    catch (e) {
      const st = (e as ApiError).status;
      if (st === 502 || st === 504 || st === 524) setMsg(`${tarefa}: continua rodando no servidor. O resultado aparece na fila de aprovação em alguns minutos.`);
      else { setMsg(null); setErr(e as ApiError); }
    }
  }
  return (
    <div className="small" style={{ marginTop: 8 }}>
      Rodar agora: {tarefas.map((t) => <button key={t.id} className="btn sm ghost" onClick={() => rodar(t.id)}>{t.id}</button>)}
      {msg && <div className="notice">{msg}</div>}{err && <ErrorBox e={err} />}
    </div>
  );
}

type EnvioV = { ligado: boolean; desde: string | null; pausado: string | null; falta: string[]; aprovados_na_fila: number };

function Envio() {
  const { slug, can } = useWs();
  const q = useApi<EnvioV>(`/w/${slug}/executor/envio`);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiError | null>(null);
  async function mudar(ligar: boolean) {
    if (ligar && !window.confirm("Ligar o envio? A partir de agora, cada mensagem, nota ou ligação que você aprovar sai de verdade no Chatwoot.")) return;
    setBusy(true); setErr(null);
    try { await api(`/w/${slug}/executor/envio`, { method: "POST", body: { ligar, confirmo: true } }); q.reload(); }
    catch (e) { setErr(e as ApiError); } finally { setBusy(false); }
  }
  return (
    <Async q={q}>{(v) => (
      <section className="card tight" style={{ marginBottom: 12 }} data-testid="envio">
        <div className="row" style={{ justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
          <div><strong>Envio pelo Chatwoot: {v.pausado ? "pausado" : v.ligado ? "ligado" : "desligado"}</strong>
            <div className="small muted">{v.pausado ? `Parou sozinho: ${v.pausado}. Veja os itens com falha e ligue de novo.`
              : v.ligado ? "O que você aprovar sai das 8h às 21h. Antes de mandar, o sistema confere se a conversa mudou e se a pessoa pediu para sair."
              : "Hoje, aprovar não envia nada. Ligue para o que você aprovar sair de verdade. O que foi aprovado antes de ligar não sai."}</div>
            {v.falta.length > 0 && <div className="small" role="alert">Ainda não sai nada porque {v.falta.join("; ")}.</div>}</div>
          {can("executor.approve") && (v.ligado && !v.pausado
            ? <button className="btn sm ghost" disabled={busy} onClick={() => mudar(false)}>Desligar envio</button>
            : <button className="btn sm" disabled={busy} onClick={() => mudar(true)}>Ligar envio</button>)}
        </div>
        {err && <ErrorBox e={err} />}
      </section>)}
    </Async>
  );
}

function Outbox({ sel, mudou }: { sel: string; mudou: () => void }) {
  const { slug, can } = useWs();
  const [status, setStatus] = useState("aguardando_aprovacao");
  const q = useApi<{ itens: Acao[] }>(`/w/${slug}/executor/outbox?status=${status}${sel ? `&atuacao=${sel}` : ""}`);
  const [edit, setEdit] = useState<Record<string, string>>({});
  const [mot, setMot] = useState<Record<string, string>>({});
  const [err, setErr] = useState<ApiError | null>(null);
  async function decidir(x: Acao, aprovar: boolean) {
    setErr(null);
    try {
      await api(`/w/${slug}/executor/outbox/${x.id}/decisao`, { method: "POST", body: { aprovar, motivo: mot[x.id] || null, texto: edit[x.id] && edit[x.id] !== x.conteudo.texto ? edit[x.id] : null } });
      q.reload(); mudou();
    } catch (e) { setErr(e as ApiError); }
  }
  return (
    <>
      <Envio />
      <div className="row" style={{ gap: 8, marginBottom: 8 }}>
        <select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>
          {["aguardando_aprovacao", "aprovado", "em_envio", "enviado", "rejeitado", "falhou", "expirado"].map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}
        </select>
        <span className="small muted">Com o envio ligado, o que você aprovar sai em até alguns minutos. Rejeição exige motivo e vira aprendizado.</span>
      </div>
      {err && <ErrorBox e={err} />}
      <Async q={q} isEmpty={(d) => !d.itens.length}>
        {(d) => (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {d.itens.map((x) => (
              <article key={x.id} className="card tight">
                <div className="row" style={{ justifyContent: "space-between", gap: 8 }}>
                  <div className="eyebrow">{x.atuacao} · {x.tipo} · {x.risco} · {x.destino_ref}</div>
                  <Badge v={x.status.replace("_", " ")} kind={KIND[x.status]} />
                </div>
                {x.tipo === "email" && <div className="small"><strong>{x.conteudo.empresa}</strong> · assunto: {x.conteudo.assunto}</div>}
                {x.conteudo.aviso && x.status === "aguardando_aprovacao" && <div className="small"><Badge v={x.conteudo.aviso} kind="warn" /></div>}
                {x.resultado?.erro && <div className="small" role="alert">{x.status === "falhou" ? "Não saiu: " : ""}{x.resultado.erro}</div>}
                {(x.tipo === "mensagem" || x.tipo === "email" || x.tipo === "nota") && <>
                  {x.tipo === "nota" && <div className="small muted">Nota interna, o cliente não vê.</div>}
                  {x.conteudo.ultima_do_contato && <div className="small muted">Contato ({x.conteudo.contato || "—"}): “{x.conteudo.ultima_do_contato}”</div>}
                  {x.status === "aguardando_aprovacao" && can("executor.approve")
                    ? <textarea aria-label="Texto" rows={3} style={{ width: "100%" }} value={edit[x.id] ?? x.conteudo.texto} onChange={(e) => setEdit({ ...edit, [x.id]: e.target.value })} />
                    : <div style={{ whiteSpace: "pre-wrap" }}>{x.conteudo.texto}</div>}
                </>}
                {x.tipo === "ligacao" && <div className="small">Ligar para {x.conteudo.contato || x.destino_ref} · {x.conteudo.motivo} · tentativa {x.conteudo.tentativa} · perfil {x.conteudo.perfil}</div>}
                {x.tipo === "post" && <div className="small"><strong>{x.conteudo.marca}: {x.conteudo.tema}</strong><div>{x.conteudo.gancho}</div><div style={{ whiteSpace: "pre-wrap" }}>{x.conteudo.legenda}</div></div>}
                <div className="small muted">criado {quando(x.criado_em)}{x.expira_em ? ` · expira ${quando(x.expira_em)}` : ""}{x.decidido_por ? ` · ${x.decidido_por}` : ""}{x.motivo ? ` · ${x.motivo}` : ""}</div>
                {x.status === "aguardando_aprovacao" && can("executor.approve") && (
                  <div className="row" style={{ gap: 8, marginTop: 6 }}>
                    <button className="btn sm" onClick={() => decidir(x, true)}>Aprovar{edit[x.id] && edit[x.id] !== x.conteudo.texto ? " com edição" : ""}</button>
                    <input placeholder="Motivo da rejeição" value={mot[x.id] ?? ""} onChange={(e) => setMot({ ...mot, [x.id]: e.target.value })} />
                    <button className="btn sm ghost" disabled={!mot[x.id]} onClick={() => decidir(x, false)}>Rejeitar</button>
                  </div>
                )}
              </article>
            ))}
          </div>
        )}
      </Async>
    </>
  );
}

function Execucoes({ v, sel }: { v: Visao; sel: string }) {
  const { slug } = useWs();
  const q = useApi<{ itens: { id: number; atuacao: string; tarefa: string; tipo: string; versao: number; slot: string; modo: string; status: string; resultado: unknown; erro: string | null; inicio: string }[] }>(
    `/w/${slug}/executor/execucoes?limite=200${sel ? `&atuacao=${sel}` : ""}`);
  return (
    <Async q={q} isEmpty={(d) => !d.itens.length}>
      {(d) => (
        <div className="tablewrap"><table>
          <thead><tr><th>Quando</th><th>Atuação · tarefa</th><th>Modo</th><th>Status</th><th>Resultado</th></tr></thead>
          <tbody>{d.itens.map((r) => (
            <tr key={r.id}>
              <td className="small">{quando(r.inicio)}<div className="muted">{r.slot}</div></td>
              <td className="small">{v.atuacoes.find((a) => a.id === r.atuacao)?.nome ?? r.atuacao}<div><strong>{r.tarefa}</strong> v{r.versao}</div></td>
              <td><Badge v={r.modo} kind={KIND[r.modo]} /></td>
              <td><Badge v={r.status.replace("_", " ")} kind={KIND[r.status]} /></td>
              <td className="small mono" style={{ maxWidth: 420, wordBreak: "break-word" }}>{JSON.stringify(r.resultado).slice(0, 280)}{r.erro && <div style={{ color: "var(--bad, #e5484d)" }}>{r.erro}</div>}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </Async>
  );
}

function Aprendizados({ v, sel }: { v: Visao; sel: string }) {
  const { slug, can } = useWs();
  const [status, setStatus] = useState("ativo");
  const q = useApi<{ itens: { id: string; atuacao: string; tipo: string; texto: string; evidencia: Record<string, any>; peso: number; fonte: string; status: string }[] }>(
    `/w/${slug}/executor/aprendizados?status=${status}${sel ? `&atuacao=${sel}` : ""}`);
  const [novo, setNovo] = useState({ atuacao: sel || v.atuacoes[0]?.id || "", tipo: "regra_dono", texto: "" });
  const [err, setErr] = useState<ApiError | null>(null);
  async function arquivar(id: string, s: string) {
    try { await api(`/w/${slug}/executor/aprendizados/${id}`, { method: "PATCH", body: { status: s } }); q.reload(); } catch (e) { setErr(e as ApiError); }
  }
  async function criar() {
    try { await api(`/w/${slug}/executor/aprendizados`, { method: "POST", body: novo }); setNovo({ ...novo, texto: "" }); q.reload(); } catch (e) { setErr(e as ApiError); }
  }
  const TK: Record<string, string> = { mensagem_vencedora: "ok", funcionou: "ok", mensagem_proibida: "bad", falhou: "bad", mensagem_fraca: "warn", regra_dono: "tracked", trava: "tracked" };
  return (
    <>
      <div className="row" style={{ gap: 8, marginBottom: 8 }}>
        <select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}><option value="ativo">ativos</option><option value="arquivado">arquivados</option></select>
        <span className="small muted">Fonte da verdade da atuação: entra no prompt de cada rascunho e na coleção RAG da Binary plat (tarefa sincronizar_rag). Core e Binary nunca se misturam.</span>
      </div>
      {err && <ErrorBox e={err} />}
      {can("executor.write") && (
        <div className="row card tight" style={{ gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
          <select aria-label="Atuação" value={novo.atuacao} onChange={(e) => setNovo({ ...novo, atuacao: e.target.value })}>{v.atuacoes.map((a) => <option key={a.id} value={a.id}>{a.nome}</option>)}</select>
          <select aria-label="Tipo" value={novo.tipo} onChange={(e) => setNovo({ ...novo, tipo: e.target.value })}>
            {["regra_dono", "funcionou", "falhou", "mensagem_vencedora", "mensagem_proibida", "objecao", "horario", "observacao"].map((t) => <option key={t}>{t}</option>)}
          </select>
          <input style={{ flex: 1, minWidth: 260 }} placeholder="O que aprendemos (com número, se tiver)" value={novo.texto} onChange={(e) => setNovo({ ...novo, texto: e.target.value })} />
          <button className="btn sm" disabled={novo.texto.length < 3} onClick={criar}>Adicionar</button>
        </div>
      )}
      <Async q={q} isEmpty={(d) => !d.itens.length}>
        {(d) => (
          <div className="tablewrap"><table>
            <thead><tr><th>Tipo</th><th>Aprendizado</th><th>Evidência</th><th>Fonte</th>{can("executor.write") && <th></th>}</tr></thead>
            <tbody>{d.itens.map((l) => (
              <tr key={l.id}>
                <td><Badge v={l.tipo.replace("_", " ")} kind={TK[l.tipo] ?? "muted"} /><div className="small muted">{l.atuacao} · peso {l.peso}</div></td>
                <td style={{ maxWidth: 480 }}>{l.texto}</td>
                <td className="small">{l.evidencia?.enviadas ? `n=${l.evidencia.enviadas} · resposta ${((l.evidencia.taxa_resposta ?? 0) * 100).toFixed(1)}% · positiva ${((l.evidencia.taxa_positiva ?? 0) * 100).toFixed(1)}% · reclamação ${((l.evidencia.taxa_reclamacao ?? 0) * 100).toFixed(2)}%` : l.evidencia?.rotina ?? ""}</td>
                <td className="small muted">{l.fonte}</td>
                {can("executor.write") && <td><button className="btn sm ghost" onClick={() => arquivar(l.id, l.status === "ativo" ? "arquivado" : "ativo")}>{l.status === "ativo" ? "Arquivar" : "Reativar"}</button></td>}
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </Async>
    </>
  );
}

function Agentes({ v, mudou }: { v: Visao; mudou: () => void }) {
  const { slug, can } = useWs();
  const pode = can("executor.agentes");
  const q = useApi<{ permissoes: string[]; itens: { id: string; nome: string; perms: string[]; criado_por: string; expira_em: string; revogado_em: string | null; ultimo_uso: string | null }[] }>(pode ? `/w/${slug}/executor/tokens` : null);
  const [nome, setNome] = useState("claude-opus-analise");
  const [perms, setPerms] = useState<string[]>(["executor.read", "executor.propose"]);
  const [novo, setNovo] = useState<string | null>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  async function criar() {
    setErr(null);
    try { const r = await api<{ token: string }>(`/w/${slug}/executor/tokens`, { method: "POST", body: { nome, perms, dias: 90 } }); setNovo(r.token); q.reload(); }
    catch (e) { setErr(e as ApiError); }
  }
  async function revogar(id: string) {
    if (!window.confirm("Revogar? O agente para na hora.")) return;
    try { await api(`/w/${slug}/executor/tokens/${id}`, { method: "DELETE" }); q.reload(); } catch (e) { setErr(e as ApiError); }
  }
  async function inicio(d: string) {
    try { await api(`/w/${slug}/executor/config`, { method: "PUT", body: { reunioes_a_partir: d } }); mudou(); } catch (e) { setErr(e as ApiError); }
  }
  async function autonomia(a: string) {
    try { await api(`/w/${slug}/executor/config`, { method: "PUT", body: { autonomia_claude: a } }); mudou(); } catch (e) { setErr(e as ApiError); }
  }
  return (
    <>
      <div className="card" style={{ marginBottom: 12 }}>
        <h3>Como a sessão Claude (Opus) trabalha aqui</h3>
        <ol className="small">
          <li>Lê <code>GET /api/w/{slug}/executor/analise</code> com um token de agente (metas × realizado, plano, execuções, outbox, aprendizado, aberturas do scanner; sem telefone nem e-mail).</li>
          <li>Propõe plano novo em <code>POST /api/w/{slug}/executor/planos</code> com o racional; o validador recusa o que passa do teto.</li>
          <li>Registra aprendizado em <code>POST /executor/aprendizados</code>; conclui vídeo em <code>POST /executor/execucoes/&lt;id&gt;/concluir</code>.</li>
          <li>Plano só vale aprovado aqui, salvo se você escolher "aplica dentro dos tetos".</li>
        </ol>
        {can("executor.write") && (
          <div className="row" style={{ gap: 8 }}>
            <span className="small">Autonomia da sessão Claude:</span>
            <button className={`btn sm ${v.config.autonomia_claude === "propor" ? "" : "ghost"}`} onClick={() => autonomia("propor")}>Propõe, humano aprova</button>
            <button className={`btn sm ${v.config.autonomia_claude === "aplicar" ? "" : "ghost"}`} onClick={() => autonomia("aplicar")}>Aplica dentro dos tetos</button>
            <span className="small" style={{ marginLeft: 16 }}>Reuniões a partir de:</span>
            <input type="date" defaultValue={v.config.reunioes_a_partir || ""} onBlur={(e) => inicio(e.target.value)} />
          </div>
        )}
      </div>
      {err && <ErrorBox e={err} />}
      {!pode ? <div className="state">Só admin ou diretor gerencia tokens de agente.</div> : (
        <>
          <div className="card tight" style={{ marginBottom: 10 }}>
            <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
              <input aria-label="Nome" value={nome} onChange={(e) => setNome(e.target.value)} />
              {(q.data?.permissoes ?? []).map((p) => (
                <label key={p} className="small"><input type="checkbox" checked={perms.includes(p)} onChange={(e) => setPerms(e.target.checked ? [...perms, p] : perms.filter((x) => x !== p))} /> {p}</label>
              ))}
              <button className="btn sm" disabled={!perms.length || nome.length < 2} onClick={criar}>Criar token</button>
            </div>
            {novo && <div className="notice" role="status">Copie agora (não aparece de novo) e guarde no cofre: <code style={{ userSelect: "all" }}>{novo}</code></div>}
          </div>
          <Async q={q}>
            {(d) => (
              <div className="tablewrap"><table>
                <thead><tr><th>Nome</th><th>Permissões</th><th>Validade</th><th>Último uso</th><th></th></tr></thead>
                <tbody>{d.itens.map((t) => (
                  <tr key={t.id}><td>{t.nome}<div className="small muted">{t.criado_por}</div></td><td className="small">{t.perms.join(", ")}</td>
                    <td className="small">{t.revogado_em ? <Badge v="revogado" kind="bad" /> : quando(t.expira_em)}</td><td className="small">{quando(t.ultimo_uso)}</td>
                    <td>{!t.revogado_em && <button className="btn sm ghost" onClick={() => revogar(t.id)}>Revogar</button>}</td></tr>
                ))}</tbody>
              </table></div>
            )}
          </Async>
        </>
      )}
    </>
  );
}
