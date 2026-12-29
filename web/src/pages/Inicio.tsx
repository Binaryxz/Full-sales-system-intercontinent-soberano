import { useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api";
import { useWs } from "../App";
import { Async, Badge, Page, useApi } from "../ui";

type Item = { id: string; titulo: string; estado: "ok" | "atencao" | "falta"; detalhe: string; link: string; acao: string };
const ROTULO = { ok: "pronto", atencao: "falta um passo", falta: "falta" } as const;
const KIND = { ok: "ok", atencao: "warn", falta: "bad" } as const;

export default function Inicio() {
  const { slug } = useWs();
  const q = useApi<{ itens: Item[]; prontos: number; total: number }>(`/w/${slug}/inicio`);
  const { can } = useWs();
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function ligarTudo() {
    if (!window.confirm("Ligar tudo em modo real?\n\n• Liga as integrações que já têm chave (executor, Chatwoot, WhatsApp, e-mail, prospecção, redes...).\n• As que não têm chave ficam desligadas.\n• Kill switch ativo continua valendo.\n• Cada mensagem, e-mail, post e ligação continua esperando o seu Aprovar na fila.")) return;
    setBusy(true); setMsg(null);
    try {
      const r = await api<{ ligadas: string[]; ja_ligadas: string[]; faltam: { integracao: string; motivo: string }[]; kill_switches_ativos: string[] }>(
        `/w/${slug}/inicio/ligar-tudo`, { method: "POST", body: { confirmo: true } });
      setMsg([`Ligadas agora: ${r.ligadas.join(", ") || "nenhuma"}.`, r.ja_ligadas.length ? `Já estavam: ${r.ja_ligadas.join(", ")}.` : "",
        r.faltam.length ? `Ficaram desligadas: ${r.faltam.map((f) => `${f.integracao} (${f.motivo})`).join("; ")}.` : "",
        r.kill_switches_ativos.length ? `Atenção, kill switch ativo: ${r.kill_switches_ativos.join(", ")} (solte em Kill switches).` : ""].filter(Boolean).join(" "));
      q.reload();
    } catch (e) { setMsg(`Falhou: ${(e as ApiError).message}`); } finally { setBusy(false); }
  }
  return (
    <Page k="inicio" title="Começar o dia" art={null} eyebrow="O que falta para o sistema trabalhar"
      lead="Resolva de cima para baixo. Cada linha leva direto para onde se resolve.">
      <Async q={q}>
        {(d) => (
          <>
            <div className="row" style={{ gap: 12, marginBottom: 12, alignItems: "center", flexWrap: "wrap" }}>
              <span className="small muted" role="status">{d.prontos} de {d.total} prontos.</span>
              {can("fronts.write") && <button className="btn" disabled={busy} onClick={ligarTudo}>{busy ? "Ligando…" : "Ligar tudo"}</button>}
            </div>
            {msg && <div className="notice" role="status" style={{ marginBottom: 12 }}>{msg}</div>}
            <div style={{ display: "grid", gap: 10 }}>
              {d.itens.map((i) => (
                <div key={i.id} className="card tight row" style={{ justifyContent: "space-between", gap: 12, alignItems: "center" }}>
                  <div>
                    <strong>{i.titulo}</strong> <Badge v={ROTULO[i.estado]} kind={KIND[i.estado]} />
                    <div className="small muted">{i.detalhe}</div>
                  </div>
                  <Link className={`btn sm ${i.estado === "ok" ? "ghost" : ""}`} to={i.link}>{i.acao}</Link>
                </div>
              ))}
            </div>
            <button className="btn sm ghost" style={{ marginTop: 12 }} onClick={() => q.reload()}>Atualizar</button>
          </>
        )}
      </Async>
    </Page>
  );
}
