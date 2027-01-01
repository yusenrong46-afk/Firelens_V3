import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { BoardView, Level, Near, Preview, Question, SiteView, Situation } from "../api";
import { Boards } from "./Boards";
import { news, offView, ordered } from "./lib";

// What is only for paper is in the page too, hidden.
configure({ defaultIgnore: "script, style, [hidden] *" });

type Pinned = { sites: { id: string; n: number; name: string }[]; onSite?: (id: string) => void; onView?: (hidden: string[]) => void; children?: ReactNode };
vi.mock("../Map", () => ({
  FireMap: ({ sites, onSite, onView, children }: Pinned) => <div>
    {sites.map((s) => <button key={s.id} onClick={() => onSite?.(s.id)}>pin {s.n} {s.name}</button>)}
    <button onClick={() => onView?.(sites.map((s) => s.id))}>pan away</button>
    {children}
  </div>,
}));

const WORDS: Record<Level, [string, string]> = {
  inside_order: ["Evacuation order", "Leave now."], inside_alert: ["Evacuation alert", "Be ready to leave on short notice."],
  unknown: ["Order or alert unknown", "Check EmergencyInfoBC."], evacuation_nearby: ["Evacuation area nearby", ""],
  fire_nearby: ["Fire nearby", ""], nothing_found: ["No wildfire order or alert found", ""],
};
const DOWN = "Evacuation records could not be loaded. Missing records do not mean there are none.";
const near = (km: number, name = "Drill Ridge"): Near =>
  ({ ref: `${name}:${km}`, name, status: "Out of Control", km, size: "10 ha", issuer: null, url: "https://x.ca" });
const situation = (level: Level, more: Partial<Situation> = {}): Situation => ({
  place: { label: "Peachland", lat: 49.77, lon: -119.73, exact: false }, level, headline: `Headline for ${level}.`,
  status: WORDS[level][0], act: WORDS[level][1], covering: "", nearest: "Drill Ridge, 6.6 km", notices: level === "unknown" ? [DOWN] : [],
  radius_km: 50, as_of: "2026-08-14T17:00:00Z", as_of_text: "Aug 14, 2026, 10:00 B.C. time", fires: [near(6.6)], evacuations: [], ...more,
});
const shownFor = (level: Level, more: Partial<Situation> = {}): SiteView => ({
  situation: situation(level, more), message: `Official words for ${level}.`,
  steps: [{ id: level, text: `Step for ${level}.`, when: "now", link: "https://x.ca" }],
});
const spot = { label: "Peachland", lat: 49.77, lon: -119.73, exact: false };

function boardView(levels: Level[] = ["fire_nearby", "inside_order"], role: "edit" | "view" = "edit"): BoardView {
  const names = ["Harbour Cabins", "Lakeview Apartments", "Ridge Court", "Mill Street Lofts", "Orchard House", "North Shore"];
  return {
    id: "abc", role, version: 1, updated_at: "2026-08-14T17:00:00Z", source: "drill",
    as_of: "2026-08-14T17:00:00Z", as_of_text: "Aug 14, 2026, 10:00 B.C. time",
    board: {
      title: "Okanagan Property Care",
      people: [{ id: "p1", name: "Dana", role: "Manager", phone: "250-555-0142" }],
      sites: levels.map((_, i) => ({ id: `s${i}`, name: names[i] ?? `Building ${i}`, spot, detail: "24 homes", person: "p1" })),
      tasks: [{ id: "t1", text: "Call tenants", site: "s1", person: "p1", done_at: null, done_by: null }],
      blocks: (["summary", "sites", "map", "tasks", "contacts"] as const).map((type) => ({ id: type, type, text: "" })),
    },
    sites: Object.fromEntries(levels.map((level, i) => [`s${i}`, shownFor(level)])),
  };
}
const preview = (id = "pv1", name = "Lakeview Apartments"): Preview => {
  const view = boardView(["inside_order"]);
  view.board.sites[0]!.name = name;
  return {
    type: "preview", preview: id, draft: "d1", draft_token: "draft-secret", board: view.board, sites: view.sites,
    source: "drill", as_of: view.as_of, as_of_text: view.as_of_text, changes: ["Add: Penticton office, Sam", "Change: Ridge Court, looked after by Priya, was Sam"],
    note: "I left out the tenants' names.", usd: 0,
  };
};

