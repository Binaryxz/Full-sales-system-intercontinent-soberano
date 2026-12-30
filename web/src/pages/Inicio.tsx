import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, upload } from "../api";
import { useSession, useWs } from "../App";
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
      <TudoDeUmaVez pronto={() => q.reload()} />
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


/** Um clique: importa o pacote, liga as integrações com chave e liga o envio do que for aprovado, em todos os workspaces da pessoa. */
function TudoDeUmaVez({ pronto }: { pronto: () => void }) {
  const { me } = useSession();
  const inp = useRef<HTMLInputElement>(null);
  const [passos, setPassos] = useState<{ t: string; ok: boolean | null }[]>([]);
  const [busy, setBusy] = useState(false);
  const alvos = me.workspaces.filter((w) => !w.is_demo && w.permissions.includes("fronts.write") && w.permissions.includes("executor.approve"));
  if (!me.superadmin || !alvos.length) return null;
  async function rodar(f?: File) {
    if (inp.current) inp.current.value = "";
    if (!f || !window.confirm(`Colocar para funcionar em ${alvos.map((w) => w.name).join(" e ")}?\n\n• Importa chaves, histórico, rotinas e bloqueios.\n• Liga as integrações que têm chave.\n• Liga o envio: o que você aprovar daqui para a frente sai de verdade para o cliente.\n\nNada sai sem o seu Aprovar.`)) return;
    const ps: { t: string; ok: boolean | null }[] = [];
    const diz = (t: string, ok: boolean | null) => { ps.push({ t, ok }); setPassos([...ps]); };
    const troca = (t: string, ok: boolean | null) => { ps[ps.length - 1] = { t, ok }; setPassos([...ps]); };
    setBusy(true); setPassos([]);
    try {
      diz("Importando o pacote...", null);
      let st = await upload<Imp>("/importar-tudo", { arquivo: f });
      for (let i = 0, falhas = 0; st.rodando && i < 300; i++) {
        await new Promise((r) => setTimeout(r, 2000));
        try { st = await api<Imp>("/importar-tudo"); falhas = 0; } catch (e) { if (++falhas > 5) throw e; }
      }
      const ruins = st.partes.filter((p) => p.status !== "ok").map((p) => p.nome);
      const inteiro = !st.rodando && st.partes.length === 4 && !ruins.length;
      troca(inteiro ? "Pacote importado: chaves, histórico, rotinas e bloqueios." : `Importação incompleta${ruins.length ? `: ${ruins.join(", ")}` : ""}. Por segurança, o envio não foi ligado.`, inteiro);
      if (!inteiro) return;
      for (const w of alvos) {
        try {
          diz(`${w.name}: ligando...`, null);
          const r = await api<{ faltam: { integracao: string }[]; kill_switches_ativos: string[] }>(`/w/${w.slug}/inicio/ligar-tudo`, { method: "POST", body: { confirmo: true } });
          let e = await api<{ ligado: boolean; pausado: string | null; falta: string[] }>(`/w/${w.slug}/executor/envio`);
          if (!e.falta.length && (!e.ligado || e.pausado)) e = await api(`/w/${w.slug}/executor/envio`, { method: "POST", body: { ligar: true, confirmo: true } });
          const bom = e.ligado && !e.pausado && !e.falta.length && !r.kill_switches_ativos.length;
          troca([`${w.name}: ${e.falta.length ? `envio não ligado, ${e.falta.join("; ")}` : "envio ligado"}.`,
            r.faltam.length ? `Sem chave, ficaram desligadas: ${r.faltam.map((x) => x.integracao).join(", ")}.` : "",
            r.kill_switches_ativos.length ? `Trava ativa: ${r.kill_switches_ativos.join(", ")}.` : ""].filter(Boolean).join(" "), bom);
        } catch (e) { troca(`${w.name}: falhou, ${(e as ApiError).message}`, false); }
      }
    } catch (e) { troca(`Falhou: ${(e as ApiError).message}`, false); }
    finally { setBusy(false); pronto(); }
  }
  return (
    <section className="card" style={{ marginBottom: 16 }} data-testid="tudo-de-uma-vez">
      <h2 style={{ marginTop: 0 }}>Colocar para funcionar</h2>
      <p className="small muted">Escolha o arquivo importar_tudo.zip. O sistema importa, liga tudo e liga o envio sozinho. Deixe esta tela aberta até terminar.</p>
      <input ref={inp} type="file" accept=".zip" hidden aria-label="Pacote da operação" onChange={(e) => rodar(e.target.files?.[0])} />
      <button className="btn" disabled={busy} onClick={() => inp.current?.click()}>{busy ? "Trabalhando..." : "Escolher arquivo e ligar tudo"}</button>
      {passos.length > 0 && <ul className="small" role="status" style={{ margin: "10px 0 0", paddingLeft: 18 }}>
        {passos.map((p, i) => <li key={i}><Badge v={p.ok === null ? "andando" : p.ok ? "pronto" : "atenção"} kind={p.ok === null ? "tracked" : p.ok ? "ok" : "bad"} /> {p.t}</li>)}</ul>}
      {!busy && passos.length > 1 && <p style={{ marginBottom: 0 }}><Link className="btn sm" to={`/w/${alvos[0].slug}/executor`}>Ver as mensagens para aprovar</Link></p>}
    </section>
  );
}

