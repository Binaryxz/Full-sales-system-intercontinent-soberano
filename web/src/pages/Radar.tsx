import { useEffect, useMemo, useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { useWs } from "../App";
import { useI18n } from "../i18n";
import { Icon } from "../icons";
import { Async, Badge, ErrorBox, Page, useApi } from "../ui";

type Level = number | null;
type Source = { id: string; kind: string; url: string; active: boolean; last_checked_at: string | null; last_status: string | null; last_changed_at: string | null };
type Comp = {
  id: string; name: string; website: string | null; category: string; products: string[]; markets: string[];
  country: string | null; instagram: string | null; priority: boolean; pricing: Record<string, string | number>;
  status: "suggested" | "tracked" | "archived"; price_note: string | null; notes: string | null; sources: Source[];
  changes_30d: number; last_changed_at: string | null;
  capabilities?: Record<string, { level: number; evidence: string | null; evidence_url: string | null }>;
};
type Gap = { key: string; product: string; label: string; area: string; weight: number; our_level: Level; our_evidence: string | null; gap: number;
  ahead: { competitor: string; competitor_id: string; status: string; level: number; evidence: string | null; evidence_url: string | null }[] };
type Overview = { products: Record<string, string>; capabilities: { key: string; product: string; label: string; our_level: Level }[];
  competitors: Comp[]; gaps: Gap[]; unassessed: Gap[]; counts: Record<string, number>; self: Comp | null };
type FeedItem = { id: string; type: "site" | "news" | "instagram"; at: string | null; competitor: string; competitor_id: string;
  title?: string; url?: string; outlet?: string; kind?: string; added?: number; removed?: number; diff?: string | null;
  summary?: string | null; error?: string | null; metrics?: Record<string, unknown> };
type Status = { scheduler: boolean; last_run: { started_at: string; finished_at: string | null; stats: Record<string, unknown> } | null;
  cadence_minutes: Record<string, number>; instagram_configured: boolean; news: string[]; ai_mode: string; ai_key_configured: boolean };
type Row = { verdict: string; binary: unknown; competitor: unknown };
type Analysis = { id: number; created_at: string; created_by: string; mode: string; model: string | null; narrative: string | null;
  comparison: { tally: Record<string, number>; product: (Row & { key: string; label: string; product: string; evidence: string | null })[];
    pricing: (Row & { item: string })[]; digital: (Row & { metric: string })[];
    markets: { binary_active: string[]; competitor: string[]; overlap: string[]; only_competitor: string[] };
    recent: { kind: string; title: string; url: string | null; outlet: string | null; at: string | null }[]; price_note: string | null } };

const LV = ["não tem", "básico", "completo", "referência"];
const lv = (n: Level) => (n === null || n === undefined ? "não avaliado" : `${n} · ${LV[n]}`);
const when = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString() : "—");
const host = (u: string | null) => { try { return u ? new URL(u).hostname.replace(/^www\./, "") : ""; } catch { return u ?? ""; } };
const VERDICT: Record<string, string> = { "Binary pior": "bad", "Binary melhor": "ok", empate: "neutral", "sem dado": "muted" };

