import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { takeEvents, type Situation } from "./api";
import { App } from "./App";
import { Counts, Gaps } from "./cards";
import { changes, loadSaved, report } from "./saved";

const shown = vi.hoisted(() => ({ focus: null as { refs: string[] } | null }));
vi.mock("./Map", () => ({
  FireMap: ({ onPin, picking, focus }: { onPin: (p: object) => void; picking?: string; focus: { refs: string[] } | null }) => {
    shown.focus = focus;
    return <>
      <button onClick={() => onPin({ label: "your pin", lat: 49.77, lon: -119.75, exact: true })}>drop pin</button>
      {picking && <p>{picking}</p>}
    </>;
  },
}));

const fire = { ref: "fire:1", name: "Ridge", status: "Being Held", km: 9, size: "10 ha", issuer: null, url: "https://x.ca" };
const base: Situation = {
  place: { label: "Kelowna", lat: 49.9, lon: -119.5, exact: false }, level: "fire_nearby", headline: "There are wildfire records near Kelowna.",
  status: "Fire nearby", act: "", covering: "", nearest: "Ridge, 9.0 km",
  notices: ["Official records can lag."], radius_km: 50, as_of: "2026-08-14T17:00:00Z", as_of_text: "Aug 14, 2026, 10:00 B.C. time", fires: [fire], evacuations: [],
};
const order: Situation = { ...base, level: "inside_order", status: "Evacuation order", act: "Leave now.",
  covering: "An evacuation order from Drill District covers Kelowna.", headline: "An order means leave now." };
const burning = { type: "Feature", geometry: { type: "Point", coordinates: [-119.6, 49.8] },
  properties: { ref: "fire:1", layer: "fires", name: "Ridge", status: "Out of Control", size: "10 ha", updated: null, issuer: null, url: "https://x.ca", of_note: false } };
const ordered = { ref: "evac:1", name: "Ridge Wildfire", status: "Order", km: 0, size: null, issuer: "Drill District", url: "https://x.ca/notice" };
const zone = { type: "Feature", geometry: { type: "Point", coordinates: [-119.5, 49.9] },
  properties: { ...burning.properties, ref: "evac:1", layer: "evacuations", status: "Order", updated: "Aug 14, 2026, 08:10 B.C. time" } };
const map = { source: "drill", taken_at: "2026-08-14T17:00:00Z", taken_at_text: "Aug 14", features: [burning, zone],
  layers: { fires: { state: "ok", count: 1 }, perimeters: { state: "ok", count: 0 }, evacuations: { state: "unavailable", count: 0 } } };

let events: object[] = [];
let place: Situation = base;
let boards = true;
let live: ReadableStream<Uint8Array> | null = null; // a stream the test writes to as it goes
const sse = (e: object) => `data: ${JSON.stringify(e)}\n\n`;
beforeEach(() => {
  place = base;
  events = [];
  boards = true;
  live = null;
  vi.stubGlobal("fetch", vi.fn(async (path: string) => {
    if (path === "/api/ask") return new Response(live ?? events.map(sse).join(""));
    const body = {
      "/api/health": { source: "drill", ai: true, boards }, "/api/map": map, "/api/situation": place,
      "/api/plan": { level: "inside_order", message: "An order.", steps: [] },
    }[path];
    return Response.json(body);
  }));
});
afterEach(() => { cleanup(); localStorage.clear(); vi.unstubAllGlobals(); });

const submit = (q: string) => {
  fireEvent.change(screen.getAllByRole("textbox").at(-1)!, { target: { value: q } });
  fireEvent.click(screen.getByRole("button", { name: /^(Check|Ask)$/ }));
};
const follows = (first: Element, then: Element) => !!(first.compareDocumentPosition(then) & Node.DOCUMENT_POSITION_FOLLOWING);
const hop = { tier: "main", model: "mistralai/mistral-5-flash", why: "answer", ms: 900, usd: 0.001, usd_estimated: false, error: null };
const answer = { type: "answer", text: "Please **leave**.", cited: [], follow_ups: ["Where do I go?"], situation: order, written_by: "model", route: [], usd: 0 };

test("takeEvents keeps a partial event for the next chunk", () => {
  const [got, rest] = takeEvents('data: {"type":"step","tool":"a","args":{}}\n\ndata: {"ty');
  expect(got).toHaveLength(1);
  expect(rest).toBe('data: {"ty');
});