type Conf = {
  chaves: { nome: string; rotulo: string; guardada: boolean; testada: boolean | null }[]; chaves_guardadas: number; chaves_esperadas: number;
  outras_chaves: { nome: string; rotulo: string }[];
  verticais: { code: string; nome: string; conversas_importadas: number; importacoes: number; ultima_importacao: string | null;
    rotina_versoes: number; ias: number; aprendizados: number; leads: number; instrucoes: number }[];
  aprendizados_total: number; aprendizados_por_atuacao: Record<string, number>; catalogo_rotinas: number; metas: number;
  scanner: { fotos: number; ultima: string | null; conversas: number }; bloqueios: number; crm: { pessoas: number; conversas: number }; executor_ultimo_batimento: string | null;
};

function Conferencia() {
  const { slug } = useWs();
  const q = useApi<Conf>(`/w/${slug}/inicio/conferencia`);
  const souSuper = useSession().me.superadmin;
  const z = (n: number) => (n ? n.toLocaleString() : <span style={{ color: "var(--danger, #c33)" }}>0</span>);
  return (
    <section className="card" style={{ marginTop: 16 }}>
      <h2 style={{ marginTop: 0 }}>Conferência: o que está de fato no servidor</h2>
      {souSuper && <ImportarTudo pronto={() => q.reload()} />}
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
              <thead><tr><th>Vertical</th><th>WhatsApp exportado (.txt)</th><th>Importações</th><th>Rotina (versões)</th><th>IAs</th><th>Aprendizados</th><th>Instruções</th><th>Leads</th></tr></thead>
              <tbody>{c.verticais.map((v) => (
                <tr key={v.code}><td>{v.nome}</td><td>{v.conversas_importadas.toLocaleString()}</td>
                  <td>{v.importacoes}{v.ultima_importacao ? <div className="small muted">última {v.ultima_importacao}</div> : null}</td>
                  <td>{z(v.rotina_versoes)}</td><td>{z(v.ias)}</td><td>{z(v.aprendizados)}</td><td>{v.instrucoes}</td><td>{v.leads.toLocaleString()}</td></tr>))}
              </tbody>
            </table></div>
            <div className="small muted" style={{ marginTop: 8 }}>
              Aprendizados ativos: {c.aprendizados_total} · catálogo de rotinas dos agentes: {c.catalogo_rotinas} · metas: {c.metas} ·
              conversas do Chatwoot: {z(c.scanner.conversas)}{c.scanner.ultima ? ` (foto de ${c.scanner.ultima})` : ""} · bloqueados: {z(c.bloqueios)} · CRM: {c.crm.pessoas} pessoas, {c.crm.conversas} conversas ·
              executor: {c.executor_ultimo_batimento ? `último batimento ${c.executor_ultimo_batimento}` : "sem batimento"}. Zero em vermelho = não foi importado.
            </div>
          </>
        )}
      </Async>
    </section>
  );
}

type Imp = { rodando: boolean; partes: { nome: string; status: "aguardando" | "rodando" | "ok" | "erro"; resultado?: Record<string, unknown>; erro?: string }[] };
const RES: Record<string, string> = { guardadas: "chaves guardadas", recusadas_pelo_servico: "chaves recusadas pelo serviço", conversas: "conversas",
  ja_tinha_mais_nova: "já tinha foto mais nova", aprendizados: "aprendizados novos", rotinas: "rotinas", instrucoes: "instruções", metas: "metas",
  variantes: "variantes A/B", leituras: "leituras", produto: "dados de produto", ja_chamados: "telefones já chamados (com e sem o 9)", bloqueios_novos: "bloqueios novos", leads_conferidos: "leads conferidos" };

function ImportarTudo({ pronto }: { pronto: () => void }) {
  const [st, setSt] = useState<Imp | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const inp = useRef<HTMLInputElement>(null);
  useEffect(() => { api<Imp>("/importar-tudo").then((e) => e.partes.length && setSt(e)).catch(() => {}); }, []);
  useEffect(() => {
    if (!st?.rodando) return;
    const t = setTimeout(async () => {
      try { const n = await api<Imp>("/importar-tudo"); setSt(n); if (!n.rodando) pronto(); } catch { setSt({ ...st }); }
    }, 2000);
    return () => clearTimeout(t);
  }, [st]);
  async function enviar(f?: File) {
    if (!f) return;
    setErro(null); setEnviando(true);
    try { setSt(await upload<Imp>("/importar-tudo", { arquivo: f })); }
    catch (e) { setErro((e as ApiError).message); }
    finally { setEnviando(false); if (inp.current) inp.current.value = ""; }
  }
  const mostra = (r?: Record<string, unknown>) => Object.entries(r ?? {}).filter(([, v]) => (Array.isArray(v) ? v.length : v))
    .map(([k, v]) => `${RES[k] ?? k}: ${Array.isArray(v) ? v.join(", ") : Number(v).toLocaleString()}`).join(" · ");
  return (
    <div style={{ marginBottom: 14 }}>
      <input ref={inp} type="file" accept=".zip" hidden aria-label="Arquivo da operação" onChange={(e) => enviar(e.target.files?.[0])} />
      <button className="btn" disabled={enviando || !!st?.rodando} onClick={() => inp.current?.click()}>
        {enviando ? "Enviando..." : st?.rodando ? "Importando..." : "Importar tudo (1 arquivo)"}</button>
      <span className="small muted" style={{ marginLeft: 8 }}>Chaves, rotinas, aprendizados, placares, conversas, já chamados e bloqueios. Repetir não duplica.</span>
      {erro && <div className="small" role="alert" style={{ marginTop: 6 }}>Falhou: {erro}</div>}
      {st && <ul className="small" style={{ margin: "8px 0 0", paddingLeft: 18 }}>
        {st.partes.map((p) => <li key={p.nome}><strong>{p.nome}</strong>: {p.status === "ok" ? mostra(p.resultado) || "nada novo, já estava lá" : p.status === "erro" ? `erro (${p.erro})` : p.status}</li>)}
      </ul>}
    </div>
  );
}
