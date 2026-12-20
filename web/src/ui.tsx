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

export function Page({ k, title, actions, children, art, top }: { k?: string; title: string; actions?: ReactNode; children: ReactNode; art?: "heart" | "rings" | "wave" | null; top?: ReactNode }) {
  const { t } = useI18n();
  const src = art === null ? null : art === "heart" ? "/hero-heart.png" : art === "wave" ? "/ornament-wave.png" : "/ornament.png";
  return (
    <section className="page">
      <header className="hero">
        <div>
          {k && <div className="eyebrow">{t(`e_${k}`)}</div>}
          <h1>{title}<span className="dot">.</span></h1>
          {k && <p className="lead">{t(`l_${k}`)}</p>}
          {actions && <div className="row actions">{actions}</div>}
        </div>
        {src && <img className={`art${art === "heart" ? " big" : ""}`} src={src} alt="" />}
      </header>
      {top}
      {children}
    </section>
  );
}