test("changes reports what matters, most serious first", () => {
  expect(changes(base, base)).toEqual([]);
  const worse = { ...order, fires: [{ ...fire, status: "Out of Control", size: "90 ha" }, { ...fire, ref: "fire:2", name: "New" }] };
  expect(changes(base, worse)).toEqual([
    "Now inside an evacuation order", "Ridge went from Being Held to Out of Control", "Ridge went from 10 ha to 90 ha", "New: New, Being Held, 9 km away"]);
  expect(changes(order, { ...order, level: "unknown", fires: [] })).toEqual(["Official records could not be checked"]);
  expect(changes(base, { ...base, level: "nothing_found", fires: [] })).toEqual(["No longer listed within 50 km: Ridge"]);
});

const evac = { ...ordered, ref: "evac:2", km: 8 };
const beside: Situation = { ...base, level: "evacuation_nearby", status: "Evacuation area nearby", evacuations: [evac] };

test("a record that could not be read is not news that it has gone", () => {
  const quiet: Situation = { ...base, level: "nothing_found", status: "No wildfire order or alert found", fires: [] };
  expect(changes(beside, { ...beside, fires: [], gaps: { fires: "unavailable" } })).toEqual([]);
  expect(changes(base, { ...quiet, gaps: { fires: "unreadable" } })).toEqual(["Could not be checked, as some records are missing: Ridge"]);
  expect(changes(base, { ...quiet, gaps: { perimeters: "unavailable" } })).toEqual(["Could not be checked, as some records are missing: Ridge"]);
  expect(changes({ ...quiet, gaps: { fires: "unreadable" } }, base)).toEqual(["Now listed: Ridge, Being Held, 9 km away"]);
  const down: Situation = { ...quiet, level: "unknown", gaps: { evacuations: "unavailable" } };
  expect(changes(down, quiet)).toEqual(["Official records can be checked again: No wildfire order or alert found"]);
  expect(report(beside, { ...beside, fires: [], gaps: { fires: "unavailable" } })).toEqual(["The wildfire records could not be checked"]);
});

test("evacuation areas are compared one by one, orders first", () => {
  const alert = { ...evac, status: "Alert" }, far = { ...alert, ref: "evac:3", issuer: "Border District", km: 30 };
  expect(changes(base, beside)).toEqual(["New: evacuation order from Drill District, 8 km away"]);
  expect(changes({ ...beside, evacuations: [alert] }, { ...beside, evacuations: [far, evac] })).toEqual([
    "An evacuation alert became an order: Drill District, 8 km away", "New: evacuation alert from Border District, 30 km away"]);
  expect(changes(beside, { ...beside, evacuations: [{ ...evac, km: 2 }] })).toEqual(["Closer: evacuation order from Drill District, 2 km away, was 8 km"]);
  expect(changes(beside, { ...beside, evacuations: [{ ...evac, km: 7.8 }] })).toEqual([]);
  expect(changes(beside, { ...order, evacuations: [{ ...evac, km: 0 }] })).toEqual(["Now inside an evacuation order"]);
  expect(changes({ ...order, evacuations: [ordered, evac] }, beside)).toEqual(["No longer inside a mapped evacuation area; one is still nearby"]);
  expect(changes(beside, base)).toEqual([
    "No longer beside a mapped evacuation area", "No longer listed within 50 km: evacuation order from Drill District"]);
});

test("a fire that came closer is news, unless the two distances were measured differently", () => {
  const near = { ...base, fires: [{ ...fire, km: 3 }] };
  expect(changes(base, near)).toEqual(["Closer: Ridge, 3 km away, was 9 km"]);
  expect(changes(near, base)).toEqual([]);
  expect(changes({ ...base, gaps: { perimeters: "unavailable" } }, near)).toEqual([]);
});

test("only what both checks covered is compared", () => {
  const far = { ...fire, ref: "fire:2", name: "Far", km: 120 };
  expect(changes({ ...base, radius_km: 150, fires: [fire, far] }, base)).toEqual([]);
  expect(changes({ ...base, radius_km: 15 }, { ...base, fires: [fire, { ...far, km: 40 }] })).toEqual([]);
});

test("official status comes before the model's words, and the checklist can be ticked", async () => {
  events = [
    { type: "step", tool: "make_plan", args: { place: "Kelowna" } },
    { type: "ui", ui: { type: "plan", place: "Kelowna", level: "inside_order", steps: [{ id: "leave", text: "Leave now.", when: "now", link: "https://x.ca" }] } },
    answer,
  ];
  render(<App />);
  submit("help");
  const headline = await screen.findByRole("heading", { name: order.act });
  const words = screen.getByText("leave");
  expect(follows(headline, words)).toBe(true);
  const box = screen.getByRole("checkbox", { name: "Leave now." }) as HTMLInputElement;
  fireEvent.click(box);
  expect(box.checked).toBe(true);
  expect(screen.getByRole("button", { name: "Where do I go?" })).toBeTruthy();
});