type Call = { method: string; path: string; body: any; auth: string };
let calls: Call[];
type Route = (call: Call) => Response;
let routes: Record<string, Route>;
const sse = (...events: object[]) => new Response(events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join(""));
const refuse = (status: number, message: string, more: object = {}) => Response.json({ detail: { message, ...more } }, { status });
const sent = (key: string) => calls.filter((c) => `${c.method} ${c.path}` === key);

beforeEach(() => {
  calls = [];
  routes = {
    "GET /api/health": () => Response.json({ source: "drill", ai: true, boards: true }),
    "GET /api/map": () => Response.json({ source: "drill", taken_at: "", taken_at_text: "", layers: {}, features: [] }),
    "GET /api/boards/abc": () => Response.json(boardView()),
  };
  vi.stubGlobal("fetch", vi.fn(async (path: string, init: RequestInit = {}) => {
    const call = {
      method: init.method ?? "GET", path, body: init.body ? JSON.parse(String(init.body)) : undefined,
      auth: (init.headers as Record<string, string> | undefined)?.Authorization ?? "",
    };
    calls.push(call);
    const route = routes[`${call.method} ${call.path}`];
    if (!route) throw new Error(`no route for ${call.method} ${call.path}`);
    return route(call);
  }));
  history.replaceState(null, "", "/boards");
});
afterEach(() => { cleanup(); localStorage.clear(); vi.unstubAllGlobals(); vi.useRealTimers(); });

const openBoard = async (view?: BoardView) => {
  if (view) routes["GET /api/boards/abc"] = () => Response.json(view);
  history.replaceState(null, "", "/b/abc#sekret");
  render(<Boards />);
  await screen.findByRole("heading", { level: 1, name: "Okanagan Property Care" });
};
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const type = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const phone = () => vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("800px"), addEventListener() {}, removeEventListener() {} }));
const draftFrom = async (event: Preview | Question) => {
  routes["POST /api/build"] = () => sse({ type: "step", step: "planning" }, event);
  render(<Boards />);
  type(/Your buildings, their addresses/, "Lakeview in Peachland");
  click("Draft my board");
  await screen.findByRole("heading", { name: "Check your board before it is saved" });
};

test("buildings are ordered by status, then nearest evacuation, then nearest fire, and ties keep their order", () => {
  const view = (level: Level, evac: number[] = [], fire: number[] = []) =>
    shownFor(level, { evacuations: evac.map((km) => near(km)), fires: fire.map((km) => near(km)) });
  const views = {
    none: view("nothing_found"), fire: view("fire_nearby", [], [3]), far: view("evacuation_nearby", [9], [1]),
    close: view("evacuation_nearby", [2], [30]), unknown: view("unknown"), alert: view("inside_alert", [0], [1]),
    order: view("inside_order", [0], [8]), order2: view("inside_order", [0], [4]), tieB: view("fire_nearby", [], [3]),
  };
  expect(ordered(Object.keys(views).map((id) => ({ id })), views).map((s) => s.id))
    .toEqual(["order2", "order", "alert", "unknown", "close", "far", "fire", "tieB", "none"]);
});

test("buildings off the map are named by number, or counted", () => {
  expect([offView([6]), offView([6, 5]), offView([4, 6, 5]), offView([1, 2, 3, 4, 5, 6, 7])]).toEqual([
    "6 is off this view.", "5 and 6 are off this view.", "4, 5 and 6 are off this view.", "7 buildings are off this view."]);
});

/** Focus moves in an effect, which may run just after what it follows is on screen. */
const focusOn = (find: () => Element) => waitFor(() => expect(document.activeElement).toBe(find()));

const listed = (name: string) => within(screen.getByRole("list", { name })).getAllByRole("listitem").map((li) => li.textContent);

test("the cards, the rows and the map number buildings the same way", async () => {
  await openBoard();
  expect(listed("Buildings under an order or alert")).toEqual([expect.stringContaining("1Lakeview Apartments")]);
  expect(listed("Other buildings")).toEqual([expect.stringContaining("2Harbour Cabins")]);
  expect(screen.getByRole("button", { name: "pin 1 Lakeview Apartments" })).toBeTruthy();
  click("pin 2 Harbour Cabins");
  expect(document.activeElement?.textContent).toBe("Harbour Cabins");
});

