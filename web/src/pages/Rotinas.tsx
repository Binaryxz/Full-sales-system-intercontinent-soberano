import { useState } from "react";
import { useWs } from "../App";
import { useI18n } from "../i18n";
import { Async, Badge, Page, useApi } from "../ui";

type Rotina = { id: string; workspace: string; agente: string; origem: string; canal: string; quando: string; passos: string[]; travas: string[];
  metricas: string[]; regras_dono: string[]; funcionou: string[]; falhou: string[]; conflito?: string; plataforma: { estado: string; onde: string } };
type Req = { area: string; item: string; estado: string; evidencia: string };
const ESTADO: Record<string, string> = { portado: "ok", feito: "ok", parcial: "warn", so_leitura: "tracked", pendente: "bad" };
const ROT: Record<string, string> = { so_leitura: "só leitura" };

export default function Rotinas() {
  const { slug } = useWs();
  const { t } = useI18n();
  const q = useApi<{ versao: string; rotinas: Rotina[]; requisitos: Req[] }>(`/w/${slug}/rotinas`);
  const [aba, setAba] = useState<"rotinas" | "requisitos">("rotinas");
  const [aberta, setAberta] = useState<string | null>(null);
  return (
    <Page k="rotinas" title={t("rotinas")} art={null}>
      <Async q={q}>
        {(d) => (
          <>
            <div className="row tabs" role="tablist">
              <button role="tab" aria-selected={aba === "rotinas"} className={`btn sm ${aba === "rotinas" ? "" : "ghost"}`} onClick={() => setAba("rotinas")}>Rotinas dos agentes ({d.rotinas.length})</button>
              <button role="tab" aria-selected={aba === "requisitos"} className={`btn sm ${aba === "requisitos" ? "" : "ghost"}`} onClick={() => setAba("requisitos")}>Pedido × implementado ({d.requisitos.length})</button>
            </div>
            <p className="small muted">Versão {d.versao}. Extraído dos playbooks, aprendizados e código de cada repositório. Texto de playbook é registro; o que executa são as políticas da plataforma.</p>
            {aba === "rotinas" ? d.rotinas.map((r) => (
              <article key={r.id} className="card" style={{ marginBottom: 12 }}>
                <div className="row" style={{ justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
                  <div>
                    <div className="eyebrow">{r.canal}</div>
                    <h3 style={{ margin: "4px 0" }}>{r.agente}</h3>
                    <div className="small muted">{r.quando}</div>
                  </div>
                  <div><Badge v={ROT[r.plataforma.estado] ?? r.plataforma.estado} kind={ESTADO[r.plataforma.estado] ?? "muted"} /></div>
                </div>
                <div className="small" style={{ marginTop: 6 }}>Na plataforma: {r.plataforma.onde}</div>
                {r.conflito && <div className="notice" style={{ marginTop: 8 }}><strong>Conflito:</strong> {r.conflito}</div>}
                <button className="link small" onClick={() => setAberta(aberta === r.id ? null : r.id)}>{aberta === r.id ? "Fechar detalhes" : "Ver passo a passo"}</button>
                {aberta === r.id && (
                  <div className="grid" style={{ marginTop: 8 }}>
                    <Lista t="Passos" itens={r.passos} ordenada />
                    <Lista t="Travas (param tudo)" itens={r.travas} />
                    <Lista t="Regras do dono" itens={r.regras_dono} />
                    <Lista t="Métricas" itens={r.metricas} />
                    <Lista t="O que funcionou" itens={r.funcionou} />
                    <Lista t="O que falhou" itens={r.falhou} />
                    <div className="small muted" style={{ gridColumn: "1 / -1" }}>Origem: {r.origem}</div>
                  </div>
                )}
              </article>
            )) : (
              <div className="tablewrap"><table>
                <thead><tr><th>Área</th><th>Pedido no prompt mestre</th><th>Estado</th><th>Evidência</th></tr></thead>
                <tbody>{d.requisitos.map((x, i) => (
                  <tr key={i}><td>{x.area}</td><td>{x.item}</td><td><Badge v={ROT[x.estado] ?? x.estado} kind={ESTADO[x.estado] ?? "muted"} /></td><td className="small">{x.evidencia}</td></tr>
                ))}</tbody>
              </table></div>
            )}
          </>
        )}
      </Async>
    </Page>
  );
}

function Lista({ t, itens, ordenada }: { t: string; itens: string[]; ordenada?: boolean }) {
  if (!itens.length) return null;
  const L = ordenada ? "ol" : "ul";
  return <div><strong className="small">{t}</strong><L className="small" style={{ margin: "4px 0 0", paddingLeft: 18 }}>{itens.map((x, i) => <li key={i}>{x}</li>)}</L></div>;
}