test("passages come once, after the checklist, closed when a place was checked and open when nothing else is there", async () => {
  const passage = { type: "ui", ui: { type: "source", topic: "Moving horses", text: "Go early.", link: "https://x.ca/horses" } };
  const plan = { type: "ui", ui: { type: "plan", place: "Kelowna", level: "inside_order", steps: [{ id: "leave", text: "Leave now.", when: "now", link: "https://x.ca" }] } };
  events = [{ type: "ui", ui: { type: "situation", situation: order } }, passage, plan, passage, { ...answer, route: [hop] }];
  render(<App />);
  submit("I have a horse in Kelowna");
  const topic = await screen.findByText("Moving horses");
  expect(follows(screen.getByRole("checkbox", { name: "Leave now." }), topic)).toBe(true);
  expect(topic.closest("details")!.open).toBe(false);
  expect(screen.getByText("Written by mistral-5-flash, facts from official records")).toBeTruthy();
  cleanup();
  events = [passage, { ...answer, situation: null, route: [hop] }];
  render(<App />);
  submit("How do I move a horse?");
  expect((await screen.findByText("Moving horses")).closest("details")!.open).toBe(true);
  expect(screen.getByText("Written by mistral-5-flash")).toBeTruthy(); // no record was read
});

test("a drill and a missing layer are always labelled", async () => {
  render(<App />);
  expect(await screen.findByText(/these fires are invented/)).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toContain("Evacuation records are unavailable");
});

test("saving needs the user, and a return visit shows the change", async () => {
  render(<App />);
  await screen.findByText(/fires are invented/);
  fireEvent.click(screen.getByText("drop pin"));
  vi.stubGlobal("prompt", () => "Home");
  place = { ...base, place: { ...base.place, label: "your pin" } };
  expect(loadSaved()).toEqual([]);
  fireEvent.click(await screen.findByRole("button", { name: "Save this place" }));
  await waitFor(() => expect(loadSaved()).toHaveLength(1));
  cleanup();
  place = order;
  render(<App />);
  expect(await screen.findByText(/Now inside an evacuation order/)).toBeTruthy();
});

test("a cut-off stream is an error, not an answer", async () => {
  events = [{ type: "step", tool: "check_place", args: { place: "Kelowna" } }];
  render(<App />);
  submit("hi");
  expect((await screen.findByText(/cut off/)).getAttribute("role")).toBe("alert");
});

test("the official line does not wait for the model, and is said once", async () => {
  let send!: (e: object) => void, end!: () => void;
  live = new ReadableStream({ start(c) { send = (e) => c.enqueue(new TextEncoder().encode(sse(e))); end = () => c.close(); } });
  const covered = { ...order, evacuations: [ordered] };
  render(<App />);
  await screen.findByText(/fires are invented/);
  submit("Do I need to leave?");
  send({ type: "step", tool: "check_place", args: { place: "Kelowna" } });
  expect(await screen.findByText("Looking up Kelowna")).toBeTruthy();
  send({ type: "ui", ui: { type: "situation", situation: covered } });
  const headline = await screen.findByRole("heading", { name: order.act });
  expect(screen.getByText("Evacuation order")).toBeTruthy();
  expect(screen.getByText(order.covering)).toBeTruthy();
  expect(screen.getByRole("link", { name: "Official notice" }).getAttribute("href")).toBe(ordered.url);
  expect(screen.getByText("Updated Aug 14, 2026, 08:10 B.C. time")).toBeTruthy();
  expect(screen.getByText(/You do not need to wait for the rest/)).toBeTruthy();
  expect(screen.getByText("Writing the answer")).toBeTruthy();
  send({ ...answer, lead: order.headline, situation: covered, text: "Use the route you are given." });
  end();
  const words = await screen.findByText("Use the route you are given.");
  expect(screen.getAllByText(order.covering)).toHaveLength(1);
  expect(screen.queryByText(order.headline)).toBeNull();
  expect(follows(headline, words)).toBe(true);
  expect(screen.queryByText(/You do not need to wait/)).toBeNull();
  expect(screen.queryByRole("list", { name: "Progress" })).toBeNull();
});

test("a place that could not be checked again is said in the server's words, above the answer", async () => {
  const text = "FireLens cannot check official records for 1 Main St right now.";
  events = [{ type: "ui", ui: { type: "unchecked", status: "Not checked", act: "Check EmergencyInfoBC.", text } }, { ...answer, situation: null, text: "It is 9 ha." }];
  render(<App />);
  submit("How big is it?");
  const words = await screen.findByText("It is 9 ha.");
  const card = screen.getByRole("region", { name: "Not checked" });
  expect(card.textContent).toContain(text);
  expect(screen.getByRole("heading", { name: "Check EmergencyInfoBC." })).toBeTruthy();
  expect(card.querySelector("a")!.getAttribute("href")).toContain("emergencyinfobc");
  expect(follows(card, words)).toBe(true);
});

