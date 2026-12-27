import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import type { FeatureProps, MapData } from "./api";
import { FireMap, type Site } from "./Map";
import { fonts, ICONS, recordData } from "./mapStyle";

/** Enough of MapLibre to see what the component asks of it; the real one needs WebGL. */
// A hit is a record's ref on its drawn shape, or ["ref", "ev-at"] on the sign that stands for an area.
const fake = vi.hoisted(() => ({ maps: [] as any[], hits: [] as (string | [string, string])[], noWebGL: false }));

vi.mock("maplibre-gl/dist/maplibre-gl.css", () => ({}));
vi.mock("maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url", () => ({ default: "worker.js" }));
vi.mock("maplibre-gl", () => {
  const handler = () => ({ enable: vi.fn(), disable: vi.fn(), enableRotation: vi.fn(), disableRotation: vi.fn() });
  class Map {
    listeners: Record<string, ((e?: unknown) => void)[]> = {};
    sources: Record<string, any>;
    layers: { id: string }[];
    canvas = document.createElement("canvas");
    dragRotate = handler(); touchPitch = handler(); touchZoomRotate = handler(); keyboard = handler();
    fitBounds = vi.fn(); easeTo = vi.fn(); setPadding = vi.fn(); setTerrain = vi.fn(); setGlyphs = vi.fn(); zoomIn = vi.fn(); zoomOut = vi.fn();
    addControl = vi.fn(); setMissingStyleImageResolver = vi.fn(); remove = vi.fn(); redraw = vi.fn();
    addSource = vi.fn((id: string, spec: object) => { this.sources[id] = spec; });
    constructor(readonly options: any) {
      if (fake.noWebGL) throw new Error("Failed to initialize WebGL");
      Object.defineProperties(options.container, { clientWidth: { value: 400 }, clientHeight: { value: 300 } });
      this.sources = { ...options.style.sources };
      this.layers = [...options.style.layers];
      fake.maps.push(this);
    }
    on(type: string, layer: unknown, listener?: (e?: unknown) => void) {
      if (!listener) (this.listeners[type] ??= []).push(layer as () => void);
    }
    once(type: string, listener: () => void) { this.on(type, listener); }
    off(type: string, listener: () => void) { this.listeners[type] = this.listeners[type]!.filter((f) => f !== listener); }
    offScreen: number[] = []; // longitudes of places off to one side
    outOfBounds: number[] = [];
    project([lon]: number[]) { return { x: this.offScreen.includes(lon!) ? -5 : 10, y: 100 }; }
    getBounds() { return { contains: ([lon]: number[]) => !this.outOfBounds.includes(lon!) }; }
    isMoving() { return false; }
    emit(type: string, event?: object) { act(() => this.listeners[type]?.forEach((f) => f(event))); }
    addLayer(layer: { id: string }, before: string) {
      this.layers.splice(this.layers.findIndex((l) => l.id === before), 0, layer);
    }
    getSource(id: string) {
      const source = this.sources[id];
      return source && { setData: (data: object) => { source.data = data; } };
    }
    queryRenderedFeatures() {
      return fake.hits.map((hit) => {
        const [ref, id] = typeof hit === "string" ? [hit, "or-f"] : hit;
        return { properties: { ref }, layer: { id } };
      });
    }
    getContainer() { return this.options.container as HTMLElement; }
    getCanvas() { return this.canvas; }
    getBearing() { return 0; }
    getCenter() { return { lat: 49.8, lng: -119.7 }; }
    getPitch() { return 0; }
  }
  class Marker {
    constructor(readonly options: { element: HTMLElement; offset?: number[] }) { if (options.offset) options.element.dataset.offset = options.offset.join(); }
    setLngLat() { return this; }
    addTo(map: Map) { map.getContainer().append(this.options.element); return this; }
    remove() { this.options.element.remove(); }
  }
  class Popup {
    element = document.createElement("div");
    closed = () => {};
    setLngLat() { return this; }
    setDOMContent(content: HTMLElement) { this.element.className = "popup"; this.element.append(content); return this; }
    addTo(map: Map) { map.getContainer().append(this.element); return this; }
    on(_: string, listener: () => void) { this.closed = listener; }
    getElement() { return this.element; }
    remove() { this.element.remove(); this.closed(); }
  }
  return { Map, Marker, Popup, ScaleControl: class {}, setWorkerUrl: vi.fn(), addProtocol: vi.fn() };
});

