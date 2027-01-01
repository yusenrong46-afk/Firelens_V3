/** The server's contract, and the only code that talks to it. */

export type Level =
  | "inside_order" | "inside_alert" | "unknown" | "evacuation_nearby" | "fire_nearby" | "nothing_found";
export type Place = { label: string; lat: number; lon: number; exact: boolean };
export type Near = {
  ref: string; name: string; status: string; km: number; size: string | null; issuer: string | null; url: string;
};
export type Situation = {
  place: Place; level: Level; headline: string; notices: string[]; radius_km: number; as_of: string; as_of_text: string;
  status: string; act: string; covering: string; nearest: string; // the headline in parts; `covering` is empty outside an order or alert
  fires: Near[]; evacuations: Near[];
  gaps?: Partial<Record<keyof MapData["layers"], "unavailable" | "unreadable">>; // not in places saved before it was sent
};
export type Step = { id: string; text: string; when: "now" | "next" | "prepare"; link: string };
export type Hop = { tier: string; model: string; why: string; ms: number; usd: number; usd_estimated: boolean; error: string | null };
export type Ui =
  | { type: "situation"; situation: Situation }
  | { type: "focus"; refs: string[] }
  | { type: "plan"; place: string; level: Level; steps: Step[] }
  | { type: "message"; place: string; text: string }
  | { type: "watch"; situation: Situation }
  | { type: "source"; topic: string; text: string; link: string }
  | { type: "unchecked"; status: string; act: string; text: string } // places from earlier turns that could not be checked again
  | { type: "build"; text: string };
export type Answer = {
  type: "answer"; lead: string | null; text: string; cited: string[]; follow_ups: string[]; situation: Situation | null;
  written_by: "model" | "records"; route: Hop[]; usd: number;
};
/** A next step offered unasked, in the server's fixed words. `why` is the record behind it. Nothing happens without a tap. */
export type Suggestion = {
  id: string; text: string; why: string; ref: string | null; link: string; label: string;
  action: "open" | "call" | "plan" | "message" | "save"; needs: string[]; chosen_by: "code" | "model";
};
export type Have = "plan" | "message" | "save"; // done already for the place
export type AskEvent = { type: "step"; tool: string; args: Record<string, unknown> } | { type: "ui"; ui: Ui } | Answer;
export type FeatureProps = {
  ref: string; layer: "fires" | "perimeters" | "evacuations"; name: string; status: string; size: string | null;
  updated: string | null; issuer: string | null; url: string; of_note: boolean;
};
export type MapData = {
  source: string; taken_at: string; taken_at_text: string;
  layers: Record<"fires" | "perimeters" | "evacuations", { state: "ok" | "stale" | "unavailable"; count: number; unread?: number }>;
  features: GeoJSON.Feature<GeoJSON.Geometry, FeatureProps>[];
};
export type Health = { source: string; ai: boolean; boards: boolean }; // `boards`: this server has the database they need

// Boards: docs/BOARDS.md and server/firelens/board.py.
export type Spot = Place;
export type Person = { id: string; name: string; role: string; phone: string };
export type Site = { id: string; name: string; spot: Spot; detail: string; person: string | null };
export type Task = { id: string; text: string; site: string | null; person: string | null; done_at: string | null; done_by: string | null };
export type BlockType = "summary" | "sites" | "map" | "tasks" | "contacts" | "message" | "checklist" | "note";
export type Block = { id: string; type: BlockType; text: string };
export type Board = { title: string; people: Person[]; sites: Site[]; tasks: Task[]; blocks: Block[] };
/** In an operation, `person` and `site` take an id or an exact name; "" for person means nobody. */
export type Op =
  | { op: "set_title"; title: string }
  | { op: "add_person"; name: string; role?: string; phone?: string }
  | { op: "update_person"; person: string; name?: string; role?: string; phone?: string }
  | { op: "remove_person"; person: string }
  | { op: "add_site"; name: string; address?: string; detail?: string; person?: string; spot?: Spot }
  | { op: "update_site"; site: string; name?: string; address?: string; detail?: string; person?: string; spot?: Spot }
  | { op: "remove_site"; site: string }
  | { op: "add_task"; text: string; site?: string; person?: string }
  | { op: "update_task"; task: string; text?: string; person?: string; done?: boolean; done_by?: string }
  | { op: "remove_task"; task: string }
  | { op: "add_block"; type: BlockType; text?: string; position?: number }
  | { op: "update_block"; block: string; text: string }
  | { op: "move_block"; block: string; position: number }
  | { op: "remove_block"; block: string };
export type SiteView = { situation: Situation; steps: Step[]; message: string };
type Records = { source: string; as_of: string; as_of_text: string; sites: Record<string, SiteView> };
export type BoardView = Records & { id: string; role: "edit" | "view"; version: number; updated_at: string; board: Board };
export type Preview = Records & {
  type: "preview"; preview: string; draft: string; draft_token: string; board: Board; changes: string[]; note: string; usd: number;
};
export type Question = {
  type: "question"; draft: string; draft_token: string; note: string; sites: { name: string; address: string; candidates: Spot[] }[];
};
export type BuildEvent = { type: "step"; step: string } | Preview | Question | { type: "failed"; message: string };

export class ApiError extends Error {
  /** `status` is 0 when no answer came back at all. */
  constructor(message: string, readonly candidates: Place[] = [], readonly status = 0, readonly preview?: Preview) { super(message); }
}