test("a place that could not be checked again is brought into view when the server says so", async () => {
  let send!: (e: object) => void;
  live = new ReadableStream({ start(c) { send = (e) => c.enqueue(new TextEncoder().encode(sse(e))); } });
  const scrolled = vi.fn();
  Element.prototype.scrollIntoView = scrolled;
  try {
    render(<App />);
    submit("How big is it?");
    await screen.findByText("Reading your question");
    scrolled.mockClear();
    send({ type: "ui", ui: { type: "unchecked", status: "Not checked", act: "Check EmergencyInfoBC.", text: "Not this one." } });
    await screen.findByText("Not this one.");
    expect(scrolled).toHaveBeenCalled();
  } finally { delete (Element.prototype as Partial<Element>).scrollIntoView; }
});

test("a place outside any order gets no plate and no promise", async () => {
  events = [{ type: "ui", ui: { type: "situation", situation: base } }, { ...answer, situation: base }];
  render(<App />);
  submit("Kelowna?");
  expect(await screen.findByRole("heading", { name: base.headline })).toBeTruthy();
  expect(screen.queryByText(/do not need to wait/)).toBeNull();
  expect(screen.queryByRole("link", { name: /official notice|EmergencyInfoBC$/ })?.closest("section")).toBeFalsy();
  expect(screen.getByText("Official records can lag.")).toBeTruthy();
  expect(screen.getByText("Records from Aug 14, 2026, 10:00 B.C. time")).toBeTruthy();
});

test("an offer to build a board leads there", async () => {
  events = [{ type: "ui", ui: { type: "build", text: "six buildings" } }, answer];
  render(<App />);
  submit("I look after six buildings");
  await screen.findByText("leave");
  expect(screen.getByRole("link", { name: "Build a board" }).getAttribute("href")).toBe("/boards");
});

test("boards are offered only where the server has them", async () => {
  render(<App />);
  expect((await screen.findByRole("link", { name: "Boards" })).getAttribute("href")).toBe("/boards");
  expect(screen.getByRole("link", { name: /Looking after several buildings/ })).toBeTruthy();
  cleanup();
  boards = false;
  render(<App />);
  await screen.findByText(/fires are invented/);
  expect(screen.queryByRole("link", { name: /Boards|several buildings/ })).toBeNull();
});

test("a layer that could not be loaded is said to be unavailable, never counted", async () => {
  render(<App />);
  await screen.findByText(/fires are invented/);
  const now = screen.getByRole("region", { name: "On the map now" });
  expect(now.textContent).toContain("Evacuation records are unavailable");
  for (const name of ["Unavailable Evacuation orders", "Unavailable Evacuation alerts"])
    expect(screen.getByRole<HTMLButtonElement>("button", { name }).disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "1 Fire, 1 out of control" }));
  expect(shown.focus?.refs).toEqual(["fire:1"]);
});

test("places saved before this page still open", async () => {
  localStorage.setItem("firelens.saved.v1", JSON.stringify([{ source: "drill", seen: base }]));
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: /^KelownaNo change since/ }));
  expect(await screen.findByRole("heading", { name: base.headline })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Remove Kelowna" }));
  expect(loadSaved()).toEqual([]);
});

test("on a phone the checklist and the larger map wait behind a button", async () => {
  vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener() {}, removeEventListener() {} }));
  events = [{ type: "ui", ui: { type: "plan", place: "Kelowna", level: "inside_order", steps: [{ id: "leave", text: "Leave now.", when: "now", link: "https://x.ca" }] } }, answer];
  render(<App />);
  submit("help");
  await screen.findByText("leave");
  expect(screen.queryByRole("checkbox")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Checklist" }));
  expect(screen.getByRole("checkbox", { name: "Leave now." })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Checklist" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Larger map" }));
  fireEvent.click(screen.getByText("drop pin"));
  expect(screen.getByRole("button", { name: "Larger map" }).getAttribute("aria-expanded")).toBe("false");
});

test("a later turn about the same order is one slim line", async () => {
  const covered = { ...order, evacuations: [ordered] };
  events = [{ ...answer, situation: covered }];
  render(<App />);
  submit("Kelowna?");
  await screen.findByRole("heading", { name: order.act });
  submit("And now?");
  await waitFor(() => expect(screen.getAllByRole("link", { name: "Official notice" })).toHaveLength(2));
  expect(screen.getAllByRole("heading", { name: order.act })).toHaveLength(1);
  expect(screen.getAllByText(order.covering)).toHaveLength(1);
});