export default function Radar() {
  const { slug, can } = useWs();
  const { t } = useI18n();
  const [tab, setTab] = useState<"gaps" | "comps" | "live">("gaps");
  const [product, setProduct] = useState<string>("");
  const [open, setOpen] = useState<string | null>(null);
  const q = useApi<Overview>(`/w/${slug}/radar${product ? `?product=${product}` : ""}`);
  const st = useApi<Status>(`/w/${slug}/radar/status`);
  const write = can("radar.write");
  return (
    <Page k="radar" title={t("radar")} art="rings"
      top={st.data && <StatusBar s={st.data} />}>
      <div className="row tabs" role="tablist">
        {([["gaps", "Onde estamos pior"], ["comps", "Concorrentes"], ["live", "Tempo real"]] as const).map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={`btn sm ${tab === k ? "" : "ghost"}`} onClick={() => setTab(k)}>{l}</button>
        ))}
        <select aria-label="Produto" value={product} onChange={(e) => setProduct(e.target.value)} style={{ width: "auto", marginLeft: "auto" }}>
          <option value="">Todos os produtos</option>
          {q.data && Object.entries(q.data.products).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      <Async q={q}>
        {(d) => (
          <>
            {tab === "gaps" && <Gaps d={d} onOpen={setOpen} />}
            {tab === "comps" && <Comps d={d} write={write} onOpen={setOpen} reload={q.reload} />}
            {tab === "live" && <Live slug={slug} onOpen={setOpen} />}
          </>
        )}
      </Async>
      {open && <Detail id={open} products={q.data?.products ?? {}} write={write} onClose={() => { setOpen(null); q.reload(); }} />}
    </Page>
  );
}

function StatusBar({ s }: { s: Status }) {
  return (
    <div className="notice" role="status" style={{ marginBottom: 18 }}>
      <Icon name="refresh" size={18} />
      <div className="small">
        Coleta automática: <strong>{s.scheduler ? "ligada" : "desligada (BX_RADAR_SCHEDULER)"}</strong>
        {" · "}notícias a cada {s.cadence_minutes.news} min, Instagram a cada {s.cadence_minutes.instagram} min, site a cada {Math.round(s.cadence_minutes.site / 60)} h
        {" · "}última rodada: {when(s.last_run?.finished_at ?? s.last_run?.started_at)}
        {" · "}Instagram: {s.instagram_configured ? "configurado" : "falta BX_RADAR_IG_USER_ID + token Meta"}
        {" · "}IA da análise: <Badge v={s.ai_mode} />{!s.ai_key_configured && s.ai_mode === "on" && " (sem chave)"}
      </div>
    </div>
  );
}

function Gaps({ d, onOpen }: { d: Overview; onOpen: (id: string) => void }) {
  return (
    <div className="grid two" style={{ alignItems: "start" }}>
      <div className="card">
        <div className="card-h"><h2>Onde estamos pior</h2><span className="small muted">peso × distância para o melhor concorrente</span></div>
        {!d.gaps.length ? <div className="state">Sem lacuna com evidência neste recorte.</div> : (
          <div className="tablewrap"><table>
            <thead><tr><th>Capacidade</th><th>Nós</th><th>Melhor concorrente</th><th>Gap</th></tr></thead>
            <tbody>{d.gaps.map((g) => (
              <tr key={g.key}>
                <td><div>{g.label}</div><div className="small muted">{d.products[g.product]} · {g.area} · peso {g.weight}</div>
                  {g.our_evidence && <div className="small muted">Nós: {g.our_evidence}</div>}</td>
                <td className="mono small">{lv(g.our_level)}</td>
                <td className="small">{g.ahead.slice(0, 3).map((a) => (
                  <div key={a.competitor_id}><button className="link" onClick={() => onOpen(a.competitor_id)}>{a.competitor}</button>{" "}
                    <span className="mono">{a.level}</span>{a.status === "suggested" && <span className="muted"> (sugerido)</span>}
                    {a.evidence && <span className="muted"> — {a.evidence}</span>}</div>))}
                  {g.ahead.length > 3 && <div className="muted">+{g.ahead.length - 3}</div>}</td>
                <td><Badge v={`-${g.gap}`} kind={g.gap >= 2 ? "bad" : "warn"} /></td>
              </tr>))}</tbody>
          </table></div>)}
      </div>
      <div className="card">
        <div className="card-h"><h2>A avaliar</h2></div>
        <p className="small muted">Concorrentes têm nível registrado, mas o nosso ainda não foi avaliado. Não conta como vantagem nem lacuna até um diretor registrar o nosso nível com evidência.</p>
        {d.unassessed.map((g) => (
          <div key={g.key} className="small" style={{ padding: "8px 0", borderBottom: "1px solid var(--line)" }}>
            <strong>{g.label}</strong> <span className="muted">· {d.products[g.product]}</span>
            <div className="muted">{g.ahead.slice(0, 3).map((a) => `${a.competitor} (${a.level})`).join(", ")}</div>
          </div>))}
        {!d.unassessed.length && <div className="state">Nada pendente.</div>}
      </div>
    </div>
  );
}