test("the token goes in the header and never in an address", async () => {
  routes["POST /api/boards/abc/ops"] = () => Response.json({ ...boardView(), version: 2 });
  routes["POST /api/boards/abc/view-link"] = () => Response.json({ view_token: "looker" });
  routes["DELETE /api/boards/abc/view-link"] = () => new Response(null, { status: 204 });
  const copied = vi.fn(async (_: string) => {});
  vi.stubGlobal("navigator", { clipboard: { writeText: copied } });
  await openBoard();
  fireEvent.click(screen.getByRole("checkbox"));
  await waitFor(() => expect(sent("POST /api/boards/abc/ops")).toHaveLength(1));
  click("Share");
  click("Copy view link");
  await screen.findByText(/Any earlier view link has stopped working/);
  click("Copy view link"); // the same link again, not a new one that would cut the first off
  click("Turn off");
  await screen.findByText("The view link is off.");
  expect(sent("POST /api/boards/abc/view-link")).toHaveLength(1);
  expect(copied.mock.calls.map((c) => c[0])).toEqual([`${location.origin}/b/abc#looker`, `${location.origin}/b/abc#looker`]);
  for (const call of calls) {
    expect(call.path).not.toMatch(/sekret|looker/);
    if (call.path.startsWith("/api/boards")) expect(call.auth).toBe("Bearer sekret");
  }
  expect(location.pathname + location.search).toBe("/b/abc");
});

test("a board opened without its token in the address uses the one kept here", async () => {
  localStorage.setItem("firelens.boards.v1", JSON.stringify([{ id: "abc", token: "kept", role: "edit", title: "Mine" }]));
  history.replaceState(null, "", "/b/abc");
  render(<Boards />);
  await screen.findByRole("heading", { level: 1 });
  expect(location.hash).toBe("#kept");
  expect(sent("GET /api/boards/abc")[0]!.auth).toBe("Bearer kept");
});

test("nothing is saved until Save board, which approves the preview on screen", async () => {
  routes["POST /api/build/d1/approve"] = () => Response.json({ id: "abc", edit_token: "sekret", version: 1 });
  await draftFrom(preview());
  expect(screen.getByText("I left out the tenants' names.")).toBeTruthy();
  expect(screen.getByText("Peachland (town centre)")).toBeTruthy();
  expect(calls.filter((c) => c.method !== "GET").map((c) => c.path)).toEqual(["/api/build"]);
  click("Save board");
  expect(await screen.findByText(/without an account it is the only way back in/)).toBeTruthy();
  expect(sent("POST /api/build/d1/approve").map((c) => [c.body, c.auth])).toEqual([[{ preview: "pv1" }, "Bearer draft-secret"]]);
  expect(location.pathname + location.hash).toBe("/b/abc#sekret");
  expect(JSON.parse(localStorage.getItem("firelens.boards.v1")!)).toEqual([{ id: "abc", token: "sekret", role: "edit", title: "Okanagan Property Care" }]);
});

test("a question is answered by an offered place or a typed address, with nothing picked beforehand", async () => {
  const offered = [{ label: "210 Mill St, Kelowna, BC", lat: 49.9, lon: -119.5, exact: true }, { label: "210 Mill St, Nelson, BC", lat: 49.5, lon: -117.3, exact: true }];
  routes["POST /api/build/d1/answer"] = () => sse(preview());
  await draftFrom({ type: "question", draft: "d1", draft_token: "draft-secret", note: "Nobody has the call task.", sites: [
    { name: "Mill Street Lofts", address: "210 Mill St", candidates: offered }, { name: "Far Cabin", address: "End Rd", candidates: [] }] });
  expect(screen.getByText("Nobody has the call task.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Save board" })).toBeNull();
  expect(screen.getAllByRole("radio").some((r) => (r as HTMLInputElement).checked)).toBe(false);
  fireEvent.click(screen.getByRole("radio", { name: offered[1]!.label }));
  type("Address of Far Cabin", "1435 Water St, Kelowna");
  click("Continue");
  await screen.findByRole("button", { name: "Save board" });
  await focusOn(() => screen.getByRole("heading", { name: "Check your board before it is saved" }));
  expect(sent("POST /api/build/d1/answer")[0]!.body).toEqual({ choices: { "Mill Street Lofts": offered[1], "Far Cabin": "1435 Water St, Kelowna" } });
});

