import { Link } from "react-router-dom";
import { Icon, type IconName } from "../icons";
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

const MICON: Record<string, IconName> = { accounts: "grid", people: "users", inbound: "arrow", outbound: "play", human_share: "users", waiting: "history", suppressed: "power", consents: "shield" };
const SHORTCUTS: [string, string, IconName][] = [["fronts", "fronts", "fronts"], ["catalog", "catalog", "book"], ["ai", "ai", "sparkle"], ["kill-switches", "kill", "power"]];

export default function Overview() {
  const { slug } = useWs();
  const { t, lang } = useI18n();
  const q = useApi<O>(`/w/${slug}/overview?days=14`);
  return (
    <Page k="overview" title={t("overview")} art="heart"
      actions={<>
        <Link className="btn" to={`/w/${slug}/fronts`}>{t("fronts")} <Icon name="arrow" size={16} /></Link>
        <Link className="btn ghost" to={`/w/${slug}/plays`}>{t("plays")} <Icon name="arrow" size={16} /></Link>
      </>}>
      <Async q={q}>
        {(o) => (
          <>
            {o.active_kill_switches > 0 && (
              <div className="notice bad"><Icon name="power" size={18} />
                {o.active_kill_switches} kill switch(es) — <Link to={`/w/${slug}/kill-switches`}>{t("kill")}</Link>
              </div>
            )}
            <div className="grid">
              {o.metrics.map((m) => (
                <div className="card metric" key={m.key} title={m.definition}>
                  <span className="ic"><Icon name={MICON[m.key] ?? "grid"} /></span>
                  <div className="l">{m.label}</div>
                  <div className="v">{m.value.toLocaleString(lang)}</div>
                  <div className="m">{m.definition}</div>
                  <div className="src">{m.window} · {m.source} · {fmtDate(m.updated_at, lang)}</div>
                </div>
              ))}
            </div>
            <div className="grid two">
              <div className="card">
                <div className="card-h"><h2>{t("messages_per_day")}</h2><span className="badge">14d</span></div>
                <Chart rows={o.daily_messages} />
              </div>
              <div className="card">
                <h2>{t("shortcuts")}</h2>
                <div className="list" style={{ marginTop: 16 }}>
                  {SHORTCUTS.map(([path, key, icon]) => (
                    <Link key={path} to={`/w/${slug}/${path}`} style={{ textDecoration: "none" }}>
                      <span style={{ color: "var(--mint)" }}><Icon name={icon} /></span>
                      <span style={{ flex: 1 }}><div className="t">{t(key)}</div><div className="d">{t(`l_${key}`).split(".")[0]}.</div></span>
                      <Icon name="arrow" size={18} />
                    </Link>
                  ))}
                </div>
              </div>
            </div>
            <div className="grid two">
              <div className="card">
                <h2>{t("fronts")}</h2>
                <div className="row" style={{ marginTop: 14 }}>
                  {Object.entries(o.fronts_by_state).map(([s, n]) => (
                    <span key={s} className="row" style={{ gap: 6 }}><Badge v={s} /> <span className="mono">{n}</span></span>
                  ))}
                </div>
              </div>
              <div className="card">
                <h2>{t("integrations")}</h2>
                <div className="row" style={{ marginTop: 14 }}>
                  {o.integrations.map((i) => (
                    <span key={i.integration} className="badge" title={i.mode}>{i.integration} · <b className={`b-${i.mode}`} style={{ border: 0, background: "none" }}>{i.mode}</b></span>
                  ))}
                </div>
              </div>
            </div>
            <div className="card">
              <div className="card-h"><h2>{t("not_measured")}</h2><span className="badge">{o.not_yet_measured.length} pendentes</span></div>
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