const PRODUCT_OPTIONS = ["fintech", "tech_ops", "agro", "ai", "retail", "sales_platform"];

function Comps({ d, write, onOpen, reload }: { d: Overview; write: boolean; onOpen: (id: string) => void; reload: () => void }) {
  const { slug } = useWs();
  const [filter, setFilter] = useState<"tracked" | "suggested" | "archived">("tracked");
  const [search, setSearch] = useState("");
  const [f, setF] = useState({ name: "", website: "", instagram: "", products: [] as string[] });
  const [err, setErr] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const list = useMemo(() => d.competitors.filter((c) => c.status === filter && c.name.toLowerCase().includes(search.toLowerCase())), [d, filter, search]);
  const add = async (e: FormEvent) => {
    e.preventDefault();
    setErr(null);
    try {
      await api(`/w/${slug}/radar/competitors`, { method: "POST", body: { name: f.name.trim(), website: f.website.trim() || null,
        instagram: f.instagram.trim() || null, products: f.products, status: "tracked" } });
      setF({ name: "", website: "", instagram: "", products: [] });
      reload();
    } catch (x) { setErr(x as ApiError); }
  };
  const act = async (c: Comp, how: "remove" | "track") => {
    if (how === "remove" && !window.confirm(`Remover ${c.name} do radar? A coleta para e o histórico fica guardado.`)) return;
    setBusy(c.id);
    setErr(null);
    try {
      if (how === "remove") await api(`/w/${slug}/radar/competitors/${c.id}`, { method: "DELETE" });
      else await api(`/w/${slug}/radar/competitors/${c.id}`, { method: "PATCH", body: { status: "tracked" } });
      reload();
    } catch (x) { setErr(x as ApiError); } finally { setBusy(null); }
  };
  return (
    <>
      {write && (
        <form className="card" onSubmit={add} style={{ marginBottom: 18 }}>
          <div className="card-h"><h2>Cadastrar concorrente</h2><span className="small muted">site, notícias e Instagram passam a ser monitorados</span></div>
          <div className="field-row">
            <label>Nome<input required maxLength={120} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
            <label>Site<input type="url" placeholder="https://…" value={f.website} onChange={(e) => setF({ ...f, website: e.target.value })} /></label>
            <label>Instagram<input placeholder="@perfil ou link" value={f.instagram} onChange={(e) => setF({ ...f, instagram: e.target.value })} /></label>
          </div>
          <fieldset className="row" style={{ border: 0, padding: 0, margin: "14px 0" }}>
            <legend className="small muted" style={{ marginBottom: 8 }}>Compete com</legend>
            {PRODUCT_OPTIONS.map((p) => (
              <label key={p} className="check" style={{ flexDirection: "row", alignItems: "center" }}>
                <input type="checkbox" checked={f.products.includes(p)}
                  onChange={(e) => setF({ ...f, products: e.target.checked ? [...f.products, p] : f.products.filter((x) => x !== p) })} />
                {d.products[p] ?? p}
              </label>))}
          </fieldset>
          <button className="btn" disabled={!f.name.trim()}>Cadastrar e monitorar <Icon name="arrow" size={16} /></button>
        </form>)}
      {err && <ErrorBox e={err} />}
      <div className="row" style={{ marginBottom: 12 }}>
        {(["tracked", "suggested", "archived"] as const).map((s) => (
          <button key={s} className={`btn sm ${filter === s ? "" : "ghost"}`} onClick={() => setFilter(s)}>
            {{ tracked: "Monitorados", suggested: "Sugeridos pela pesquisa", archived: "Removidos" }[s]} ({d.counts[s] ?? 0})
          </button>))}
        <input aria-label="Buscar" placeholder="Buscar…" value={search} onChange={(e) => setSearch(e.target.value)} style={{ maxWidth: 240, marginLeft: "auto" }} />
      </div>
      <div className="tablewrap"><table>
        <thead><tr><th>Concorrente</th><th>Produtos</th><th>Fontes</th><th>Última mudança</th><th /></tr></thead>
        <tbody>{list.map((c) => (
          <tr key={c.id}>
            <td><button className="link" onClick={() => onOpen(c.id)}><strong>{c.name}</strong></button>{c.priority && <> <Badge v="prioritário" kind="warn" /></>}
              <div className="small muted">{c.country ?? c.markets.join(", ")}</div></td>
            <td className="small">{c.products.map((p) => d.products[p] ?? p).join(", ")}</td>
            <td className="small">
              {c.website && <div><a href={c.website} target="_blank" rel="noreferrer noopener">{host(c.website)}</a></div>}
              {c.instagram && <div><a href={c.instagram} target="_blank" rel="noreferrer noopener">Instagram</a></div>}
              <div className="muted">{c.sources.filter((s) => s.active).length} fontes ativas</div></td>
            <td className="small">{when(c.last_changed_at)}{c.changes_30d > 0 && <div className="muted">{c.changes_30d} mudanças em 30 dias</div>}</td>
            <td>{write && c.status !== "archived" && <button className="btn ghost sm danger" disabled={busy === c.id} onClick={() => act(c, "remove")}>Remover</button>}
              {write && c.status !== "tracked" && <button className="btn ghost sm" disabled={busy === c.id} onClick={() => act(c, "track")}>Monitorar</button>}</td>
          </tr>))}
          {!list.length && <tr><td colSpan={5} className="state">Nenhum concorrente nesta lista.</td></tr>}
        </tbody>
      </table></div>
    </>
  );
}