test("an approval refused because a newer preview is waiting shows that one and saves nothing", async () => {
  let approvals = 0;
  routes["POST /api/build/d1/approve"] = () => (approvals++
    ? Response.json({ id: "abc", edit_token: "sekret", version: 1 })
    : refuse(409, "This draft has changed since the preview you were looking at.", { preview: preview("pv2", "Lakeview Towers") }));
  await draftFrom(preview());
  click("Save board");
  expect(await screen.findByText("Lakeview Towers")).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toContain("has changed since the preview");
  expect(localStorage.getItem("firelens.boards.v1")).toBeNull();
  expect(location.pathname).toBe("/boards");
  click("Save board");
  await waitFor(() => expect(sent("POST /api/build/d1/approve")[1]?.body).toEqual({ preview: "pv2" }));
});

test("a server without boards says so instead of taking a description it cannot save", async () => {
  routes["GET /api/health"] = () => Response.json({ source: "drill", ai: true, boards: false });
  render(<Boards />);
  await screen.findByRole("heading", { level: 1, name: "Boards are not available here" });
  expect(screen.getByRole("link", { name: "Go to the map" }).getAttribute("href")).toBe("/");
  expect(screen.queryByRole("textbox")).toBeNull();
});

test("without the assistant, buildings are added one by one and saved only at the end", async () => {
  const candidates = [{ label: "210 Mill St, Nelson, BC", lat: 49.5, lon: -117.3, exact: true }];
  routes["GET /api/health"] = () => Response.json({ source: "drill", ai: false, boards: true });
  routes["POST /api/situation"] = (call) => (call.body.point
    ? Response.json(situation("fire_nearby", { place: call.body.point }))
    : refuse(404, "No single B.C. match for “210 Mill St”.", { candidates }));
  routes["POST /api/boards"] = () => Response.json({ id: "abc", edit_token: "sekret", version: 1 }, { status: 201 });
  render(<Boards />);
  await screen.findByText(/The assistant is off right now/);
  click("Add buildings one by one");
  type("Building name", "Mill Street Lofts");
  type("Address or community", "210 Mill St");
  type("Looked after by (optional)", "Priya");
  click("Add building");
  fireEvent.click(await screen.findByRole("button", { name: candidates[0]!.label }));
  await screen.findByRole("heading", { name: "1 building" });
  await focusOn(() => screen.getByLabelText("Building name")); // ready for the next one
  expect(sent("POST /api/boards")).toHaveLength(0);
  click("Save board");
  await waitFor(() => expect(sent("POST /api/boards")[0]?.body).toEqual({ title: "My buildings", ops: [
    { op: "add_person", name: "Priya" },
    { op: "add_site", name: "Mill Street Lofts", address: "210 Mill St", detail: "", spot: candidates[0], person: "Priya" },
  ] }));
});

test("a change someone else got to first is not saved, and what was typed is kept", async () => {
  routes["POST /api/boards/abc/ops"] = () => refuse(409, "This board has changed since you opened it.");
  await openBoard();
  click("Add a task");
  type("What needs doing", "Check the gate key");
  click("Add task");
  expect((await screen.findByRole("alert")).textContent).toContain("Someone else changed this board");
  expect((screen.getByLabelText("What needs doing") as HTMLInputElement).value).toBe("Check the gate key");
  expect(sent("GET /api/boards/abc")).toHaveLength(2);
});

test("only what was changed about a building is sent", async () => {
  routes["POST /api/boards/abc/ops"] = () => Response.json({ ...boardView(), version: 2 });
  await openBoard();
  click("Lakeview Apartments");
  fireEvent.change(screen.getByLabelText("Looked after by"), { target: { value: "new" } });
  type("Their name", "Sam");
  click("Save");
  await waitFor(() => expect(sent("POST /api/boards/abc/ops")[0]?.body).toEqual({
    version: 1, ops: [{ op: "add_person", name: "Sam" }, { op: "update_site", site: "s1", person: "Sam" }] }));
});