test("a new question stops the answer, clears the talk and starts a new session", async () => {
  let sent!: AbortSignal;
  const sessions: string[] = [];
  const answers = globalThis.fetch;
  vi.stubGlobal("fetch", vi.fn(async (path: string, init?: RequestInit) => {
    if (path !== "/api/ask") return answers(path, init);
    sessions.push(JSON.parse(init!.body as string).session);
    sent = init!.signal!;
    return new Response(new ReadableStream({ start() {} }));
  }));
  render(<App />);
  expect(screen.queryByRole("button", { name: "Start a new question" })).toBeNull();
  submit("Is Kelowna all right?");
  await waitFor(() => expect(sessions).toHaveLength(1));
  fireEvent.click(screen.getByRole("button", { name: "Start a new question" }));
  expect(sent.aborted).toBe(true);
  expect(screen.queryByText("Is Kelowna all right?")).toBeNull();
  expect(screen.getByRole("heading", { name: "Ask about any place in B.C." })).toBeTruthy();
  expect(document.activeElement).toBe(screen.getByRole("textbox"));
  submit("Again");
  await waitFor(() => expect(sessions).toHaveLength(2));
  expect(sessions[1]).not.toBe(sessions[0]);
});

test("drop a pin says where to click until it is cancelled or used", async () => {
  render(<App />);
  const tool = screen.getByRole("button", { name: "Drop a pin" });
  const note = () => screen.queryByText("Click the spot on the map to check it.");
  fireEvent.click(tool);
  expect(note()).toBeTruthy();
  expect(tool.getAttribute("aria-pressed")).toBe("true");
  fireEvent.keyDown(window, { key: "Escape" });
  expect(note()).toBeNull();
  fireEvent.click(tool);
  fireEvent.click(tool);
  expect(note()).toBeNull();
  fireEvent.click(tool);
  fireEvent.click(screen.getByText("drop pin"));
  expect(note()).toBeNull();
  expect(await screen.findByRole("heading", { name: base.headline })).toBeTruthy();
});

const keep = (seen: Situation) => localStorage.setItem("firelens.saved.v1", JSON.stringify([{ source: "drill", seen }]));
/** Answers one path differently; `null` is a server that fails, a promise one that has not answered yet. */
const answering = (path: string, reply: () => object | null | Promise<never>) => {
  const others = globalThis.fetch;
  vi.stubGlobal("fetch", vi.fn(async (p: string, init?: RequestInit) => {
    if (p !== path) return others(p, init);
    const body = await reply();
    return body ? Response.json(body) : Response.json({ detail: "Down." }, { status: 503 });
  }));
};
const row = () => screen.getByRole("list", { name: "Saved places" }).textContent;

test("a saved place says no change only once it has been checked", async () => {
  keep(base);
  let check: object | null | Promise<never> = new Promise<never>(() => {});
  answering("/api/situation", () => check);
  render(<App />);
  await screen.findByText(/fires are invented/);
  expect(row()).toBe("KelownaChecking");
  cleanup();
  check = null;
  render(<App />);
  await screen.findByText("Could not be checked");
  expect(row()).not.toContain("No change");
  check = base; // opening it looks again
  fireEvent.click(screen.getByRole("button", { name: /^Kelowna/ }));
  expect(await screen.findByText(/^No change since/)).toBeTruthy();
});

test("a saved place is not unchanged when the map, and so every check, failed", async () => {
  keep(base);
  answering("/api/map", () => null);
  render(<App />);
  expect(await screen.findByText("Could not be checked")).toBeTruthy();
});

test("a later failure takes back no change, and keeps a change already found", async () => {
  for (const [now, before, after] of [[base, /^No change since/, /^Could not be checked$/], [order, /^Now inside/, /^Now inside/]] as const) {
    keep(base);
    let down = false;
    answering("/api/situation", () => (down ? null : now));
    answering("/api/map", () => (down ? null : map));
    render(<App />);
    await screen.findByText(before);
    down = true;
    await act(async () => { document.dispatchEvent(new Event("visibilitychange")); await new Promise((r) => setTimeout(r, 20)); });
    expect(screen.getByText(after)).toBeTruthy();
    cleanup();
  }
});

test("a saved place says which records its check went without", async () => {
  keep(base);
  place = { ...base, fires: [], level: "evacuation_nearby", evacuations: [evac], gaps: { fires: "unavailable" } };
  render(<App />);
  expect((await screen.findByText(/^New: evacuation order/)).textContent).toBe("New: evacuation order from Drill District, 8 km away, and 1 more");
  fireEvent.click(screen.getByRole("button", { name: /^Kelowna/ })); // seen now, but still not checked in full
  expect(await screen.findByText("The wildfire records could not be checked")).toBeTruthy();
});