function Live({ slug, onOpen }: { slug: string; onOpen: (id: string) => void }) {
  const [kind, setKind] = useState("");
  const q = useApi<{ items: FeedItem[] }>(`/w/${slug}/radar/feed?limit=80${kind ? `&kind=${kind}` : ""}`);
  useEffect(() => {
    const id = window.setInterval(() => { if (document.visibilityState === "visible") q.reload(); }, 30000);
    return () => window.clearInterval(id);
  }, [q.reload]);
  return (
    <>
      <div className="row" style={{ marginBottom: 12 }}>
        {[["", "Tudo"], ["news", "Notícias"], ["instagram", "Instagram"], ["site", "Site"]].map(([k, l]) => (
          <button key={k} className={`btn sm ${kind === k ? "" : "ghost"}`} onClick={() => setKind(k)}>{l}</button>))}
        <span className="small muted" style={{ marginLeft: "auto" }}>atualiza a cada 30 s</span>
      </div>
      <Async q={q} isEmpty={(d) => !d.items.length}>
        {(d) => (
          <div className="card">{d.items.map((i) => (
            <div key={i.id} style={{ padding: "12px 0", borderBottom: "1px solid var(--line)" }}>
              <div className="row small">
                <Badge v={i.type === "site" ? (i.error ? "erro" : "site") : i.type} kind={i.error ? "bad" : i.type === "news" ? "on" : undefined} />
                <button className="link" onClick={() => onOpen(i.competitor_id)}><strong>{i.competitor}</strong></button>
                <span className="muted">{when(i.at)}{i.outlet && ` · ${i.outlet}`}</span>
              </div>
              {i.type === "site" ? (
                i.error ? <div className="small muted">{i.url} — {i.error}</div> : <>
                  <div className="small">{i.kind}: <a href={i.url} target="_blank" rel="noreferrer noopener">{host(i.url ?? null)}</a> · +{i.added} / -{i.removed} linhas</div>
                  {i.summary && <div className="notice ok small" style={{ marginTop: 6 }}>{i.summary}</div>}
                  {i.diff && <details><summary className="small muted">ver diff</summary><pre>{i.diff}</pre></details>}
                </>
              ) : (
                <div className="small">{i.url ? <a href={i.url} target="_blank" rel="noreferrer noopener">{i.title || "(sem título)"}</a> : i.title}
                  {i.type === "instagram" && i.metrics && <span className="muted"> · {String(i.metrics.likes ?? 0)} curtidas, {String(i.metrics.comments ?? 0)} comentários</span>}</div>
              )}
            </div>))}</div>
        )}
      </Async>
    </>
  );
}