test("a typed change is listed before it is applied, can be undone, and keeps its words if it fails", async () => {
  routes["POST /api/build"] = () => sse({ type: "step", step: "planning" }, preview());
  let moved = true;
  routes["POST /api/build/d1/approve"] = () => (moved ? refuse(409, "This board has changed.") : Response.json({ id: "abc", version: 2 }));
  routes["POST /api/boards/abc/undo"] = () => Response.json({ ...boardView(), version: 3 });
  await openBoard();
  const words = () => screen.getByLabelText("Change this board") as HTMLTextAreaElement;
  type("Change this board", "Add our office");
  click("Update");
  await focusOn(() => screen.getByRole("heading", { name: "Check this change" })); // not on anything that saves
  expect(screen.getByText("Penticton office, Sam")).toBeTruthy();
  expect(sent("POST /api/build")[0]).toMatchObject({ auth: "Bearer sekret", body: { text: "Add our office", board: "abc", version: 1 } });
  expect(sent("POST /api/build/d1/approve")).toHaveLength(0);
  click("Apply change");
  await screen.findByText(/Someone else changed this board/);
  expect(screen.queryByRole("heading", { name: "Check this change" })).toBeNull();
  expect(words().value).toBe("Add our office");
  moved = false;
  click("Update");
  fireEvent.click(await screen.findByRole("button", { name: "Apply change" }));
  await screen.findByText("Changed.");
  expect(words().value).toBe("");
  click("Undo");
  await screen.findByText("Undone.");
  expect(sent("POST /api/boards/abc/undo")[0]!.body).toEqual({ version: 1 });
});

test("a change can be corrected in words, and left without saving anything", async () => {
  routes["POST /api/build"] = () => sse(preview());
  routes["POST /api/build/d1/answer"] = () => sse({
    ...preview("pv2"), changes: ["Change: Lakeview Apartments, looked after by Priya, was Dana", "Remove task: Call tenants, at Lakeview Apartments"] });
  await openBoard();
  for (const leave of [() => click("Cancel"), () => click("Back to Okanagan Property Care"), () => fireEvent.keyDown(document.activeElement!, { key: "Escape" })]) {
    type("Change this board", "Priya looks after Lakeview");
    click("Update");
    await focusOn(() => screen.getByRole("heading", { name: "Check this change" }));
    leave();
    expect(screen.queryByRole("heading", { name: "Check this change" })).toBeNull();
    await focusOn(() => screen.getByLabelText("Change this board"));
  }
  click("Update");
  await screen.findByRole("heading", { name: "Check this change" });
  type("Say what else to change", "And drop the call");
  click("Update");
  expect(await screen.findByText("Looked after by Priya, was Dana")).toBeTruthy(); // the server's words, set over two lines
  expect(screen.getByText("Remove task: Call tenants")).toBeTruthy();
  expect(sent("POST /api/build/d1/answer")[0]!.body).toEqual({ text: "And drop the call" });
  expect(sent("POST /api/build/d1/approve")).toHaveLength(0);
});

test("buildings out of sight are named on the map, with a way back to them", async () => {
  await openBoard();
  expect(screen.queryByRole("button", { name: /off this view/ })).toBeNull();
  click("pan away");
  expect(screen.getByRole("button", { name: "1 and 2 are off this view. Show all" })).toBeTruthy();
});

test("a draft thrown away leaves the focus in the description", async () => {
  await draftFrom(preview());
  click("Discard");
  expect(document.activeElement).toBe(screen.getByLabelText(/Your buildings, their addresses/));
});

test("a tick shows at once and is put back if it cannot be saved", async () => {
  routes["POST /api/boards/abc/ops"] = () => refuse(503, "Boards are unavailable right now.");
  await openBoard();
  const box = screen.getByRole("checkbox") as HTMLInputElement;
  fireEvent.click(box);
  expect(box.checked).toBe(true);
  await screen.findByText("Boards are unavailable right now.");
  expect(box.checked).toBe(false);
});

test("a view link can read everything and change nothing", async () => {
  await openBoard(boardView(["fire_nearby", "inside_order"], "view"));
  expect(screen.getByText("View only")).toBeTruthy();
  expect(screen.getByRole("img", { name: "To do" })).toBeTruthy();
  for (const name of [/Share/, "Add a task", "Add a person", "Update", /Change task/, "Okanagan Property Care"])
    expect(screen.queryByRole("button", { name })).toBeNull();
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(screen.queryByRole("textbox")).toBeNull();
  click("Lakeview Apartments");
  expect(within(screen.getByRole("dialog")).getByRole("heading", { name: "Leave now." })).toBeTruthy();
  expect(screen.queryByRole("button", { name: /Save|Remove/ })).toBeNull();
});

