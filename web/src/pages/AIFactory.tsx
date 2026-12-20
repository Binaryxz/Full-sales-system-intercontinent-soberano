import { useState } from "react";
import { api, ApiError } from "../api";
import { useWs } from "../App";
import { useI18n } from "../i18n";
import { Icon } from "../icons";
import { Async, Badge, ErrorBox, Page, useApi } from "../ui";

type F = {
  mode: string; killed: boolean; reachable: boolean; error?: string;
  status?: string; ias?: string; models?: string; forja?: string;
  actions: Record<string, { permission: string; risk: string }>;
};

const EXAMPLES: Record<string, Record<string, unknown>> = {
  criar_ia: { ideia: "IA de vendas para fintech no Reino Unido", nome: "" },
  rodar: { pipeline_id: "" },
  conversar: { pipeline_id: "", texto: "", intencao: "question" },
  aprovar: { pipeline_id: "", approval_id: "", motivo: "" },
  rejeitar: { pipeline_id: "", approval_id: "", motivo: "" },
  matar: { pipeline_id: "", motivo: "" },
  treinar_na_forja: { tema: "", nome: "", n: 50 },
  ver_pipeline: { pipeline_id: "" },
};

export default function AIFactory() {
  const { slug, can } = useWs();
  const { t } = useI18n();
  const q = useApi<F>(`/w/${slug}/ai/factory`);
  return (
    <Page k="ai" title={t("ai")} art="wave" actions={<button className="btn ghost sm" onClick={q.reload}><Icon name="refresh" size={16} /> Polímata</button>}>
      <Async q={q}>
        {(f) => (
          <>
            <div className="row">
              <span className="mono small" style={{ letterSpacing: ".12em" }}>BINARY AI OS · POLÍMATA</span>
              <Badge v={f.reachable ? t("reachable") : t("unreachable")} kind={f.reachable ? "reachable" : "unreachable"} />
              <span>{t("mode")}: <Badge v={f.mode} /></span>
              {f.killed && <Badge v="kill switch" kind="active" />}
            </div>
            {f.mode === "off" && <div className="notice"><Icon name="shield" size={18} />{t("ai_off")}</div>}
            {!f.reachable && <div className="notice bad">{f.error}</div>}
            {f.reachable && (
              <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(300px, 1fr))" }}>
                <div className="card"><h2>{t("status")}</h2><div className="term-h" style={{ marginTop: 14 }}>Terminal</div><pre>{f.status}</pre></div>
                <div className="card"><h2>IAs</h2><div className="term-h" style={{ marginTop: 14 }}>Pipelines</div><pre>{f.ias}</pre></div>
                <div className="card"><h2>{t("models")}</h2><div className="term-h" style={{ marginTop: 14 }}>Router</div><pre>{f.models}</pre></div>
                <div className="card"><h2>{t("forge")}</h2><div className="term-h" style={{ marginTop: 14 }}>Jobs</div><pre>{f.forja}</pre></div>
              </div>
            )}
            {(can("ai.act") || can("ai.train")) && <Action actions={f.actions} onDone={q.reload} />}
          </>
        )}
      </Async>
    </Page>
  );
}

function Action({ actions, onDone }: { actions: F["actions"]; onDone: () => void }) {
  const { slug } = useWs();
  const { t } = useI18n();
  const tools = ["ver_pipeline", ...Object.keys(actions)];
  const [tool, setTool] = useState("criar_ia");
  const [args, setArgs] = useState(JSON.stringify(EXAMPLES.criar_ia, null, 2));
  const [reason, setReason] = useState("");
  const [out, setOut] = useState<{ simulated: boolean; result?: string; would_send?: unknown } | null>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const pick = (x: string) => {
    setTool(x);
    setArgs(JSON.stringify(EXAMPLES[x] ?? {}, null, 2));
    setOut(null);
    setErr(null);
  };
  const send = async () => {
    setErr(null);
    setOut(null);
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(args || "{}");
    } catch {
      setErr(new ApiError(422, "JSON inválido"));
      return;
    }
    const clean = Object.fromEntries(Object.entries(parsed).filter(([, v]) => v !== ""));
    setBusy(true);
    try {
      setOut(await api(`/w/${slug}/ai/tools/${tool}`, { method: "POST", body: { arguments: clean, reason } }));
      onDone();
    } catch (e) {
      setErr(e as ApiError);
    } finally {
      setBusy(false);
    }
  };
  const meta = actions[tool];
  return (
    <div className="card page">
      <h2>{t("action")}</h2>
      <p className="muted small" style={{ margin: 0 }}>Nada sai daqui sem passar pelo modo da integração, kill switch e seu papel. Tudo fica na auditoria.</p>
      <div className="row">
        <select aria-label={t("action")} style={{ width: 240 }} value={tool} onChange={(e) => pick(e.target.value)}>
          {tools.map((x) => <option key={x}>{x}</option>)}
        </select>
        {meta && <span className="small muted">{meta.permission} · risco {meta.risk}</span>}
      </div>
      <label>{t("arguments")}<textarea style={{ fontFamily: "monospace", minHeight: 110 }} value={args} onChange={(e) => setArgs(e.target.value)} /></label>
      <label>{t("reason")}<input value={reason} onChange={(e) => setReason(e.target.value)} /></label>
      <div><button className="btn" disabled={busy || reason.trim().length < 3} onClick={send}>{busy ? t("running") : t("send")} <Icon name="arrow" size={16} /></button></div>
      {err && (err.status === 409 ? <div className="notice bad" role="alert">{err.message}</div> : <ErrorBox e={err} />)}
      {out && (out.simulated ? <div className="notice">{t("simulated")}<pre>{JSON.stringify(out.would_send, null, 2)}</pre></div>
        : <div className="notice ok"><pre>{out.result}</pre></div>)}
    </div>
  );
}
