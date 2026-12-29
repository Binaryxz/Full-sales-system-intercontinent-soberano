import { Fragment, useState } from "react";
import { api, ApiError, upload } from "../api";
import { useSession, useWs } from "../App";
import { useI18n } from "../i18n";
import { Async, Badge, ErrorBox, Page, useApi } from "../ui";

type R = { modes: string[]; items: { integration: string; mode: string; has_secret: boolean }[] };

type CofreItem = { nome: string; rotulo: string; definido: boolean; origem: string | null; segredo: boolean; valor?: string; testado?: boolean | null };
type Canal = { canal: string; status: string; resumo: string; coletado_em: string | null; dados: any };
const CANAL: Record<string, string> = {
  chatwoot: "Chatwoot (caixas, disparos e e-mail)", whatsapp_cloud: "WhatsApp Cloud (Meta)", meta_ads: "Anúncios Meta",
  instagram: "Instagram (posts publicados)", agenda_calendly: "Agenda (Calendly)", crm_twenty: "CRM (Twenty)",
};
const pct = (x?: number | null) => (x == null ? "—" : `${(x * 100).toFixed(1)}%`);

function Campanhas({ d }: { d: any }) {
  const camp: any[] = d?.campanhas ?? (d?.contas ?? []).flatMap((c: any) => c.posts ?? []);
  const meses: any[] = d?.por_mes ?? (d?.contas ?? []).flatMap((c: any) => (c.por_mes ?? []).map((m: any) => ({ ...m, conta: c.nome })));
  return (
    <>
      {!!camp.length && <div className="tablewrap"><table>
        <thead><tr><th>Campanha / abertura</th><th>Vertical</th><th>Volume</th><th>Resultado</th></tr></thead>
        <tbody>{camp.slice(0, 40).map((c, i) => (
          <tr key={i}><td className="small">{c.nome ?? c.abertura ?? c.caixa}</td><td>{c.vertical ?? "—"}</td>
            <td className="mono">{c.enviadas ?? c.impressoes ?? (c.curtidas != null ? `${c.curtidas} curtidas · ${c.comentarios} coment.` : "—")}{c.gasto != null ? ` · ${c.gasto.toFixed(0)} gastos` : ""}</td>
            <td className="small">{c.taxa_resposta != null ? `resposta ${pct(c.taxa_resposta)} · positiva ${pct(c.taxa_positiva)} · opt-out ${pct(c.taxa_optout)}`
              : c.taxa_abertura != null ? `abertura ${pct(c.taxa_abertura)} · clique ${pct(c.taxa_clique)}`
              : c.leads != null ? `${c.leads} leads · CTR ${c.ctr?.toFixed?.(2)}%${c.custo_por_lead ? ` · ${c.custo_por_lead}/lead` : ""}` : "—"}</td></tr>))}</tbody>
      </table></div>}
      {!!meses.length && <div className="tablewrap"><table>
        <thead><tr><th>Mês</th><th>Conta</th><th>Enviadas / marcadas</th><th>Entrega</th></tr></thead>
        <tbody>{meses.map((m, i) => <tr key={i}><td className="mono">{m.mes}</td><td>{m.conta ?? "—"}</td>
          <td className="mono">{m.enviadas ?? m.marcadas}</td><td>{m.taxa_entrega != null ? pct(m.taxa_entrega) : m.canceladas != null ? `${m.canceladas} canceladas` : "—"}</td></tr>)}</tbody>
      </table></div>}
      {d?.erro && <div className="notice small">{d.erro}</div>}
    </>
  );
}

function Screening({ slug, pode }: { slug: string; pode: boolean }) {
  const q = useApi<{ canais: Canal[]; rodando: boolean }>(`/w/${slug}/screening`);
  const [aberto, setAberto] = useState<string | null>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  async function rodar() {
    setErr(null);
    try { await api(`/w/${slug}/screening/rodar`, { method: "POST" }); setTimeout(q.reload, 1500); } catch (e) { setErr(e as ApiError); }
  }
  const kind = (s: string) => (s === "ok" ? "on" : s === "nunca" || s === "sem_chave" ? "off" : "warn");
  return (
    <section className="card" style={{ marginBottom: 24 }}>
      <div className="row" style={{ justifyContent: "space-between", gap: 8 }}>
        <h3>Screening dos canais</h3>
        {pode && <button className="btn sm" disabled={q.data?.rodando} onClick={rodar}>{q.data?.rodando ? "Rodando…" : "Rodar agora"}</button>}
      </div>
      <p className="muted small">Leitura de todos os canais, sem enviar nada: campanhas anteriores, modelos, volumes por mês e achados.
        Roda sozinho a cada 24 h. Canal “sem chave” precisa da chave no cofre.</p>
      {err && <ErrorBox e={err} />}
      {q.data && <div className="tablewrap"><table>
        <thead><tr><th>Canal</th><th>Estado</th><th>Resumo</th><th>Coletado</th></tr></thead>
        <tbody>{q.data.canais.map((c) => (<Fragment key={c.canal}>
          <tr onClick={() => setAberto(aberto === c.canal ? null : c.canal)} style={{ cursor: c.status === "ok" ? "pointer" : undefined }}>
            <td>{CANAL[c.canal] ?? c.canal}</td><td><Badge v={c.status.replace("_", " ")} kind={kind(c.status)} /></td>
            <td className="small">{c.resumo}{c.status === "ok" ? " ›" : ""}</td>
            <td className="small muted">{c.coletado_em ? new Date(c.coletado_em).toLocaleString() : "—"}</td></tr>
          {aberto === c.canal && <tr><td colSpan={4}><Campanhas d={c.dados} /></td></tr>}
        </Fragment>))}</tbody>
      </table></div>}
    </section>
  );
}