async function failure(response: Response): Promise<ApiError> {
  const detail = (await response.json().catch(() => null))?.detail;
  const message = typeof detail === "string" ? detail : detail?.message;
  return new ApiError(message ?? "FireLens could not answer. Try again, or check EmergencyInfoBC.", detail?.candidates, response.status, detail?.preview);
}

type Send = { method?: string; body?: unknown; token?: string; signal?: AbortSignal };

/** A board's token travels only in this header, never in an address. */
async function send(path: string, { method, body, token, signal }: Send = {}): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(path, {
      method: method ?? (body === undefined ? "GET" : "POST"), signal, body: body === undefined ? undefined : JSON.stringify(body),
      headers: { ...(body === undefined ? {} : { "Content-Type": "application/json" }), ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError("FireLens is unreachable. Check your connection, or EmergencyInfoBC.");
  }
  if (!response.ok) throw await failure(response);
  return response;
}

const request = async <T>(path: string, body?: unknown, token?: string) => (await send(path, { body, token })).json() as Promise<T>;

export const getHealth = () => request<Health>("/api/health");
export const getMap = () => request<MapData>("/api/map");
export const checkPlace = (where: { place: string } | { point: Place }) => request<Situation>("/api/situation", where);
export const getPlan = (point: Place, needs: string[]) =>
  request<{ steps: Step[]; message: string; level: Level }>("/api/plan", { point, needs });

/** `points`: the place a turn is about, then the others in the conversation, as one of them may be under an order. */
export const getSuggestions = (body: { points: Place[]; radius_km: number; question: string; have: Have[] }) =>
  request<{ level: Level; situation?: Situation; suggestions: Suggestion[] }>("/api/suggestions", body);

const board = (id: string) => `/api/boards/${encodeURIComponent(id)}`;
export const createBoard = (title: string, ops: Op[]) => request<{ id: string; edit_token: string; version: number }>("/api/boards", { title, ops });
export const getBoard = (id: string, token: string) => request<BoardView>(board(id), undefined, token);
export const changeBoard = (id: string, token: string, version: number, ops: Op[]) => request<BoardView>(`${board(id)}/ops`, { version, ops }, token);
export const undoBoard = (id: string, token: string, version: number) => request<BoardView>(`${board(id)}/undo`, { version }, token);
export const newViewLink = (id: string, token: string) => request<{ view_token: string }>(`${board(id)}/view-link`, {}, token);
export const dropViewLink = async (id: string, token: string) => { await send(`${board(id)}/view-link`, { method: "DELETE", token }); };
export const deleteBoard = async (id: string, token: string) => { await send(board(id), { method: "DELETE", token }); };

/** Split a server-sent-event buffer into whole events and the unfinished rest. */
export function takeEvents<T = AskEvent>(buffer: string): [T[], string] {
  const parts = buffer.split("\n\n");
  const rest = parts.pop() ?? "";
  return [parts.filter((p) => p.startsWith("data: ")).map((p) => JSON.parse(p.slice(6)) as T), rest];
}

/** Post, and hand over events as they arrive. A stream that ends before its last event was cut off. */
async function stream<T extends { type: string }>(
  path: string, options: Send, last: T["type"][], cutOff: string, onEvent: (event: T) => void,
): Promise<void> {
  const response = await send(path, options);
  if (!response.body) throw new ApiError(cutOff);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "", finished = false;
  for (;;) {
    const { done, value } = await reader.read().catch((e: Error) => {
      throw e.name === "AbortError" ? e : new ApiError(cutOff);
    });
    if (done) break;
    const [events, rest] = takeEvents<T>(buffer + value);
    buffer = rest;
    for (const event of events) { finished ||= last.includes(event.type); onEvent(event); }
  }
  if (!finished) throw new ApiError(cutOff);
}

export const ask = (
  body: { session: string; question: string; pin: Place | null; saved: Place[]; earlier?: Place[] }, onEvent: (event: AskEvent) => void, signal: AbortSignal,
) => stream<AskEvent>("/api/ask", { body, signal }, ["answer"], "The answer was cut off. Ask again, or check EmergencyInfoBC.", onEvent);

const BUILT: BuildEvent["type"][] = ["preview", "question", "failed"];
const LOST = "That was cut off, and nothing was saved. Try again.";
/** Draft a new board, or changes to one when `board` is sent with its edit token. Nothing is saved until `approveBuild`. */
export const build = (
  body: { text: string; board?: string; version?: number }, token: string | undefined, onEvent: (event: BuildEvent) => void, signal: AbortSignal,
) => stream<BuildEvent>("/api/build", { body, token, signal }, BUILT, LOST, onEvent);
/** Answer a question (one of its candidates, or another address as text, by site name) or correct the draft in words. */
export const answerBuild = (
  draft: { draft: string; draft_token: string }, body: { choices?: Record<string, Spot | string>; text?: string },
  onEvent: (event: BuildEvent) => void, signal: AbortSignal,
) => stream<BuildEvent>(`/api/build/${encodeURIComponent(draft.draft)}/answer`, { body, token: draft.draft_token, signal }, BUILT, LOST, onEvent);
/** Save exactly the preview shown. If a later one is waiting, the 409 carries it as `ApiError.preview`. */
export const approveBuild = ({ draft, draft_token, preview }: Pick<Preview, "draft" | "draft_token" | "preview">) =>
  request<{ id: string; version: number; edit_token?: string }>(`/api/build/${encodeURIComponent(draft)}/approve`, { preview }, draft_token);
