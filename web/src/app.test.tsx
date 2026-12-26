import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { takeEvents, type Situation } from "./api";
import { App } from "./App";
import { changes, loadSaved } from "./saved";

vi.mock("./Map", () => ({
  FireMap: ({ onPin }: { onPin: (p: object) => void }) =>
    <button onClick={() => onPin({ label: "your pin", lat: 49.77, lon: -119.75, exact: true })}>drop pin</button>,
}));

const fire = { ref: "fire:1", name: "Ridge", status: "Being Held", km: 9, size: "10 ha", issuer: null, url: "https://x.ca" };
const base: Situation = {
  place: { label: "Kelowna", lat: 49.9, lon: -119.5, exact: false }, level: "fire_nearby", headline: "There are wildfire records near Kelowna.",
  status: "Fire nearby", act: "", covering: "", nearest: "Ridge, 9.0 km",
  notices: ["Official records can lag."], radius_km: 50, as_of: "2026-08-14T17:00:00Z", as_of_text: "Aug 14, 2026, 10:00 B.C. time", fires: [fire], evacuations: [],
};
const order: Situation = { ...base, level: "inside_order", headline: "An order means leave now." };
const burning = { type: "Feature", geometry: { type: "Point", coordinates: [-119.6, 49.8] },
  properties: { ref: "fire:1", layer: "fires", name: "Ridge", status: "Out of Control", size: "10 ha", updated: null, issuer: null, url: "https://x.ca", of_note: false } };
const ordered = { ref: "evac:1", name: "Ridge Wildfire", status: "Order", km: 0, size: null, issuer: "Drill District", url: "https://x.ca/notice" };
const zone = { type: "Feature", geometry: { type: "Point", coordinates: [-119.5, 49.9] },
  properties: { ...burning.properties, ref: "evac:1", layer: "evacuations", status: "Order", updated: "Aug 14, 2026, 08:10 B.C. time" } };
const map = { source: "drill", taken_at: "2026-08-14T17:00:00Z", taken_at_text: "Aug 14", features: [burning, zone],
  layers: { fires: { state: "ok", count: 1 }, perimeters: { state: "ok", count: 0 }, evacuations: { state: "unavailable", count: 0 } } };

let events: object[] = [];
let place: Situation = base;
let live: ReadableStream<Uint8Array> | null = null; // a stream the test writes to as it goes
const sse = (e: object) => `data: ${JSON.stringify(e)}\n\n`;
beforeEach(() => {
  place = base;
  events = [];
  live = null;
  vi.stubGlobal("fetch", vi.fn(async (path: string) => {
    if (path === "/api/ask") return new Response(live ?? events.map(sse).join(""));
    const body = {
      "/api/health": { source: "drill", ai: true }, "/api/map": map, "/api/situation": place,
      "/api/plan": { level: "inside_order", message: "An order.", steps: [] },
    }[path];
    return Response.json(body);
  }));
});
afterEach(() => { cleanup(); localStorage.clear(); vi.unstubAllGlobals(); });

const submit = (q: string) => {
  fireEvent.change(screen.getByRole("textbox"), { target: { value: q } });
  fireEvent.click(screen.getByRole("button", { name: /^(Check|Ask)$/ }));
};
const follows = (first: Element, then: Element) => !!(first.compareDocumentPosition(then) & Node.DOCUMENT_POSITION_FOLLOWING);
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
  expect(changes(base, { ...base, level: "nothing_found", fires: [] })[1]).toContain("No longer listed as active: Ridge");
});

test("official status comes before the model's words, and the checklist can be ticked", async () => {
  events = [
    { type: "step", tool: "make_plan", args: { place: "Kelowna" } },
    { type: "ui", ui: { type: "plan", place: "Kelowna", level: "inside_order", steps: [{ id: "leave", text: "Leave now.", when: "now", link: "https://x.ca" }] } },
    answer,
  ];
  render(<App />);
  submit("help");
  const headline = await screen.findByText(order.headline);
  const words = screen.getByText("leave");
  expect(follows(headline, words)).toBe(true);
  const box = screen.getByRole("checkbox", { name: "Leave now." }) as HTMLInputElement;
  fireEvent.click(box);
  expect(box.checked).toBe(true);
  expect(screen.getByRole("button", { name: "Where do I go?" })).toBeTruthy();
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
  const headline = await screen.findByRole("heading", { name: order.headline });
  expect(screen.getByRole("link", { name: "Open the official notice" }).getAttribute("href")).toBe(ordered.url);
  expect(screen.getByText("Updated Aug 14, 2026, 08:10 B.C. time")).toBeTruthy();
  expect(screen.getByText(/You do not need to wait for the rest/)).toBeTruthy();
  expect(screen.getByText("Writing the answer")).toBeTruthy();
  send({ ...answer, lead: order.headline, situation: covered, text: "Use the route you are given." });
  end();
  const words = await screen.findByText("Use the route you are given.");
  expect(screen.getAllByText(order.headline)).toHaveLength(1);
  expect(follows(headline, words)).toBe(true);
  expect(screen.queryByText(/You do not need to wait/)).toBeNull();
  expect(screen.queryByRole("list", { name: "Progress" })).toBeNull();
});

test("a place outside any order gets no plate and no promise", async () => {
  events = [{ type: "ui", ui: { type: "situation", situation: base } }, { ...answer, situation: base }];
  render(<App />);
  submit("Kelowna?");
  expect(await screen.findByRole("heading", { name: base.headline })).toBeTruthy();
  expect(screen.queryByText(/do not need to wait/)).toBeNull();
  expect(screen.queryByRole("link", { name: /official notice|EmergencyInfoBC$/ })?.closest("section")).toBeFalsy();
  expect(screen.getByText("Official records can lag.")).toBeTruthy();
  expect(screen.getByText("Records from Aug 14, 2026, 10:00 B.C. time.")).toBeTruthy();
});

test("an offer to build a board leads there", async () => {
  events = [{ type: "ui", ui: { type: "build", text: "six buildings" } }, answer];
  render(<App />);
  submit("I look after six buildings");
  await screen.findByText("leave");
  expect(screen.getByRole("link", { name: "Build a board" }).getAttribute("href")).toBe("/boards");
});

test("a layer that could not be loaded is said to be unavailable, never counted", async () => {
  render(<App />);
  await screen.findByText(/fires are invented/);
  const now = screen.getByRole("heading", { name: "On the map now" }).closest("section")!;
  expect(now.textContent).toContain("1 active fire, 1 of them out of control.");
  expect(now.textContent).toContain("Evacuation records are unavailable");
  expect(now.textContent).not.toMatch(/\d+ (evacuation order|alert)/);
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
  fireEvent.click(screen.getByRole("button", { name: "See what to do" }));
  expect(screen.getByRole("checkbox", { name: "Leave now." })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "See what to do" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Larger map" }));
  fireEvent.click(screen.getByText("drop pin"));
  expect(screen.getByRole("button", { name: "Larger map" }).getAttribute("aria-expanded")).toBe("false");
});