test("phone numbers are links for editors and absent for viewers", async () => {
  await openBoard();
  expect(screen.getByRole("link", { name: "250-555-0142" }).getAttribute("href")).toBe("tel:2505550142");
  cleanup();
  await openBoard(boardView(["inside_order"], "view"));
  expect(screen.queryByText("250-555-0142")).toBeNull();
});

test("unavailable evacuation records are said to be unavailable, never read as none", async () => {
  await openBoard(boardView(["unknown", "unknown"]));
  expect(screen.getByText("FireLens cannot tell which buildings are under an order")).toBeTruthy();
  expect(screen.getByText("This does not mean there are none.")).toBeTruthy();
  expect(screen.getByText(/Evacuation records failed at/)).toBeTruthy();
  expect(screen.getAllByText("Order or alert unknown").length).toBeGreaterThan(1);
  expect(document.body.textContent).not.toMatch(/No (wildfire )?order or alert|Records from/);
});

test("a phone lists each building once, as a card when it has one", async () => {
  phone();
  await openBoard(boardView(["fire_nearby", "inside_order", "inside_order", "inside_order", "inside_alert", "inside_order"]));
  expect(listed("Buildings under an order or alert")).toHaveLength(4);
  expect(listed("Other buildings").join()).not.toContain("Lakeview Apartments");
  expect(listed("Other buildings").join()).toContain("Orchard House");
  click("Show all 5");
  const cards = within(screen.getByRole("list", { name: "Buildings under an order or alert" })).getAllByRole("button");
  expect(cards).toHaveLength(5);
  expect(document.activeElement).toBe(cards[4]); // the one that appeared
  expect(listed("Other buildings")).toHaveLength(1);
});

test("printing does not rearrange the page under the printer", async () => {
  let print = false, changed = () => {};
  vi.stubGlobal("matchMedia", (query: string) => ({
    get matches() { return query === "print" ? print : !print; },
    addEventListener(_: string, on: () => void) { changed = on; }, removeEventListener() {},
  }));
  await openBoard();
  print = true; // the screen query stops matching while the page is on paper
  act(() => changed());
  expect(screen.getByRole("link", { name: "Your boards" })).toBeTruthy(); // still the phone's page
});

test("what changed since the last visit is said where it belongs, and drills are never compared with live records", async () => {
  const last = { at: "2026-08-14T14:30:00Z", situation: situation("fire_nearby") };
  localStorage.setItem("firelens.seen.abc.live", JSON.stringify({ s1: last }));
  await openBoard();
  expect(document.body.textContent).not.toContain("New since");
  cleanup();
  localStorage.setItem("firelens.seen.abc.drill", JSON.stringify({ s1: last }));
  await openBoard();
  expect(screen.getByText(/Leave now\. New since Aug 14, 07:30\./)).toBeTruthy();
  expect(JSON.parse(localStorage.getItem("firelens.seen.abc.live")!)).toEqual({ s1: last });
});

test("a building that moved, or cannot be checked, has no news", () => {
  const last = { at: "2026-08-14T14:30:00Z", situation: situation("fire_nearby") };
  expect(news(last, situation("inside_order"))).toContain("New since");
  expect(news(last, situation("unknown"))).toBe("");
  expect(news(last, situation("inside_order", { place: { ...spot, lat: 50 } }))).toBe("");
});