type Plat = { permitido: boolean; erro?: string; saldo?: any; modelos?: any; colecoes?: any; prompts?: any; presets?: any; motor_ia_geral?: string; modelo_videos?: string };

function BinaryPlat({ slug }: { slug: string }) {
  const q = useApi<Plat>(`/w/${slug}/binary-plat`);
  const d = q.data;
  if (!d) return null;
  const n = (x: any) => (Array.isArray(x) ? x.length : x?.erro ? "indisponível" : "—");
  const saldo = d.saldo && !d.saldo.erro ? (d.saldo.balance ?? d.saldo.saldo ?? d.saldo.credits ?? JSON.stringify(d.saldo)) : "—";
  return (
    <section className="card" style={{ marginBottom: 24 }}>
      <h3>Binary plat</h3>
      <p className="muted small">IA Geral: <span className="mono">{d.motor_ia_geral}</span> · vídeos: <span className="mono">{d.modelo_videos}</span>.
        {!d.permitido && " Este workspace não manda dados à Binary plat (governança do Core)."}{d.erro && ` ${d.erro}`}</p>
      {d.permitido && !d.erro && <div className="row" style={{ gap: 12, flexWrap: "wrap" }}>
        {[["Saldo", String(saldo)], ["Modelos", n(d.modelos)], ["Coleções RAG", n(d.colecoes)], ["Prompts", n(d.prompts)], ["Presets", n(d.presets)]].map(([k, v]) => (
          <div key={k} className="card tight"><div className="eyebrow">{k}</div><strong>{v}</strong></div>))}
      </div>}
      {Array.isArray(d.modelos) && <p className="small muted">{d.modelos.map((m: any) => m.id).join(" · ")}</p>}
      <p className="small muted">Tudo isto também se comanda pela aba IA (“busca na base…”, “guarda este anexo na base…”, “instala o preset…”).</p>
    </section>
  );
}

function Cofre() {
  const q = useApi<{ itens: CofreItem[] }>("/cofre");
  const [val, setVal] = useState<Record<string, string>>({});
  const [err, setErr] = useState<ApiError | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  if (q.error && (q.error as ApiError).status === 403) return null;   // só o superadmin vê
  async function gravar(nome: string, valor: string | null) {
    setErr(null); setOk(null);
    try {
      await api(`/cofre/${nome}`, { method: "PUT", body: { valor } });
      setVal((v) => ({ ...v, [nome]: "" }));
      setOk(valor ? "Guardado no cofre." : "Apagado do cofre.");
      q.reload();
    } catch (e) { setErr(e as ApiError); }
  }
  async function importar(f: File) {
    setErr(null); setOk(null);
    try {
      const d = await upload<{ resultado: Record<string, { encontrados: number; guardado: boolean; testado?: boolean | null }> }>("/cofre/importar", { arquivo: f });
      const r = Object.entries(d.resultado);
      setOk(r.length ? r.map(([n, x]) => `${n}: ${x.guardado ? (x.testado === null ? "guardado (sem teste)" : "guardado e testado") : `nenhum dos ${x.encontrados} funcionou`}`).join(" · ") : "Nenhum token reconhecido no arquivo.");
      q.reload();
    } catch (e) { setErr(e as ApiError); }
  }
  return (
    <section className="card" style={{ marginBottom: 24 }}>
      <h3>Cofre do servidor</h3>
      <p className="muted">Chaves de todas as integrações (IA, WhatsApp, e-mail, agenda, CRM, anúncios, coleta). Ficam num arquivo protegido no disco do servidor, fora do Git, do banco e
        do Flux. Depois de salvas, as chaves não voltam para a tela.</p>
      {ok && <div className="notice ok" role="status">{ok}</div>}
      {err && <ErrorBox e={err} />}
      <div className="row" style={{ gap: 8, margin: "8px 0 12px" }}>
        <label className="btn ghost sm" style={{ cursor: "pointer" }}>
          Importar tokens dos handoffs (.zip, .md, .env)
          <input type="file" hidden accept=".zip,.md,.txt,.env,.yaml,.yml,.json" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) importar(f); }} />
        </label>
        <span className="small muted">Cada token é testado no serviço antes de ser guardado; só o que funciona entra. Nada volta para a tela.</span>
      </div>
      <EmailZoho />
      {q.data && (
        <div className="tablewrap"><table>
          <thead><tr><th>Item</th><th>Estado</th><th>Novo valor</th><th /></tr></thead>
          <tbody>{q.data.itens.map((i) => (
            <tr key={i.nome}>
              <td>{i.rotulo}</td>
              <td>{i.definido ? <Badge v={i.segredo ? "definido" : i.valor || ""} kind="on" /> : <Badge v="vazio" kind="off" />}
                {i.definido && i.testado === null && <span className="small muted"> não testado</span>}
                {i.origem === "ambiente" && <span className="muted"> (ambiente)</span>}</td>
              <td><input type={i.segredo ? "password" : i.nome.endsWith("_url") ? "url" : "text"} autoComplete="off" value={val[i.nome] || ""}
                placeholder={i.segredo ? "cole a chave" : i.nome.endsWith("_url") ? "https://..." : "valor"} onChange={(e) => setVal((v) => ({ ...v, [i.nome]: e.target.value }))} /></td>
              <td className="row">
                <button className="btn" disabled={!val[i.nome]} onClick={() => gravar(i.nome, val[i.nome])}>Salvar</button>
                {i.origem === "cofre" && <button className="btn ghost" onClick={() => gravar(i.nome, null)}>Apagar</button>}
              </td>
            </tr>))}
          </tbody>
        </table></div>
      )}
    </section>
  );
}

