import { useState } from "react";
import { api, ApiError, upload } from "../api";
import { useSession, useWs } from "../App";
import { useI18n } from "../i18n";
import { Async, Badge, ErrorBox, Page, useApi } from "../ui";

type R = { modes: string[]; items: { integration: string; mode: string; has_secret: boolean }[] };

type CofreItem = { nome: string; rotulo: string; definido: boolean; origem: string | null; segredo: boolean; valor?: string };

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
      const d = await upload<{ resultado: Record<string, { encontrados: number; guardado: boolean }> }>("/cofre/importar", { arquivo: f });
      const r = Object.entries(d.resultado);
      setOk(r.length ? r.map(([n, x]) => `${n}: ${x.guardado ? "guardado" : `nenhum dos ${x.encontrados} funcionou`}`).join(" · ") : "Nenhum token reconhecido no arquivo.");
      q.reload();
    } catch (e) { setErr(e as ApiError); }
  }
  return (
    <section className="card" style={{ marginBottom: 24 }}>
      <h3>Cofre do servidor</h3>
      <p className="muted">Chaves das integrações de IA. Ficam num arquivo protegido no disco do servidor, fora do Git, do banco e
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
      {q.data && (
        <div className="tablewrap"><table>
          <thead><tr><th>Item</th><th>Estado</th><th>Novo valor</th><th /></tr></thead>
          <tbody>{q.data.itens.map((i) => (
            <tr key={i.nome}>
              <td>{i.rotulo}</td>
              <td>{i.definido ? <Badge v={i.segredo ? "definido" : i.valor || ""} kind="on" /> : <Badge v="vazio" kind="off" />}
                {i.origem === "ambiente" && <span className="muted"> (ambiente)</span>}</td>
              <td><input type={i.segredo ? "password" : "url"} autoComplete="off" value={val[i.nome] || ""}
                placeholder={i.segredo ? "cole a chave" : "https://..."} onChange={(e) => setVal((v) => ({ ...v, [i.nome]: e.target.value }))} /></td>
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