test("on a saved board a building is added, with a choice of places, and the board renamed", async () => {
  const candidates = [{ label: "210 Mill St, Nelson, BC", lat: 49.5, lon: -117.3, exact: true }];
  routes["GET /api/health"] = () => Response.json({ source: "drill", ai: false, boards: true });
  routes["POST /api/boards/abc/ops"] = (call) => (call.body.ops.at(-1).op === "add_site" && !call.body.ops.at(-1).spot
    ? refuse(422, "No single B.C. match for “210 Mill St”.", { candidates })
    : Response.json({ ...boardView(), version: call.body.version + 1 }));
  await openBoard();
  click("Okanagan Property Care");
  type("Name of this board", "Okanagan Care");
  click("Save");
  await waitFor(() => expect(sent("POST /api/boards/abc/ops")[0]?.body.ops).toEqual([{ op: "set_title", title: "Okanagan Care" }]));
  fireEvent.click(await screen.findByRole("button", { name: "Add a building" }));
  type("Building name", "Depot");
  type("Address or community", "210 Mill St");
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Add building" }));
  fireEvent.click(await screen.findByRole("button", { name: candidates[0]!.label }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(sent("POST /api/boards/abc/ops")[2]!.body).toEqual({
    version: 2, ops: [{ op: "add_site", name: "Depot", address: "210 Mill St", detail: "", spot: candidates[0] }] });
});

test("without the assistant, removing something leaves the focus beside Undo", async () => {
  routes["GET /api/health"] = () => Response.json({ source: "drill", ai: false, boards: true });
  routes["POST /api/boards/abc/ops"] = () => Response.json({ ...boardView(), version: 2 });
  await openBoard();
  await screen.findByText("The assistant is off.");
  click("Change task: Call tenants");
  click("Remove task");
  click("Remove it");
  await screen.findByText("Removed.");
  await focusOn(() => screen.getByRole("button", { name: "Undo" }));
  expect(sent("POST /api/boards/abc/ops")[0]!.body.ops).toEqual([{ op: "remove_task", task: "t1" }]);
});

test("records are fetched again every five minutes, and a failed fetch keeps what is shown and says how old it is", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  await openBoard();
  routes["GET /api/boards/abc"] = () => { throw new TypeError("offline"); };
  await act(() => vi.advanceTimersByTimeAsync(300_000));
  expect(sent("GET /api/boards/abc")).toHaveLength(2);
  expect((await screen.findByRole("alert")).textContent).toMatch(/unreachable.*Showing records from Aug 14, 2026, 10:00 B\.C\. time, loaded at/s);
  expect(screen.getByText("Lakeview Apartments", { selector: "button" })).toBeTruthy();
  routes["GET /api/boards/abc"] = () => Response.json(boardView());
  click("Try again");
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
});

test("the board's key is not in the address while the page is printed", async () => {
  const atPrint: string[] = [];
  vi.stubGlobal("print", () => atPrint.push(location.hash));
  await openBoard();
  click("Print");
  expect(atPrint).toEqual([""]);
  fireEvent(window, new Event("afterprint"));
  expect(location.hash).toBe("#sekret");
  fireEvent(window, new Event("beforeprint")); // the browser's own menu
  expect(location.hash).toBe("");
  fireEvent(window, new Event("afterprint"));
  expect(location.pathname + location.hash).toBe("/b/abc#sekret");
});

test("the message is the official one, with the person's note under it", async () => {
  const copied = vi.fn(async (_: string) => {});
  vi.stubGlobal("navigator", { clipboard: { writeText: copied } });
  await openBoard();
  click("Message tenants");
  type(/Your own note/, "Dana is in the lobby.");
  click("Copy message");
  await screen.findByText("Message copied");
  expect(copied).toHaveBeenCalledWith("Official words for inside_order.\n\nDana is in the lobby.");
  expect(screen.getByRole("link", { name: "Open in email" }).getAttribute("href")).toContain(encodeURIComponent("Official words for inside_order."));
});

test("deleting takes a second step that names the board", async () => {
  routes["DELETE /api/boards/abc"] = () => new Response(null, { status: 204 });
  await openBoard();
  click("Share");
  click("Delete board");
  expect(screen.getByText(/Delete “Okanagan Property Care” for everyone\?/)).toBeTruthy();
  expect(sent("DELETE /api/boards/abc")).toHaveLength(0);
  click("Delete this board");
  expect(await screen.findByText("Deleted “Okanagan Property Care”.")).toBeTruthy();
  expect(location.pathname).toBe("/boards");
  expect(localStorage.getItem("firelens.boards.v1")).toBe("[]");
});

test("a missing board says so, and a database that is down can be tried again", async () => {
  routes["GET /api/boards/abc"] = () => refuse(404, "There is no board at this link.");
  history.replaceState(null, "", "/b/abc#old");
  render(<Boards />);
  expect(await screen.findByRole("heading", { name: "There is no board at this link" })).toBeTruthy();
  cleanup();
  routes["GET /api/boards/abc"] = () => refuse(503, "Boards are unavailable right now.");
  render(<Boards />);
  await screen.findByText("Boards are unavailable right now.");
  routes["GET /api/boards/abc"] = () => Response.json(boardView());
  click("Try again");
  expect(await screen.findByRole("heading", { level: 1, name: "Okanagan Property Care" })).toBeTruthy();
});
