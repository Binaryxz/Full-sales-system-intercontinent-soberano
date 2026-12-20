import { useWs } from "../App";
import { fmtDate, useI18n } from "../i18n";
import { Icon } from "../icons";
import { Async, Page, useApi } from "../ui";

type E = { id: number; at: string; actor: string; action: string; target: string | null; detail: unknown };

export default function Audit() {
  const { slug } = useWs();
  const { t, lang } = useI18n();
  const q = useApi<{ items: E[] }>(`/w/${slug}/audit?limit=300`);
  return (
    <Page k="audit" art="wave" title={t("audit")} actions={<button className="btn ghost sm" onClick={q.reload}><Icon name="refresh" size={16} /> {t("retry").split(" ")[0]}</button>}>
      <Async q={q} isEmpty={(d) => !d.items.length}>
        {(d) => (
          <div className="tablewrap">
            <table>
              <thead><tr><th>{t("when")}</th><th>{t("who")}</th><th>{t("what")}</th><th>{t("target")}</th><th>Detalhe</th></tr></thead>
              <tbody>
                {d.items.map((e) => (
                  <tr key={e.id}>
                    <td className="small" style={{ whiteSpace: "nowrap" }}>{fmtDate(e.at, lang)}</td>
                    <td className="small">{e.actor}</td>
                    <td><code>{e.action}</code></td>
                    <td className="small">{e.target}</td>
                    <td className="small muted">{e.detail ? JSON.stringify(e.detail) : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Async>
    </Page>
  );
}
