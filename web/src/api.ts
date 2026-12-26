/** The server's contract, and the only code that talks to it. */

export type Level =
  | "inside_order" | "inside_alert" | "unknown" | "evacuation_nearby" | "fire_nearby" | "nothing_found";
export type Place = { label: string; lat: number; lon: number; exact: boolean };
export type Near = {
  ref: string; name: string; status: string; km: number; size: string | null; issuer: string | null; url: string;
};
export type Situation = {
  place: Place; level: Level; headline: string; notices: string[]; radius_km: number; as_of: string;
  fires: Near[]; evacuations: Near[];
};
export type Step = { id: string; text: string; when: "now" | "next" | "prepare"; link: string };
export type Hop = { tier: string; model: string; why: string; ms: number; usd: number; usd_estimated: boolean; error: string | null };
export type Ui =
  | { type: "situation"; situation: Situation }
  | { type: "focus"; refs: string[] }
  | { type: "plan"; place: string; level: Level; steps: Step[] }
  | { type: "message"; place: string; text: string }
  | { type: "watch"; situation: Situation }
  | { type: "source"; topic: string; text: string; link: string };
export type Answer = {
  type: "answer"; text: string; cited: string[]; follow_ups: string[]; situation: Situation | null;
  written_by: "model" | "records"; route: Hop[]; usd: number;
};
export type AskEvent = { type: "step"; tool: string; args: Record<string, unknown> } | { type: "ui"; ui: Ui } | Answer;
export type FeatureProps = {
  ref: string; layer: "fires" | "perimeters" | "evacuations"; name: string; status: string; size: string | null;
  updated: string | null; issuer: string | null; url: string; of_note: boolean;
};
export type MapData = {
  source: string; taken_at: string; taken_at_text: string;
  layers: Record<"fires" | "perimeters" | "evacuations", { state: "ok" | "stale" | "unavailable"; count: number }>;
  features: GeoJSON.Feature<GeoJSON.Geometry, FeatureProps>[];
};
export type Health = { source: string; ai: boolean };

export class ApiError extends Error {
  constructor(message: string, readonly candidates: Place[] = []) { super(message); }
}

async function failure(response: Response): Promise<ApiError> {
  const detail = (await response.json().catch(() => null))?.detail;
  if (typeof detail === "string") return new ApiError(detail);
  if (detail?.message) return new ApiError(detail.message, detail.candidates);
  return new ApiError("FireLens could not answer. Try again, or check EmergencyInfoBC.");
}

async function request<T>(path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError("FireLens is unreachable. Check your connection, or EmergencyInfoBC.");
  }
  if (!response.ok) throw await failure(response);
  return response.json() as Promise<T>;
}

export const getHealth = () => request<Health>("/api/health");
export const getMap = () => request<MapData>("/api/map");
export const checkPlace = (where: { place: string } | { point: Place }) => request<Situation>("/api/situation", where);
export const getPlan = (point: Place, needs: string[]) =>
  request<{ steps: Step[]; message: string; level: Level }>("/api/plan", { point, needs });

/** Split a server-sent-event buffer into whole events and the unfinished rest. */
export function takeEvents(buffer: string): [AskEvent[], string] {
  const parts = buffer.split("\n\n");
  const rest = parts.pop() ?? "";
  return [parts.filter((p) => p.startsWith("data: ")).map((p) => JSON.parse(p.slice(6)) as AskEvent), rest];
}

export async function ask(
  body: { session: string; question: string; pin: Place | null; saved: Place[] },
  onEvent: (event: AskEvent) => void, signal: AbortSignal,
): Promise<void> {
  const response = await fetch("/api/ask", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal,
  });
  if (!response.ok || !response.body) throw await failure(response);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "", answered = false;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    const [events, rest] = takeEvents(buffer + value);
    buffer = rest;
    for (const event of events) { answered ||= event.type === "answer"; onEvent(event); }
  }
  if (!answered) throw new ApiError("The answer was cut off. Ask again, or check EmergencyInfoBC.");
}
