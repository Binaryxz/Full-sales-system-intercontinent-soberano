import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, ApiError } from "./api";
import { useI18n } from "./i18n";

export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const load = useCallback(() => {
    if (!path) return;
    setLoading(true);
    setError(null);
    api<T>(path)
      .then(setData)
      .catch((e) => setError(e instanceof ApiError ? e : new ApiError(0, String(e))))
      .finally(() => setLoading(false));
  }, [path]);
  useEffect(load, [load]);
  return { data, error, loading, reload: load };
}

export function Async<T>({ q, children, isEmpty }: { q: ReturnType<typeof useApi<T>>; children: (d: T) => ReactNode; isEmpty?: (d: T) => boolean }) {
  const { t } = useI18n();
  if (q.loading && !q.data) return <div className="state" role="status">{t("loading")}</div>;
  if (q.error) return <ErrorBox e={q.error} retry={q.reload} />;
  if (!q.data) return null;
  if (isEmpty?.(q.data)) return <div className="state">{t("empty")}</div>;
  return <>{children(q.data)}</>;
}

export function ErrorBox({ e, retry }: { e: ApiError; retry?: () => void }) {
  const { t } = useI18n();
  if (e.status === 403) return <div className="state forbidden">{t("forbidden")}</div>;
  if (e.status === 404) return <div className="state">{t("notfound")}</div>;
  return (
    <div className="state error" role="alert">
      <strong>{t("error")}</strong>: {e.status === 0 ? t("network") : e.message}
      {retry && <button className="btn ghost" onClick={retry}>{t("retry")}</button>}
    </div>
  );
}

export function Badge({ v, kind }: { v: string; kind?: string }) {
  return <span className={`badge b-${kind ?? v}`}>{v}</span>;
}

export function Page({ k, title, actions, children, art, top, eyebrow, lead }: { k?: string; title: string; actions?: ReactNode; children: ReactNode; art?: "heart" | "rings" | "wave" | null; top?: ReactNode; eyebrow?: string; lead?: ReactNode }) {
  const { t } = useI18n();
  const src = art === null ? null : art === "heart" ? "/hero-heart.png" : art === "wave" ? "/ornament-wave.png" : "/ornament.png";
  return (
    <section className="page">
      <header className="hero">
        <div>
          {(eyebrow || k) && <div className="eyebrow">{eyebrow ?? t(`e_${k}`)}</div>}
          <h1>{title}<span className="dot">.</span></h1>
          {(lead || k) && <p className="lead">{lead ?? t(`l_${k}`)}</p>}
          {actions && <div className="row actions">{actions}</div>}
        </div>
        {src && <img className={`art${art === "heart" ? " big" : ""}`} src={src} alt="" />}
      </header>
      {top}
      {children}
    </section>
  );
}

/** Revelação ao rolar, como no binaryxz.com: cartões e tabelas entram com blur + subida quando aparecem. */
export function useReveal() {
  useEffect(() => {
    if (typeof IntersectionObserver === "undefined" || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    const io = new IntersectionObserver((ents) => ents.forEach((e) => {
      if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); }
    }), { rootMargin: "0px 0px -6% 0px" });
    const scan = () => {
      let i = 0;
      document.querySelectorAll<HTMLElement>("main .card:not([data-rv]), main .tablewrap:not([data-rv]), main .vcard:not([data-rv])").forEach((el) => {
        el.dataset.rv = "1";
        const r = el.getBoundingClientRect();
        if (r.top < window.innerHeight && r.bottom > 0) return; // já visível: não pisca
        el.classList.add("reveal");
        el.style.setProperty("--d", `${Math.min(i++, 6) * 0.06}s`);
        io.observe(el);
      });
    };
    const mo = new MutationObserver(scan);
    mo.observe(document.body, { childList: true, subtree: true });
    scan();
    return () => { mo.disconnect(); io.disconnect(); };
  }, []);
}

/** Linha de tendência simples (SVG) para séries diárias. */
export function Spark({ values, label }: { values: number[]; label: string }) {
  if (values.length < 2) return <div className="small muted">sem série ainda</div>;
  const max = Math.max(...values, 1);
  const w = 300, h = 64;
  const pts = values.map((v, i) => [(i / (values.length - 1)) * w, h - 4 - (v / max) * (h - 8)]);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
  return (
    <svg className="spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label={label}>
      <path className="a" d={`${d} L${w},${h} L0,${h} Z`} />
      <path className="l" d={d} />
    </svg>
  );
}
