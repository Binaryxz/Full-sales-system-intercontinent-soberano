import { Link } from "react-router-dom";
import { useWs } from "../App";
import { Async, Badge, Page, useApi } from "../ui";

type Item = { id: string; titulo: string; estado: "ok" | "atencao" | "falta"; detalhe: string; link: string; acao: string };
const ROTULO = { ok: "pronto", atencao: "falta um passo", falta: "falta" } as const;
const KIND = { ok: "ok", atencao: "warn", falta: "bad" } as const;

export default function Inicio() {
  const { slug } = useWs();
  const q = useApi<{ itens: Item[]; prontos: number; total: number }>(`/w/${slug}/inicio`);
  return (
    <Page k="inicio" title="Começar o dia" art={null} eyebrow="O que falta para o sistema trabalhar"
      lead="Resolva de cima para baixo. Cada linha leva direto para onde se resolve.">
      <Async q={q}>
        {(d) => (
          <>
            <div className="small muted" style={{ marginBottom: 12 }} role="status">{d.prontos} de {d.total} prontos.</div>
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
