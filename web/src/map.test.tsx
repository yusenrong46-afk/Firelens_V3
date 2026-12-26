import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import type { FeatureProps, MapData } from "./api";
import { FireMap, type Site } from "./Map";

/** Enough of MapLibre to see what the component asks of it; the real one needs WebGL. */
const fake = vi.hoisted(() => ({ maps: [] as any[], hits: [] as string[], noWebGL: false }));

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
    fitBounds = vi.fn(); easeTo = vi.fn(); setTerrain = vi.fn(); setGlyphs = vi.fn(); zoomIn = vi.fn(); zoomOut = vi.fn();
    addControl = vi.fn(); setMissingStyleImageResolver = vi.fn(); remove = vi.fn(); redraw = vi.fn();
    addSource = vi.fn((id: string, spec: object) => { this.sources[id] = spec; });
    constructor(readonly options: any) {
      if (fake.noWebGL) throw new Error("Failed to initialize WebGL");
      this.sources = { ...options.style.sources };
      this.layers = [...options.style.layers];
      fake.maps.push(this);
    }
    on(type: string, layer: unknown, listener?: (e?: unknown) => void) {
      if (!listener) (this.listeners[type] ??= []).push(layer as () => void);
    }
    once(type: string, listener: () => void) { this.on(type, listener); }
    emit(type: string, event?: object) { act(() => this.listeners[type]?.forEach((f) => f(event))); }
    addLayer(layer: { id: string }, before: string) {
      this.layers.splice(this.layers.findIndex((l) => l.id === before), 0, layer);
    }
    getSource(id: string) {
      const source = this.sources[id];
      return source && { setData: (data: object) => { source.data = data; } };
    }
    queryRenderedFeatures() { return fake.hits.map((ref) => ({ properties: { ref } })); }
    getContainer() { return this.options.container as HTMLElement; }
    getCanvas() { return this.canvas; }
    getBearing() { return 0; }
    getPitch() { return 0; }
  }
  class Marker {
    constructor(readonly options: { element: HTMLElement }) {}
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
  return { Map, Marker, Popup, ScaleControl: class {}, setWorkerUrl: vi.fn() };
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
  const drawn = style.layers.map((l: any) => l.id);
  expect(drawn).toEqual(expect.arrayContaining(["or-f", "or-l", "al-f", "al-l", "pe-f", "fi"]));
  expect(map.addSource).not.toHaveBeenCalled();

  map.emit("load"); // only now the background, and all of it under the records
  expect(map.addSource.mock.calls.map((c: unknown[]) => c[0])).toEqual(["dem", "beyond", "osm"]);
  const order = map.layers.map((l: { id: string }) => l.id);
  expect(order.indexOf("water")).toBeGreaterThan(order.indexOf("land"));
  expect(order.indexOf("water")).toBeLessThan(order.indexOf("pe-f"));
  expect(order.indexOf("city")).toBeLessThan(order.indexOf("fi-on"));
  expect(map.sources.terrain).toBeUndefined();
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
  expect(document.activeElement?.textContent).toBe("Records on this map");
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