test("a place saved from a wider search is compared at the usual distance from then on", async () => {
  keep({ ...base, radius_km: 150, fires: [fire, { ...fire, ref: "fire:2", name: "Far", km: 120 }] });
  render(<App />);
  expect(await screen.findByText(/^No change since/)).toBeTruthy();
  await waitFor(() => expect(loadSaved()[0]!.seen).toEqual(base));
});

test("records that could not be read are said on the map page", () => {
  const layer = { state: "ok" as const, count: 1 };
  const data = { ...map, features: [], layers: { fires: layer, perimeters: layer, evacuations: { ...layer, unread: 2 } } };
  render(<Gaps data={data} />);
  expect(screen.getByRole("alert").textContent).toBe("2 evacuation record(s) could not be read and are not shown.");
  cleanup();
  render(<Counts data={data} error="" onShow={() => {}} />); // one of the two may be an order, so there is no zero to show
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "Unknown Evacuation orders" }).disabled).toBe(true);
  expect(screen.getByRole("button", { name: "0 Fires, 0 out of control" })).toBeTruthy();
  cleanup();
  render(<Gaps data={{ ...data, layers: { ...data.layers, evacuations: layer } }} />);
  expect(screen.queryByRole("alert")).toBeNull();
});

const offer = { id: "pack", text: "Pack a bag.", why: "Ridge is 9 km away.", ref: "fire:1", action: "plan", label: "Build checklist", link: "https://x.ca/pack", needs: ["pets"], chosen_by: "code" };
const keepIt = { ...offer, id: "save", text: "Save this place.", action: "save", label: "Save", needs: [] };
const tellThem = { ...offer, id: "tell", text: "Tell family.", why: "Another reason.", action: "message", label: "Draft message", needs: [] };
/** Answers `/api/suggestions` in turn, the last reply again after that, and keeps what was sent. */
const suggesting = (...replies: (object | null | Promise<never>)[]) => {
  const sent: { points: { label: string }[]; question: string; have: string[]; radius_km: number }[] = [];
  const others = globalThis.fetch;
  vi.stubGlobal("fetch", vi.fn(async (p: string, init?: RequestInit) => {
    if (p !== "/api/suggestions") return others(p, init);
    sent.push(JSON.parse(init!.body as string));
    const body = await replies[Math.min(sent.length, replies.length) - 1];
    return body ? Response.json(body) : Response.json({ detail: "Down." }, { status: 503 });
  }));
  return sent;
};
const steps = () => screen.queryByRole("region", { name: "Next steps" });
const posted = (path: string) => vi.mocked(globalThis.fetch).mock.calls.filter(([p]) => p === path).length;

