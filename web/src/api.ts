// Cliente da API: cookie HttpOnly de sessão (nunca token em URL ou storage) e cabeçalho CSRF nas mutações.
export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
    // sessão venceu no meio do uso: a App volta para o login em vez de deixar a tela parada
    if (status === 401) window.dispatchEvent(new Event("bx:sem-sessao"));
  }
}

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown } = {}): Promise<T> {
  const method = opts.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  if (method !== "GET") headers["X-BX-CSRF"] = "1";
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  let r: Response;
  try {
    r = await fetch(`/api${path}`, {
      method,
      headers,
      credentials: "same-origin",
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    });
  } catch {
    throw new ApiError(0, "network");
  }
  const text = await r.text();
  const data = text ? safeJson(text) : null;
  if (!r.ok) {
    const d = data?.detail;
    throw new ApiError(r.status, typeof d === "string" ? d : Array.isArray(d) ? d.map((x: any) => x.msg).join("; ") : d?.mensagem ? [d.mensagem, ...(d.avisos ?? [])].join(" · ") : r.statusText);
  }
  return data as T;
}

function safeJson(t: string): any {
  try {
    return JSON.parse(t);
  } catch {
    return null;
  }
}

export type Me = {
  email: string;
  name: string;
  superadmin?: boolean;
  workspaces: { slug: string; name: string; is_demo: boolean; role: string; permissions: string[] }[];
};

// Upload de arquivo (multipart): mesmo cookie de sessão e cabeçalho CSRF; sem Content-Type manual (o navegador define o boundary).
export async function upload<T = any>(path: string, fields: Record<string, string | Blob | Blob[]>): Promise<T> {
  const fd = new FormData();
  for (const [k, v] of Object.entries(fields)) for (const x of Array.isArray(v) ? v : [v]) fd.append(k, x);
  let r: Response;
  try {
    r = await fetch(`/api${path}`, { method: "POST", headers: { Accept: "application/json", "X-BX-CSRF": "1" }, credentials: "same-origin", body: fd });
  } catch {
    throw new ApiError(0, "network");
  }
  const text = await r.text();
  const data = text ? safeJson(text) : null;
  if (!r.ok) {
    const d = data?.detail;
    throw new ApiError(r.status, typeof d === "string" ? d : Array.isArray(d) ? d.map((x: any) => x.msg).join("; ") : d?.mensagem ? [d.mensagem, ...(d.avisos ?? [])].join(" · ") : r.statusText);
  }
  return data as T;
}

// POST multipart que responde em SSE (text/event-stream): chama onEvent a cada `data:`; erro HTTP vira ApiError.
export async function stream(path: string, fields: Record<string, string | Blob | Blob[]>, onEvent: (ev: any) => void): Promise<void> {
  const fd = new FormData();
  for (const [k, v] of Object.entries(fields)) for (const x of Array.isArray(v) ? v : [v]) fd.append(k, x);
  let r: Response;
  try {
    r = await fetch(`/api${path}`, { method: "POST", headers: { Accept: "text/event-stream", "X-BX-CSRF": "1" }, credentials: "same-origin", body: fd });
  } catch {
    throw new ApiError(0, "network");
  }
  if (!r.ok || !r.body) {
    const data = safeJson(await r.text());
    const d = data?.detail;
    throw new ApiError(r.status, typeof d === "string" ? d : Array.isArray(d) ? d.map((x: any) => x.msg).join("; ") : r.statusText);
  }
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const bloco = buf.slice(0, i); buf = buf.slice(i + 2);
      for (const linha of bloco.split("\n")) if (linha.startsWith("data: ")) onEvent(JSON.parse(linha.slice(6)));
    }
  }
}
