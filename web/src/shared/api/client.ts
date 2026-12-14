// The only module that knows the backend URL, error shapes and retry policy.
// Feature code calls typed functions built on these helpers — never `fetch` directly.

export const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8791";

export class ApiError extends Error {
  /** `data`: the structured error body, when the API sends one (e.g. places it couldn't find). */
  constructor(public status: number, message: string, public data?: Record<string, unknown>) {
    super(message);
  }
}

async function toError(res: Response): Promise<ApiError> {
  let message = `${res.status} ${res.statusText}`;
  let data: Record<string, unknown> | undefined;
  try {
    const body = await res.json();
    if (typeof body?.detail === "string") message = body.detail;
    else if (Array.isArray(body?.detail)) message = body.detail.map((d: { msg: string }) => d.msg).join("; ");
    else if (body?.detail && typeof body.detail.message === "string") {
      message = body.detail.message;
      data = body.detail;
    }
  } catch {
    /* non-JSON error body */
  }
  return new ApiError(res.status, message, data);
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** GET with retries on network errors and 5xx (safe: GETs are idempotent). */
export async function apiGet<T>(path: string, retries = 2): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    try {
      const res = await fetch(API_BASE + path, { cache: "no-store" });
      if (res.ok) return (await res.json()) as T;
      if (res.status < 500 || attempt >= retries) throw await toError(res);
    } catch (e) {
      if (e instanceof ApiError || attempt >= retries) {
        throw e instanceof ApiError ? e : new ApiError(0, "Can't reach the planner API — is it running on " + API_BASE + "?");
      }
    }
    await sleep(400 * 2 ** attempt);
  }
}

/** POST without retries (creating a plan twice would duplicate work). */
export async function apiPost<T>(path: string, body: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(API_BASE + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Can't reach the planner API — is it running on " + API_BASE + "?");
  }
  if (!res.ok) throw await toError(res);
  return (await res.json()) as T;
}

export function streamUrl(path: string): string {
  return API_BASE + path;
}

/** POST that answers with server-sent events (EventSource can only GET). Calls onEvent per event until the stream ends. */
export async function apiStream(
  path: string,
  body: unknown,
  onEvent: (event: string, data: unknown) => void,
  signal?: AbortSignal,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch(API_BASE + path, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify(body),
      signal,
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") return;
    throw new ApiError(0, "Can't reach the planner API — is it running on " + API_BASE + "?");
  }
  if (!res.ok || !res.body) throw await toError(res);
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += value;
    let cut: number;
    while ((cut = buf.indexOf("\n\n")) !== -1) {
      const block = buf.slice(0, cut);
      buf = buf.slice(cut + 2);
      let event = "message";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (data.length) onEvent(event, JSON.parse(data.join("\n")));
    }
  }
}
