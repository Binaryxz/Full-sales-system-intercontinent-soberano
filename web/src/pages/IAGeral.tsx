import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import { useWs } from "../App";
import { ErrorBox, Page, useApi } from "../ui";

type Lista = { conversas: { id: string; titulo: string; atualizada_em: string }[]; modelo: string; configurada: boolean };
type Msg = { de: string; texto: string };
type Acao = { ferramenta: string; entrada: Record<string, unknown>; ok: boolean; erro?: string };

const NOMES: Record<string, string> = {
  panorama: "leu o panorama", ler_vertical: "leu a vertical", definir_modo: "mudou um modo", pausar_tudo: "pausou o envio",
  criar_meta: "ajustou uma meta", registrar_instrucao: "registrou instrução", orquestrar: "acionou a orquestradora",
  reunioes_a_partir: "definiu a data das reuniões",
};
const SUGESTOES = [
  "Como está cada vertical e cada país? Onde a conversão está melhor e pior?",
  "Qual versão de mensagem converte mais em cada frente, e com que amostra?",
  "Põe o scanner em dry-run e me diz o que falta para ler as conversas.",
  "Cria meta de 3 reuniões novas por semana na Fintech, Europa.",
];

export default function IAGeral() {
  const { slug } = useWs();
  const q = useApi<Lista>(`/w/${slug}/ia-geral`);
  const [cid, setCid] = useState<string | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [acoes, setAcoes] = useState<Acao[]>([]);
  const [texto, setTexto] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiError | null>(null);
  const fim = useRef<HTMLDivElement>(null);
  useEffect(() => fim.current?.scrollIntoView({ behavior: "smooth" }), [msgs, busy]);

  async function abrir(id: string) {
    setErr(null);
    try {
      const d = await api<{ mensagens: Msg[]; acoes: Acao[] }>(`/w/${slug}/ia-geral/${id}`);
      setCid(id); setMsgs(d.mensagens); setAcoes(d.acoes);
    } catch (e) { setErr(e as ApiError); }
  }
  async function enviar(t?: string) {
    const m = (t ?? texto).trim();
    if (!m || busy) return;
    setErr(null); setBusy(true); setTexto("");
    setMsgs((x) => [...x, { de: "user", texto: m }]);
    try {
      const d = await api<{ id: string; resposta: string; acoes: Acao[] }>(`/w/${slug}/ia-geral`, { method: "POST", body: { mensagem: m, conversa_id: cid } });
      setCid(d.id);
      setMsgs((x) => [...x, { de: "assistant", texto: d.resposta || "(sem texto)" }]);
      setAcoes((x) => [...x, ...d.acoes]);
      q.reload();
    } catch (e) { setErr(e as ApiError); } finally { setBusy(false); }
  }

  return (
    <Page title="IA Geral" eyebrow="Claude Opus 5.5 · comanda o sistema" art={null}
      lead="Peça em português: ela lê verticais, países, métricas e aprendizados, ajusta metas, registra instruções, aciona a orquestradora de cada vertical e pode pausar tudo. Ligar envio real continua sendo decisão sua, na tela."
      actions={<button className="btn ghost sm" onClick={() => { setCid(null); setMsgs([]); setAcoes([]); }}>Nova conversa</button>}>
      {q.data && !q.data.configurada && <div className="notice">Falta a chave da Anthropic no cofre (Integrações › Cofre do servidor).</div>}
      {err && <ErrorBox e={err} />}
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0,1fr) 260px", gap: 16 }}>
        <section className="card" style={{ minHeight: 420, display: "flex", flexDirection: "column" }}>
          <div style={{ flex: 1, overflowY: "auto", maxHeight: "60vh" }}>
            {!msgs.length && (
              <div className="row" style={{ flexWrap: "wrap", gap: 8 }}>
                {SUGESTOES.map((s) => <button key={s} className="btn ghost sm" onClick={() => enviar(s)}>{s}</button>)}
              </div>
            )}
            {msgs.map((m, i) => (
              <div key={i} style={{ margin: "10px 0", textAlign: m.de === "user" ? "right" : "left" }}>
                <div className={m.de === "user" ? "pill" : ""} style={{ display: "inline-block", maxWidth: "85%", whiteSpace: "pre-wrap", textAlign: "left",
                  padding: m.de === "user" ? "8px 14px" : 0 }}>{m.texto}</div>
              </div>
            ))}
            {busy && <div className="muted small">pensando e usando as ferramentas…</div>}
            <div ref={fim} />
          </div>
          <div className="row" style={{ gap: 8, marginTop: 12 }}>
            <textarea rows={2} style={{ flex: 1 }} value={texto} placeholder="Peça qualquer coisa ao sistema…" onChange={(e) => setTexto(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); enviar(); } }} />
            <button className="btn" disabled={busy || !texto.trim()} onClick={() => enviar()}>Enviar</button>
          </div>
        </section>
        <aside>
          <div className="card tight" style={{ marginBottom: 12 }}>
            <div className="eyebrow">O que ela fez</div>
            {!acoes.length ? <div className="small muted">nada ainda</div> : (
              <ul className="small" style={{ paddingLeft: 16, margin: 0 }}>
                {acoes.map((a, i) => <li key={i} style={{ color: a.ok ? undefined : "var(--bad, #c55)" }}>{NOMES[a.ferramenta] ?? a.ferramenta}{a.ok ? "" : ` (recusado: ${a.erro})`}</li>)}
              </ul>)}
          </div>
          <div className="card tight">
            <div className="eyebrow">Conversas</div>
            {(q.data?.conversas ?? []).map((c) => (
              <button key={c.id} className="btn ghost sm" style={{ display: "block", width: "100%", textAlign: "left", marginTop: 4 }}
                aria-current={c.id === cid} onClick={() => abrir(c.id)}>{c.titulo.slice(0, 60)}</button>
            ))}
          </div>
        </aside>
      </div>
    </Page>
  );
}
