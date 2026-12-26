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
  status: "Fire nearby", act: "", nearest: "Ridge, 9.0 km",
  notices: ["Official records can lag."], radius_km: 50, as_of: "2026-08-14T17:00:00Z", fires: [fire], evacuations: [],
};
const order: Situation = { ...base, level: "inside_order", headline: "An order means leave now." };
const map = { source: "drill", taken_at: "2026-08-14T17:00:00Z", taken_at_text: "Aug 14", features: [],
  layers: { fires: { state: "ok", count: 1 }, perimeters: { state: "ok", count: 0 }, evacuations: { state: "unavailable", count: 0 } } };

let events: object[] = [];
let place: Situation = base;
beforeEach(() => {
  place = base;
  vi.stubGlobal("fetch", vi.fn(async (path: string) => {
    if (path === "/api/ask") return new Response(events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join(""));
    const body = { "/api/health": { source: "drill", ai: true }, "/api/map": map, "/api/situation": place }[path];
    return Response.json(body);
  }));
});
afterEach(() => { cleanup(); localStorage.clear(); });

const submit = (q: string) => {
  fireEvent.change(screen.getByRole("textbox"), { target: { value: q } });
  fireEvent.click(screen.getByRole("button", { name: "Ask" }));
};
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
  expect(headline.compareDocumentPosition(words) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  const box = screen.getByRole("checkbox", { name: "Leave now." }) as HTMLInputElement;
  fireEvent.click(box);
  expect(box.checked).toBe(true);
  expect(screen.getByRole("button", { name: "Where do I go?" })).toBeTruthy();
});

test("a drill and a missing layer are always labelled", async () => {
  render(<App />);
  expect(await screen.findByText(/these fires are invented/)).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toContain("evacuations");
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
