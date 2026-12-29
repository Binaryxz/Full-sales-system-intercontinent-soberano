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
      {can("fronts.write") && <Conferencia />}
    </Page>
  );
}


type Conf = {
  chaves: { nome: string; rotulo: string; guardada: boolean; testada: boolean | null }[]; chaves_guardadas: number; chaves_esperadas: number;
  outras_chaves: { nome: string; rotulo: string }[];
  verticais: { code: string; nome: string; conversas_importadas: number; importacoes: number; ultima_importacao: string | null;
    rotina_versoes: number; ias: number; aprendizados: number; leads: number; instrucoes: number }[];
  aprendizados_total: number; aprendizados_por_atuacao: Record<string, number>; catalogo_rotinas: number; metas: number;
  scanner: { fotos: number; ultima: string | null }; crm: { pessoas: number; conversas: number }; executor_ultimo_batimento: string | null;
};

function Conferencia() {
  const { slug } = useWs();
  const q = useApi<Conf>(`/w/${slug}/inicio/conferencia`);
  const z = (n: number) => (n ? n.toLocaleString() : <span style={{ color: "var(--danger, #c33)" }}>0</span>);
  return (
    <section className="card" style={{ marginTop: 16 }}>
      <h2 style={{ marginTop: 0 }}>Conferência: o que está de fato no servidor</h2>
      <Async q={q}>
        {(c) => (
          <>
            <div className="small" style={{ marginBottom: 8 }}>
              <strong>Chaves: {c.chaves_guardadas} de {c.chaves_esperadas}</strong> do seu arquivo estão guardadas no cofre.
              {c.chaves.some((k) => !k.guardada) && <> Faltam: {c.chaves.filter((k) => !k.guardada).map((k) => k.rotulo).join(", ")}.</>}
              {c.chaves.some((k) => k.testada === false) && <> Testadas com erro: {c.chaves.filter((k) => k.testada === false).map((k) => k.rotulo).join(", ")}.</>}
              {!!c.outras_chaves.length && <span className="muted"> Também guardadas: {c.outras_chaves.map((k) => k.rotulo).join(", ")}.</span>}
            </div>
            <div className="tablewrap"><table>
              <thead><tr><th>Vertical</th><th>Conversas do histórico</th><th>Importações</th><th>Rotina (versões)</th><th>IAs</th><th>Aprendizados</th><th>Instruções</th><th>Leads</th></tr></thead>
              <tbody>{c.verticais.map((v) => (
                <tr key={v.code}><td>{v.nome}</td><td>{z(v.conversas_importadas)}</td>
                  <td>{z(v.importacoes)}{v.ultima_importacao ? <div className="small muted">última {v.ultima_importacao}</div> : null}</td>
                  <td>{z(v.rotina_versoes)}</td><td>{z(v.ias)}</td><td>{z(v.aprendizados)}</td><td>{v.instrucoes}</td><td>{v.leads.toLocaleString()}</td></tr>))}
              </tbody>
            </table></div>
            <div className="small muted" style={{ marginTop: 8 }}>
              Aprendizados ativos: {c.aprendizados_total} · catálogo de rotinas dos agentes: {c.catalogo_rotinas} · metas: {c.metas} ·
              scanner: {c.scanner.fotos} fotos{c.scanner.ultima ? ` (última ${c.scanner.ultima})` : ""} · CRM: {c.crm.pessoas} pessoas, {c.crm.conversas} conversas ·
              executor: {c.executor_ultimo_batimento ? `último batimento ${c.executor_ultimo_batimento}` : "sem batimento"}. Zero em vermelho = não foi importado.
            </div>
          </>
        )}
      </Async>
    </section>
  );
}
