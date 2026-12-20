import { Link } from "react-router-dom";
import { useWs } from "../App";
import { fmtDate, useI18n } from "../i18n";
import { Async, Badge, Page, useApi } from "../ui";

type Metric = { key: string; label: string; value: number; definition: string; window: string; source: string; updated_at: string };
type O = {
  metrics: Metric[];
  fronts_by_state: Record<string, number>;
  integrations: { integration: string; mode: string }[];
  active_kill_switches: number;
  daily_messages: { day: string; in: number; out: number }[];
  not_yet_measured: string[];
};

export default function Overview() {
  const { slug } = useWs();
  const { t, lang } = useI18n();
  const q = useApi<O>(`/w/${slug}/overview?days=14`);
  return (
    <Page title={t("overview")}>
      <Async q={q}>
        {(o) => (
          <>
            {o.active_kill_switches > 0 && (
              <div className="notice bad">
                {o.active_kill_switches} kill switch(es) — <Link to={`/w/${slug}/kill-switches`}>{t("kill")}</Link>
              </div>
            )}
            <div className="grid">
              {o.metrics.map((m) => (
                <div className="card metric" key={m.key} title={m.definition}>
                  <div className="l">{m.label}</div>
                  <div className="v">{m.value.toLocaleString(lang)}</div>
                  <div className="m">{m.definition}</div>
                  <div className="m">
                    {t("window")}: {m.window} · {t("source")}: {m.source} · {fmtDate(m.updated_at, lang)}
                  </div>
                </div>
              ))}
            </div>
            <div className="grid" style={{ gridTemplateColumns: "2fr 1fr" }}>
              <div className="card">
                <h2>{t("messages_per_day")}</h2>
                <Chart rows={o.daily_messages} />
              </div>
              <div className="card">
                <h2>{t("fronts")}</h2>
                <div className="row">
                  {Object.entries(o.fronts_by_state).map(([s, n]) => (
                    <span key={s}>
                      <Badge v={s} /> {n}
                    </span>
                  ))}
                </div>
                <h2 style={{ marginTop: 14 }}>{t("integrations")}</h2>
                <div className="row">
                  {o.integrations.map((i) => (
                    <span key={i.integration} className="small">
                      {i.integration} <Badge v={i.mode} />
                    </span>
                  ))}
                </div>
              </div>
            </div>
            <div className="card">
              <h2>{t("not_measured")}</h2>
              <div className="muted">{o.not_yet_measured.join(" · ")}</div>
            </div>
          </>
        )}
      </Async>
    </Page>
  );
}

function Chart({ rows }: { rows: { day: string; in: number; out: number }[] }) {
  const { t } = useI18n();
  if (!rows.length) return <div className="state">{t("empty")}</div>;
  const max = Math.max(1, ...rows.flatMap((r) => [r.in, r.out]));
  return (
    <>
      <div className="chart" role="img" aria-label={t("messages_per_day")}>
        {rows.map((r) => (
          <div className="day" key={r.day} title={`${r.day}: ${t("inbound")} ${r.in} · ${t("outbound")} ${r.out}`}>
            <i className="c-in" style={{ height: `${(r.in / max) * 100}%` }} />
            <i className="c-out" style={{ height: `${(r.out / max) * 100}%` }} />
          </div>
        ))}
      </div>
      <div className="legend">
        <span><i className="c-in" />{t("inbound")}</span>
        <span><i className="c-out" />{t("outbound")}</span>
      </div>
    </>
  );
}