export default function Integrations() {
  const { slug, can, w } = useWs();
  const { t } = useI18n();
  const q = useApi<R>(`/w/${slug}/integrations`);
  const [edit, setEdit] = useState<{ name: string; mode: string; reason: string } | null>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  const save = async () => {
    if (!edit) return;
    setErr(null);
    try {
      await api(`/w/${slug}/integrations/${edit.name}`, { method: "PATCH", body: { mode: edit.mode, reason: edit.reason } });
      setEdit(null);
      q.reload();
    } catch (e) {
      setErr(e as ApiError);
    }
  };
  const write = can("fronts.write") && !w?.is_demo;
  return (
    <Page k="integrations" title={t("integrations")} art="wave">
      {useSession().me.superadmin && <Cofre />}
      {can("scanner.read") && <Screening slug={slug} pode={can("scanner.write") && !w?.is_demo} />}
      <BinaryPlat slug={slug} />
      <Async q={q} isEmpty={(d) => !d.items.length}>
        {(d) => (
          <div className="tablewrap">
            <table>
              <thead><tr><th>Integração</th><th>{t("mode")}</th><th>Segredo</th><th /></tr></thead>
              <tbody>
                {d.items.map((i) => (
                  <tr key={i.integration}>
                    <td className="mono">{i.integration}</td>
                    <td>
                      {edit?.name === i.integration ? (
                        <div className="row">
                          <select aria-label={t("mode")} value={edit.mode} onChange={(e) => setEdit({ ...edit, mode: e.target.value })}>
                            {d.modes.map((m) => <option key={m}>{m}</option>)}
                          </select>
                          <input aria-label={t("reason")} placeholder={t("reason")} value={edit.reason} onChange={(e) => setEdit({ ...edit, reason: e.target.value })} />
                          <button className="btn sm" disabled={edit.reason.trim().length < 3} onClick={save}>{t("save")}</button>
                          <button className="btn ghost sm" onClick={() => setEdit(null)}>{t("cancel")}</button>
                        </div>
                      ) : <Badge v={i.mode} />}
                    </td>
                    <td className="small muted">{i.has_secret ? "configurado (cofre)" : "—"}</td>
                    <td>{write && edit?.name !== i.integration && (
                      <button className="btn ghost sm" onClick={() => setEdit({ name: i.integration, mode: i.mode, reason: "" })}>{t("mode")}…</button>
                    )}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Async>
      {err && <ErrorBox e={err} />}
    </Page>
  );
}


function EmailZoho() {
  const { slug } = useWs();
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function chamar(o: "verificar" | "teste") {
    setBusy(true); setMsg(null);
    try {
      const r = await api<{ ok: boolean; erro?: string; remetente?: string; para?: string }>(`/w/${slug}/email/${o}`, { method: "POST" });
      setMsg(r.ok ? (o === "verificar" ? `Zoho conectado. Remetente: ${r.remetente ?? "—"}.` : `E-mail de teste enviado para ${r.para ?? "a caixa do Zoho"}. Confira a caixa de entrada.`) : `Zoho: ${r.erro}`);
    } catch (e) { setMsg(`Falhou: ${(e as ApiError).message}`); } finally { setBusy(false); }
  }
  return (
    <div className="row" style={{ gap: 8, margin: "0 0 12px", flexWrap: "wrap", alignItems: "center" }}>
      <strong className="small">E-mail (Zoho)</strong>
      <button className="btn ghost sm" disabled={busy} onClick={() => chamar("verificar")}>Verificar Zoho</button>
      <button className="btn ghost sm" disabled={busy} onClick={() => chamar("teste")}>Enviar teste para a caixa do Zoho</button>
      {msg && <span className="small" role="status">{msg}</span>}
    </div>
  );
}