function Detail({ id, products, write, onClose }: { id: string; products: Record<string, string>; write: boolean; onClose: () => void }) {
  const { slug, can } = useWs();
  const q = useApi<Comp & { analysis: Analysis | null; feed: FeedItem[] }>(`/w/${slug}/radar/competitors/${id}`);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiError | null>(null);
  const [ig, setIg] = useState("");
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setErr(null);
    try { await fn(); q.reload(); } catch (x) { setErr(x as ApiError); } finally { setBusy(false); }
  };
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-label="Concorrente" style={{ width: "min(860px, 100%)" }}>
        <Async q={q}>
          {(c) => (
            <>
              <div className="eyebrow">{c.products.map((p) => products[p] ?? p).join(" · ")}</div>
              <h1>{c.name}<span style={{ color: "var(--mint)" }}>.</span> <Badge v={c.status} /></h1>
              <div className="small muted">{c.country ?? c.markets.join(", ")}{c.price_note && ` · ${c.price_note}`}</div>
              {c.notes && <pre className="small">{c.notes}</pre>}
              <div className="row">
                {write && c.status === "tracked" && <button className="btn sm" disabled={busy} onClick={() => run(() => api(`/w/${slug}/radar/competitors/${id}/check`, { method: "POST" }))}>Coletar agora</button>}
                {write && <button className="btn sm" disabled={busy} onClick={() => run(() => api(`/w/${slug}/radar/competitors/${id}/analysis`, { method: "POST" }))}>Gerar análise comparativa</button>}
                <button className="btn ghost sm" onClick={onClose}>Fechar</button>
              </div>
              {err && <ErrorBox e={err} />}
              {c.analysis && <AnalysisView a={c.analysis} products={products} />}
              {Object.keys(c.pricing ?? {}).length > 0 && !c.analysis && (
                <div className="card tight"><div className="term-h">Preços levantados</div>
                  <table><tbody>{Object.entries(c.pricing).map(([k, v]) => <tr key={k}><td className="mono small">{k}</td><td>{String(v)}</td></tr>)}</tbody></table></div>)}
              <div className="card tight">
                <div className="term-h">Fontes monitoradas</div>
                <table><tbody>{c.sources.map((s) => (
                  <tr key={s.id}><td className="small"><Badge v={s.kind} /> <a href={s.url.includes("gdeltproject") ? undefined : s.url} target="_blank" rel="noreferrer noopener">{s.kind === "news" ? "GDELT + feeds setoriais" : host(s.url)}</a></td>
                    <td className="small muted">{s.active ? when(s.last_checked_at) : "inativa"}</td><td className="small">{s.last_status ?? "aguardando"}</td></tr>))}</tbody></table>
                {write && c.status !== "archived" && (
                  <form className="row" style={{ marginTop: 10 }} onSubmit={(e) => { e.preventDefault(); run(() => api(`/w/${slug}/radar/competitors/${id}`, { method: "PATCH", body: { instagram: ig } })).then(() => setIg("")); }}>
                    <input aria-label="Instagram" placeholder="@perfil do Instagram" value={ig} onChange={(e) => setIg(e.target.value)} style={{ maxWidth: 260 }} />
                    <button className="btn ghost sm" disabled={!ig.trim() || busy}>{c.instagram ? "Trocar Instagram" : "Adicionar Instagram"}</button>
                  </form>)}
              </div>
              <div className="card tight">
                <div className="term-h">Linha do tempo</div>
                {!c.feed.length && <div className="small muted">Nada coletado ainda.</div>}
                {c.feed.slice(0, 15).map((i) => (
                  <div key={i.id} className="small" style={{ padding: "6px 0", borderBottom: "1px solid var(--line)" }}>
                    <Badge v={i.type} /> <span className="muted">{when(i.at)}</span>{" "}
                    {i.type === "site" ? (i.summary ?? `${i.kind}: +${i.added}/-${i.removed}`) : <a href={i.url} target="_blank" rel="noreferrer noopener">{i.title || "(sem título)"}</a>}
                  </div>))}
              </div>
              {!can("radar.write") && <div className="small muted">Seu papel só lê o radar.</div>}
            </>
          )}
        </Async>
      </aside>
    </>
  );
}