test("next steps come after the answer, which never waits for them", async () => {
  events = [{ ...answer, situation: base, text: "Ridge is being held." }];
  const sent = suggesting(new Promise<never>(() => {}));
  render(<App />);
  submit("Kelowna? I have a dog");
  expect(await screen.findByText("Ridge is being held.")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Where do I go?" })).toBeTruthy();
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(steps()).toBeNull();
  expect(sent[0]).toEqual({ points: [base.place], radius_km: 50, question: "Kelowna? I have a dog", have: [] });
});

test("nothing is asked for while the answer is being written, or when no place was checked", async () => {
  let send!: (e: object) => void;
  live = new ReadableStream({ start(c) { send = (e) => c.enqueue(new TextEncoder().encode(sse(e))); } });
  const sent = suggesting({ level: base.level, suggestions: [offer] });
  render(<App />);
  submit("Kelowna?");
  send({ type: "ui", ui: { type: "situation", situation: base } });
  await screen.findByText("Writing the answer");
  expect(sent).toHaveLength(0);
  send({ ...answer, situation: null, text: "Done." });
  await screen.findByText("Pack a bag.");
  cleanup();
  live = null;
  events = [{ ...answer, situation: null, text: "Hello." }];
  render(<App />);
  submit("Hi");
  await screen.findByText("Hello.");
  expect(sent).toHaveLength(1);
});

test("only what a model chose is labelled AI-chosen, and a reason shared with the row above is said once", async () => {
  events = [{ ...answer, situation: base }];
  suggesting({ level: base.level, suggestions: [offer, { ...keepIt, chosen_by: "model" }] });
  render(<App />);
  submit("Kelowna?");
  await screen.findByText("Pack a bag.");
  expect([...steps()!.querySelectorAll("li")].map((x) => x.textContent!.includes("AI-chosen"))).toEqual([false, true]);
  expect(screen.getAllByText(offer.why)).toHaveLength(1);
});

test("a suggestion does nothing until it is tapped", async () => {
  events = [{ ...answer, situation: base }];
  const sent = suggesting({ level: base.level, suggestions: [offer, keepIt, tellThem] });
  render(<App />);
  submit("Kelowna?");
  await screen.findByText("Pack a bag.");
  expect(loadSaved()).toEqual([]);
  expect(posted("/api/plan")).toBe(0);
  const press = (name: string) => fireEvent.click([...steps()!.querySelectorAll("button")].find((b) => b.textContent === name)!);
  press("Save");
  expect(loadSaved().map((s) => s.seen.place.label)).toEqual(["Kelowna"]);
  expect([...steps()!.querySelectorAll("button")].find((b) => b.textContent === "Saved")!.disabled).toBe(true);
  press("Build checklist");
  await waitFor(() => expect(screen.queryByText("Pack a bag.")).toBeNull());
  const body = vi.mocked(globalThis.fetch).mock.calls.find(([p]) => p === "/api/plan")![1]!.body as string;
  expect(JSON.parse(body)).toMatchObject({ needs: ["pets"] });
  press("Draft message");
  expect(await screen.findByRole("heading", { name: "Message about Kelowna" })).toBeTruthy();
  expect(screen.queryByText("Tell family.")).toBeNull();
  expect(sent).toHaveLength(1);
  submit("And now?");
  await waitFor(() => expect(sent).toHaveLength(2));
  expect(sent[1]!.have).toEqual(["plan", "message", "save"]);
});

test("under an order the actions are links, and 911 is a call", async () => {
  events = [{ ...answer, situation: order }];
  suggesting({ level: "inside_order", suggestions: [
    { ...offer, id: "leave", text: "Leave now, by the route given.", action: "open", label: "Notice", needs: [] },
    { ...offer, id: "help", text: "Call 911 if you cannot.", action: "call", label: "Call 911", needs: [] }] });
  render(<App />);
  submit("Kelowna?");
  await screen.findByText("Leave now, by the route given.");
  const links = [...steps()!.querySelectorAll("a")];
  expect(links.map((a) => a.getAttribute("href"))).toEqual([offer.link, "tel:911"]);
  expect(follows(screen.getByRole("heading", { name: order.act }), links[0]!)).toBe(true);
});

test("a suggestion that does not match the status shown is left out, unless it is an order's", async () => {
  events = [{ ...answer, situation: base }];
  const sent = suggesting({ level: "nothing_found", suggestions: [offer] }, { level: "inside_order", suggestions: [{ ...offer, text: "Leave now." }] });
  render(<App />);
  submit("Kelowna?");
  await waitFor(() => expect(sent).toHaveLength(1));
  await act(async () => {});
  expect(steps()).toBeNull();
  submit("And now?");
  expect(await screen.findByText("Leave now.")).toBeTruthy();
});

test("when suggestions fail the page says nothing about it", async () => {
  events = [{ ...answer, situation: base }];
  const sent = suggesting(null);
  render(<App />);
  submit("Kelowna?");
  await waitFor(() => expect(sent).toHaveLength(1));
  await act(async () => {});
  expect(steps()).toBeNull();
  expect(screen.queryByText("Down.")).toBeNull();
  expect(screen.getByRole("button", { name: "Checklist" })).toBeTruthy();
});

test("a pin gets next steps too, only the newest turn shows them, and an order seen earlier is sent along", async () => {
  const away = { ...order, place: { label: "Peachland", lat: 49.77, lon: -119.73, exact: false } };
  events = [{ type: "ui", ui: { type: "situation", situation: base } }, { type: "ui", ui: { type: "situation", situation: away } }, { ...answer, situation: base }];
  const sent = suggesting({ level: "inside_order", suggestions: [offer] });
  render(<App />);
  submit("Kelowna or Peachland?");
  await screen.findByText("Pack a bag.");
  place = { ...base, place: { label: "your pin", lat: 49.77, lon: -119.75, exact: true } };
  fireEvent.click(screen.getByText("drop pin"));
  await waitFor(() => expect(sent).toHaveLength(2));
  await waitFor(() => expect(screen.getAllByText("Pack a bag.")).toHaveLength(1));
  expect(sent.map((s) => s.points.map((p) => p.label))).toEqual([["Peachland", "Kelowna"], ["your pin", "Peachland", "Kelowna"]]);
  expect(sent[1]!.question).toBe("");
});

test("earlier places travel with the next question, without pins or saved places, and clear on a new question", async () => {
  const home: Situation = { ...base, place: { label: "1 Drill Rd, West Kelowna, BC", lat: 49.86, lon: -119.6, exact: true } };
  const asked: { earlier?: { label: string }[] }[] = [];
  const others = globalThis.fetch;
  vi.stubGlobal("fetch", vi.fn(async (p: string, init?: RequestInit) => {
    if (p === "/api/ask") {
      asked.push(JSON.parse(init!.body as string));
      return new Response(events.map(sse).join(""));
    }
    return others(p, init);
  }));
  events = [
    { type: "ui", ui: { type: "situation", situation: base } },
    { type: "ui", ui: { type: "situation", situation: home } },
    { ...answer, situation: null },
  ];
  render(<App />);
  submit("Check 1 Drill Rd and Kelowna");
  await screen.findByText("Please", { exact: false });
  fireEvent.click(screen.getByRole("button", { name: "Save this place" }));
  place = { ...base, place: { label: "your pin", lat: 49.77, lon: -119.75, exact: true } };
  fireEvent.click(screen.getByText("drop pin"));
  await screen.findByText("Official records can lag.");
  events = [{ ...answer, situation: base }];
  submit("How big is the fire?");
  await waitFor(() => expect(asked).toHaveLength(2));
  expect(asked[0]!.earlier).toEqual([]);
  expect(asked[1]!.earlier?.map((p) => p.label)).toEqual([home.place.label]);
  fireEvent.click(screen.getByRole("button", { name: "Start a new question" }));
  submit("Fresh start");
  await waitFor(() => expect(asked).toHaveLength(3));
  expect(asked[2]!.earlier).toEqual([]);
});

test("a card and next steps cannot contradict each other for the same address", async () => {
  const homePlace = { label: "1 Drill Rd, West Kelowna, BC", lat: 49.86, lon: -119.6, exact: true };
  const homeOrder: Situation = { ...order, place: homePlace, covering: `An evacuation order from Drill District covers ${homePlace.label}.` };
  events = [{ type: "ui", ui: { type: "situation", situation: { ...base, place: homePlace } } }, { ...answer, situation: { ...base, place: homePlace } }];
  const sent = suggesting(
    { level: base.level, suggestions: [offer] },
    { level: "inside_order", situation: homeOrder, suggestions: [{ ...offer, id: "leave", text: "Leave now, using the route given.", action: "open", label: "Official notice", needs: [] }] },
  );
  render(<App />);
  submit("Check 1 Drill Rd");
  await waitFor(() => expect(sent).toHaveLength(1));
  // Even if feeds tick into an order between /api/ask (Not checked) and /api/suggestions (Leave now), the order card replaces Not checked and shows first.
  events = [
    { type: "ui", ui: { type: "unchecked", status: "Not checked", act: "Check EmergencyInfoBC.", text: `FireLens cannot check official records for ${homePlace.label} right now.` } },
    { type: "ui", ui: { type: "situation", situation: base } },
    { ...answer, situation: base, text: "Kelowna has fires nearby." },
  ];
  submit("Anything near Kelowna?");
  await screen.findByText("Leave now, using the route given.");
  expect(screen.getByRole("heading", { name: "Leave now." })).toBeTruthy();
  expect(screen.queryByRole("region", { name: "Not checked" })).toBeNull();
  const card = screen.getAllByRole("region", { name: `Official status for ${homePlace.label}` }).at(-1)!;
  expect(card.className).toContain("inside_order");
  const kelowna = screen.getByRole("region", { name: "Official status for Kelowna" });
  expect(follows(card, kelowna)).toBe(true);
});

test("an order card comes before Not checked, and both come before a non-urgent place card", async () => {
  const west = { ...order, place: { label: "West Kelowna", lat: 49.86, lon: -119.6, exact: false } };
  events = [
    { type: "ui", ui: { type: "situation", situation: west } },
    { type: "ui", ui: { type: "unchecked", status: "Not checked", act: "Check EmergencyInfoBC.", text: "FireLens cannot check 1 Drill Rd right now." } },
    { type: "ui", ui: { type: "situation", situation: base } },
    { ...answer, situation: west, text: "West Kelowna is under an order." },
  ];
  render(<App />);
  submit("Anything near Kelowna?");
  const orderCard = await screen.findByRole("region", { name: "Official status for West Kelowna" });
  const uncheckedCard = screen.getByRole("region", { name: "Not checked" });
  const kelownaCard = screen.getByRole("region", { name: "Official status for Kelowna" });
  expect(follows(orderCard, uncheckedCard)).toBe(true);
  expect(follows(uncheckedCard, kelownaCard)).toBe(true);
});