afterEach(() => {
  cleanup();
  fake.maps.length = 0; fake.hits = []; fake.noWebGL = false;
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const record = (ref: string, layer: FeatureProps["layer"], name: string, status: string, url = "https://official.example/x") => ({
  type: "Feature" as const,
  geometry: layer === "fires" ? { type: "Point" as const, coordinates: [-119.8, 49.8] }
    : { type: "Polygon" as const, coordinates: [[[-119.8, 49.7], [-119.6, 49.7], [-119.6, 49.9], [-119.8, 49.7]]] },
  properties: { ref, layer, name, status, size: null, updated: "Aug 14", issuer: layer === "evacuations" ? "Drill District" : null, url, of_note: false },
});
const layers: MapData["layers"] = {
  fires: { state: "ok", count: 1 }, perimeters: { state: "ok", count: 1 }, evacuations: { state: "ok", count: 2 },
};
const data: MapData = {
  source: "drill", taken_at: "2026-08-14T17:00:00Z", taken_at_text: "Aug 14", layers,
  features: [
    record("fire:1", "fires", "Ridge", "Out of Control"), record("per:1", "perimeters", "Ridge edge", "mapped"),
    record("evac:2", "evacuations", "North", "Alert"), record("evac:1", "evacuations", "South", "Order"),
  ],
};

const props = { data, focus: null, pin: null, saved: [] };
async function mapped(extra: Partial<Parameters<typeof FireMap>[0]> = {}) {
  const view = render(<FireMap {...props} {...extra} />);
  await waitFor(() => expect(fake.maps).toHaveLength(1));
  await waitFor(() => expect(screen.getByRole<HTMLButtonElement>("button", { name: "3D" }).disabled).toBe(false));
  return { map: fake.maps[0], view };
}
const click = (map: any, lat: number, lon: number) => map.emit("click", { lngLat: { lat, lng: lon }, point: [0, 0] });

test("records are in the first style, which asks nothing of any other host", async () => {
  const { map } = await mapped();
  const style = map.options.style;
  expect(JSON.stringify(style)).not.toMatch(/https?:|"glyphs"|"sprite"/);
  expect(style.sources.ev.data.features.map((f: any) => f.properties.ref)).toEqual(["evac:2", "evac:1"]);
  expect(style.sources.fi.data.features.map((f: any) => f.properties.ref)).toEqual(["fire:1"]);
  expect(style.sources.pe.data.features.map((f: any) => f.properties.ref)).toEqual(["per:1"]);
  expect(style.sources["ev-at"].data.features.map((f: any) => f.properties.ref)).toEqual(["evac:2", "evac:1"]);
  const drawn = style.layers.map((l: any) => l.id);
  expect(drawn).toEqual(expect.arrayContaining(["or-f", "or-l", "al-f", "al-l", "pe-f", "fi", "ev-at"]));
  expect(map.addSource).not.toHaveBeenCalled();

  map.emit("load"); // only now the background, and all of it under the records
  expect(map.addSource.mock.calls.map((c: unknown[]) => c[0])).toEqual(["dem", "beyond", "osm"]);
  const order = map.layers.map((l: { id: string }) => l.id);
  expect(order.indexOf("water")).toBeGreaterThan(order.indexOf("land"));
  expect(order.indexOf("water")).toBeLessThan(order.indexOf("pe-f"));
  expect(order.indexOf("city")).toBeLessThan(order.indexOf("fi-on"));
  expect(map.sources.terrain).toBeUndefined();
});

test("town names keep clear of numbers, saved places and the pin", async () => {
  const at = (lat: number, lon: number) => ({ key: `${lat}`, label: "Here", lat, lon, exact: false });
  const { map } = await mapped({
    sites: [{ id: "a", n: 1, name: "Lakeview", lat: 49.7, lon: -119.7, level: "inside_order" }], saved: [at(50.2, -119.2)], pin: at(49.8, -119.4),
  });
  expect(map.sources.spots.data.geometry.coordinates).toEqual([[-119.7, 49.7], [-119.2, 50.2], [-119.4, 49.8]]);
});

test("buildings that share a town's centre are set side by side", async () => {
  const site = (n: number, lat: number) => ({ id: `${n}`, n, name: `B${n}`, lat, lon: -119.7, level: "inside_order" as const });
  await mapped({ sites: [site(1, 49.7), site(2, 49.7), site(3, 50.2), site(4, 49.7), site(5, 49.7)] });
  const offsets = screen.getAllByRole("button", { name: /inside an evacuation order/ }).map((e) => e.dataset.offset);
  expect(offsets).toEqual(["0,0", "25,0", "0,0", "50,0", "0,25"]);
});

test("until the records are on the map it says they are not", async () => {
  const { map } = await mapped();
  expect(screen.getByText("Records are not drawn on the map yet.")).toBeTruthy();
  map.emit("load");
  expect(screen.queryByText("Records are not drawn on the map yet.")).toBeNull();
});

test("a background that fails leaves the records drawn and says so", async () => {
  const { map } = await mapped();
  map.emit("load");
  map.emit("error", { sourceId: "dem", error: new Error("404") });
  expect(screen.getByText("Terrain unavailable. Official records are still drawn.")).toBeTruthy();
  map.emit("error", { sourceId: "osm", error: new Error("blocked") });
  expect(screen.getByText("Background map unavailable. Official records are still drawn.")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(map.sources.ev.data.features).toHaveLength(2);
  map.emit("sourcedata", { sourceId: "osm", tile: { state: "loaded" } }); // a tile after all
  expect(screen.queryByText(/Background map unavailable/)).toBeNull();
});

test("a font that does not answer is given up on, and nothing says where it was asked from", async () => {
  const get = vi.fn(async (_: string, init: RequestInit) => new Response(new Uint8Array([1, 2]), { status: init ? 200 : 500 }));
  vi.stubGlobal("fetch", get);
  const limit = vi.spyOn(AbortSignal, "timeout");
  expect((await fonts({ url: "fonts://tiles.openfreemap.org/fonts/a/0-255.pbf" })).data.byteLength).toBe(2);
  expect(get).toHaveBeenCalledWith("https://tiles.openfreemap.org/fonts/a/0-255.pbf", expect.objectContaining({ referrerPolicy: "no-referrer" }));
  expect(limit).toHaveBeenCalledWith(5000);
  get.mockResolvedValueOnce(new Response("", { status: 503 }));
  await expect(fonts({ url: "fonts://tiles.openfreemap.org/x" })).rejects.toThrow("no font");
  limit.mockRestore();
});

test("records that cannot be drawn are listed instead", async () => {
  const { map } = await mapped();
  map.emit("error", { sourceId: "ev", error: new Error("bad shape") });
  expect(screen.getByRole("alert").textContent).toMatch(/can’t be drawn/);
  expect(screen.getByText("Evacuation Order: South")).toBeTruthy();
});

test("a lost context that does not come back shows the list", async () => {
  const { map } = await mapped();
  map.emit("load");
  vi.useFakeTimers();
  map.emit("webglcontextlost");
  expect(screen.queryByRole("alert")).toBeNull();
  act(() => { vi.advanceTimersByTime(3000); });
  expect(screen.getByRole("alert")).toBeTruthy();
  map.emit("webglcontextrestored");
  expect(screen.queryByRole("alert")).toBeNull();
});

test("without WebGL every record is listed, most serious first, and a missing layer is called missing", async () => {
  fake.noWebGL = true;
  const onAsk = vi.fn();
  const lost: MapData = { ...data, layers: { ...layers, perimeters: { state: "unavailable", count: 0 }, fires: { state: "stale", count: 1 } },
    features: data.features.filter((f) => f.properties.layer !== "perimeters") };
  render(<FireMap {...props} data={lost} onAsk={onAsk} />);
  expect((await screen.findByRole("alert")).textContent).toMatch(/can’t be drawn on this device/);
  expect(screen.getAllByRole("heading").map((h) => h.textContent)).toEqual(["Evacuation orders", "Evacuation alerts", "Fires", "Mapped perimeters"]);
  for (const name of ["Evacuation Order: South", "Evacuation Alert: North", "Ridge"]) expect(screen.getByText(name)).toBeTruthy();
  expect(screen.getByText("Fire perimeter records could not be loaded. Missing records do not mean there are none.")).toBeTruthy();
  expect(screen.getByText("Wildfire records could not be refreshed. Showing an older copy.")).toBeTruthy();
  expect(screen.queryByText("None listed.")).toBeNull();
  expect(screen.queryByRole("button", { name: "Zoom in" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Ask about this fire" }));
  expect(onAsk).toHaveBeenCalledWith("Tell me about the Ridge fire.");
});

test("a layer that could not be loaded is said on the map too", async () => {
  await mapped({ data: { ...data, layers: { ...layers, evacuations: { state: "unavailable", count: 0 } }, features: [] } });
  expect(screen.getByText("Could not load evacuation orders and alerts. Missing records do not mean there are none.")).toBeTruthy();
});

test("the list opens a record's popup, and what comes from outside stays text", async () => {
  const bad = record("fire:9", "fires", "<img src=x onerror=alert(1)>", "<b>Held</b>", "javascript:alert(1)");
  const onAsk = vi.fn();
  const { map } = await mapped({ data: { ...data, features: [bad] }, onAsk });
  fireEvent.click(screen.getByRole("button", { name: /<img/ }));
  const popup = map.getContainer().querySelector(".popup") as HTMLElement;
  expect(popup.textContent).toContain("<img src=x onerror=alert(1)>");
  expect(popup.textContent).toContain("<b>Held</b>");
  expect(popup.querySelector("img, b, a")).toBeNull();
  expect(map.fitBounds).toHaveBeenCalled();
  expect(document.activeElement).toBe(within(popup).getByRole("button", { name: "Ask about this fire" }));
  fireEvent.click(document.activeElement!);
  expect(onAsk).toHaveBeenCalledWith("Tell me about the <img src=x onerror=alert(1)> fire.");
  fireEvent.keyDown(popup, { key: "Escape" });
  expect(map.getContainer().querySelector(".popup")).toBeNull();
  expect(document.activeElement?.textContent).toBe("Legend and records on this map");
});

test("a tap drops a pin only inside B.C., rounded, and a tap on a fire does not", async () => {
  const onPin = vi.fn();
  const { map } = await mapped({ onPin });
  click(map, 47.5, -119.5);
  click(map, 51, -110);
  expect(onPin).not.toHaveBeenCalled();
  click(map, 49.771234567, -119.751234567);
  expect(onPin).toHaveBeenLastCalledWith({ label: "your pin", lat: 49.77123, lon: -119.75123, exact: true });

  fake.hits = ["per:1", "evac:2", "fire:1", "evac:1"];
  click(map, 49.8, -119.7);
  expect(onPin).toHaveBeenCalledTimes(1);
  const popup = map.getContainer().querySelector(".popup") as HTMLElement;
  expect(popup.querySelector("strong")?.textContent).toBe("Evacuation Order: South"); // most serious first
  expect(within(popup).getAllByRole("button").map((b) => b.textContent)).toEqual(["Evacuation Alert: North", "Ridge", "Ridge edge"]);
  expect(within(popup).getByRole("link").getAttribute("href")).toBe("https://official.example/x");

  fake.hits = ["evac:1"]; // an area does not stop someone checking a spot inside it
  click(map, 49.8, -119.7);
  expect(onPin).toHaveBeenCalledTimes(2);
});

/** Whether a point is inside a ring, by counting the edges to its east. */
const insideRing = ([x, y]: number[], ring: number[][]) => ring.slice(1).reduce((inside, [bx, by], i) => {
  const [ax, ay] = ring[i]!;
  return (ay! <= y!) !== (by! <= y!) && x! < ax! + ((y! - ay!) / (by! - ay!)) * (bx! - ax!) ? !inside : inside;
}, false);

test("each area has a sign at a point inside it, until the area is large enough to read", () => {
  // A U, whose middle is outside it; an area with a hole in its middle; one in two parts, the second far larger.
  const u = [[0, 50], [3, 50], [3, 53], [2, 53], [2, 51], [1, 51], [1, 53], [0, 53], [0, 50]];
  const square = (w: number, s: number, d: number) => [[w, s], [w + d, s], [w + d, s + d], [w, s + d], [w, s]];
  const shapes: Record<string, GeoJSON.Geometry> = {
    "evac:u": { type: "Polygon", coordinates: [u] },
    "evac:holed": { type: "Polygon", coordinates: [square(10, 50, 3), square(11, 51, 1)] },
    "evac:two": { type: "MultiPolygon", coordinates: [[square(20, 50, 0.01)], [square(30, 50, 2)]] },
    "evac:small": { type: "Polygon", coordinates: [square(-119.8, 49.7, 0.01)] },
  };
  const features = Object.entries(shapes).map(([ref, geometry]) => ({ ...record(ref, "evacuations", ref, "Order"), geometry }));
  const signs = recordData([...features, record("fire:1", "fires", "Ridge", "Out of Control")], new Set())["ev-at"].features;
  const at = Object.fromEntries(signs.map((f: any) => [f.properties.ref, f.geometry.coordinates]));
  expect(Object.keys(at)).toEqual(Object.keys(shapes));
  expect(insideRing(at["evac:u"], u)).toBe(true);
  expect(insideRing(at["evac:holed"], square(10, 50, 3))).toBe(true);
  expect(insideRing(at["evac:holed"], square(11, 51, 1))).toBe(false);
  expect(insideRing(at["evac:two"], square(30, 50, 2))).toBe(true);
  expect(insideRing(at["evac:small"], square(-119.8, 49.7, 0.01))).toBe(true);
  const upto = Object.fromEntries(signs.map((f: any) => [f.properties.ref, f.properties.upto]));
  expect(upto["evac:two"]).toBeLessThan(6); // 2 degrees wide: readable on the province view
  expect(upto["evac:small"]).toBeGreaterThan(10); // a few streets: a sign until well zoomed in
});

test("signs lie over the fires, orders over alerts, none is dropped, and the legend shows them", async () => {
  const { map } = await mapped();
  const layers = map.options.style.layers;
  const sign = layers.find((l: any) => l.id === "ev-at");
  expect(layers.indexOf(sign)).toBeGreaterThan(layers.findIndex((l: any) => l.id === "fi"));
  expect(sign.layout["icon-allow-overlap"]).toBe(true);
  expect(sign.layout["icon-image"]).toEqual(["match", ["get", "status"], "Order", "order", "alert"]);
  expect(sign.layout["symbol-sort-key"]).toEqual(["match", ["get", "status"], "Order", 1, 0]);
  expect(sign.filter).toEqual(["<", ["zoom"], ["get", "upto"]]);
  expect(ICONS.order.url).not.toBe(ICONS.alert.url);
  const legend = screen.getByRole("list", { name: "Map legend" });
  const shown = within(legend).getAllByRole("presentation").map((i) => i.getAttribute("src"));
  expect(shown).toEqual(expect.arrayContaining([ICONS.order.url, ICONS.alert.url]));
});

test("a tap on an area's sign opens the area and does not drop a pin there", async () => {
  const onPin = vi.fn();
  const { map } = await mapped({ onPin });
  fake.hits = [["evac:1", "ev-at"]];
  click(map, 49.8, -119.7);
  expect(map.getContainer().querySelector(".popup strong")?.textContent).toBe("Evacuation Order: South");
  expect(onPin).not.toHaveBeenCalled();
});

test("3D is off until asked for, then tips the map, and goes back", async () => {
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduced-motion") }));
  const { map } = await mapped();
  map.emit("load");
  const button = screen.getByRole("button", { name: "3D" });
  expect(button.getAttribute("aria-pressed")).toBe("false");
  expect(map.options.dragRotate).toBe(false);
  fireEvent.click(button);
  expect(button.getAttribute("aria-pressed")).toBe("true");
  expect(map.setTerrain).toHaveBeenLastCalledWith({ source: "terrain", exaggeration: 1.35 });
  expect(map.easeTo).toHaveBeenLastCalledWith({ pitch: 58, bearing: 0, duration: 0 });
  expect(map.dragRotate.enable).toHaveBeenCalled();
  fireEvent.click(button);
  expect(map.setTerrain).toHaveBeenLastCalledWith(null);
  expect(map.easeTo).toHaveBeenLastCalledWith({ pitch: 0, bearing: 0, duration: 0 });
  expect(map.addSource.mock.calls.filter((c: unknown[]) => c[0] === "terrain")).toHaveLength(1);
});

test("says which sites are off the map, after a move and when the sites change", async () => {
  const site = (id: string, lon: number): Site => ({ id, n: 1, name: id, lat: 50, lon, level: "nothing_found" });
  const sites = [site("a", -119), site("b", -120)], onView = vi.fn();
  const { map, view } = await mapped({ sites, onView });
  expect(onView).toHaveBeenLastCalledWith([]);
  map.offScreen = [-120];
  map.emit("moveend");
  expect(onView).toHaveBeenLastCalledWith(["b"]);
  map.outOfBounds = [-121]; // projects onto the screen, but is not within what the map shows
  view.rerender(<FireMap {...props} sites={[...sites, site("c", -121)]} onView={onView} />);
  expect(onView).toHaveBeenLastCalledWith(["b", "c"]);
  map.fitBounds.mockClear();
  view.rerender(<FireMap {...props} sites={[...sites, site("c", -121)]} onView={onView} focus={{ refs: [], n: 1 }} />);
  const [[west], [east]] = map.fitBounds.mock.lastCall[0];
  expect(west).toBeLessThan(-121);
  expect(east).toBeGreaterThan(-119);
});

test("in pin mode the next tap is that spot, whatever is drawn there", async () => {
  const onPin = vi.fn(), onTap = vi.fn();
  const { map, view } = await mapped({ onPin, onTap });
  click(map, 49.8, -119.7);
  expect(onTap).toHaveBeenCalledOnce(); // a map too small to tap a place on
  expect(onPin).not.toHaveBeenCalled();
  fake.hits = ["fire:1"];
  view.rerender(<FireMap {...props} onPin={onPin} onTap={onTap} picking="Tap the spot on the map to check it." />);
  expect(screen.getByText("Tap the spot on the map to check it.")).toBeTruthy();
  click(map, 49.8, -119.7);
  expect(onPin).toHaveBeenCalledWith({ label: "your pin", lat: 49.8, lon: -119.7, exact: true });
  expect(onTap).toHaveBeenCalledOnce();
  expect(map.getContainer().querySelector(".popup")).toBeNull();

  map.getContainer().append(map.getCanvas()); // by keyboard: Enter checks the middle of what is in sight
  expect(fireEvent.keyDown(map.getCanvas(), { key: "Enter" })).toBe(false); // and nothing else takes the key
  expect(onPin).toHaveBeenCalledTimes(2);
  view.rerender(<FireMap {...props} onPin={onPin} />);
  fireEvent.keyDown(map.getCanvas(), { key: "Enter" });
  expect(onPin).toHaveBeenCalledTimes(2);
});

test("a site under what the page lays over the map counts as off it", async () => {
  const sites: Site[] = [{ id: "a", n: 1, name: "a", lat: 50, lon: -119, level: "nothing_found" }];
  const onView = vi.fn(), padding = { top: 0, right: 0, bottom: 0, left: 0 };
  const { map, view } = await mapped({ sites, onView, padding });
  expect(onView).toHaveBeenLastCalledWith([]); // the fake puts it at x 10, y 100
  view.rerender(<FireMap {...props} sites={sites} onView={onView} padding={{ ...padding, left: 40 }} />);
  expect(onView).toHaveBeenLastCalledWith(["a"]);
  expect(map.setPadding).toHaveBeenLastCalledWith({ ...padding, left: 40 });
  view.rerender(<FireMap {...props} sites={sites} onView={onView} padding={{ ...padding, bottom: 250 }} />);
  expect(onView).toHaveBeenLastCalledWith(["a"]);
});

test("sites are numbered buttons that do not drop a pin, and the map fits them", async () => {
  const sites: Site[] = [
    { id: "a", n: 1, name: "Cabin", lat: 49.77, lon: -119.73, level: "inside_order" },
    { id: "b", n: 2, name: "Barn", lat: 50.1, lon: -119.4, level: "unknown" },
  ];
  const onSite = vi.fn(), onPin = vi.fn();
  const { map, view } = await mapped({ sites, onSite, onPin });
  expect(map.options.bounds[0][0]).toBeLessThan(-119.73);
  expect(map.options.bounds[1][1]).toBeGreaterThan(50.1);
  const first = screen.getByRole("button", { name: "1: Cabin, inside an evacuation order" });
  expect(first.textContent).toBe("1");
  expect(first.className).toContain("inside_order");
  expect(screen.getByRole("button", { name: "2: Barn, records could not be checked" }).textContent).toBe("2?");
  fireEvent.click(first);
  expect(onSite).toHaveBeenCalledWith("a");
  expect(onPin).not.toHaveBeenCalled();
  view.rerender(<FireMap {...props} sites={[...sites]} onSite={onSite} />);
  expect(screen.getByRole("button", { name: /Cabin/ })).toBe(first); // same sites, same button: focus stays
});