function Verdict({ v }: { v: string }) {
  return <span className={`badge b-${VERDICT[v] ?? "muted"}`}>{v}</span>;
}

function AnalysisView({ a, products }: { a: Analysis; products: Record<string, string> }) {
  const c = a.comparison;
  const fmt = (v: unknown) => (v === null || v === undefined ? "—" : String(v));
  return (
    <div className="card tight">
      <div className="card-h"><div className="term-h" style={{ margin: 0 }} data-testid="analysis">Análise comparativa · {when(a.created_at)}</div>
        <span className="small muted">IA: {a.mode}{a.model && ` (${a.model})`}</span></div>
      <div className="row" style={{ marginBottom: 10 }}>{Object.entries(c.tally).map(([k, n]) => <span key={k}><Verdict v={k} /> {n}</span>)}</div>
      {a.narrative ? <pre>{a.narrative}</pre> : <p className="small muted">Narrativa da IA desligada (integração radar_ai em off). Abaixo, só a comparação dos dados.</p>}
      <div className="term-h" style={{ marginTop: 14 }}>Produto</div>
      <table><thead><tr><th>Capacidade</th><th>Binary</th><th>Concorrente</th><th /></tr></thead>
        <tbody>{c.product.map((r) => (
          <tr key={r.key}><td className="small">{r.label}<div className="muted">{products[r.product]}{r.evidence && ` · ${r.evidence}`}</div></td>
            <td className="mono small">{lv(r.binary as Level)}</td><td className="mono small">{lv(r.competitor as Level)}</td><td><Verdict v={r.verdict} /></td></tr>))}</tbody></table>
      {c.pricing.length > 0 && <>
        <div className="term-h" style={{ marginTop: 14 }}>Preço</div>
        <table><thead><tr><th>Item</th><th>Binary</th><th>Concorrente</th><th /></tr></thead>
          <tbody>{c.pricing.map((r) => <tr key={r.item}><td className="mono small">{r.item}</td><td>{fmt(r.binary)}</td><td>{fmt(r.competitor)}</td><td><Verdict v={r.verdict} /></td></tr>)}</tbody></table>
        <p className="small muted">Preços da Binary vêm do cadastro "Binary XZ" no radar (campo de preços).</p></>}
      <div className="term-h" style={{ marginTop: 14 }}>Presença digital e mídia (30 dias)</div>
      <table><tbody>{c.digital.map((r) => <tr key={r.metric}><td className="mono small">{r.metric}</td><td>{fmt(r.binary)}</td><td>{fmt(r.competitor)}</td><td><Verdict v={r.verdict} /></td></tr>)}</tbody></table>
      <div className="term-h" style={{ marginTop: 14 }}>Mercados</div>
      <div className="small">Binary ativa: {c.markets.binary_active.join(", ") || "—"} · Concorrente: {c.markets.competitor.join(", ") || "—"} ·
        Sobreposição: <strong>{c.markets.overlap.join(", ") || "nenhuma"}</strong>{c.markets.only_competitor.length > 0 && ` · Só ele: ${c.markets.only_competitor.join(", ")}`}</div>
    </div>
  );
}
