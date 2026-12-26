import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import {
  ApiError, ask, checkPlace, getHealth, getMap, type Health, type MapData, type Place, type Situation,
} from "./api";
import { Gaps, OnTheMap, SavedPlaces, TurnView, type Turn } from "./cards";
import { Drill, Prompt, Top } from "./ui";
import "./styles.css";
import { FireMap, type Focus } from "./Map";
import { changes, loadSaved, storeSaved, type Saved } from "./saved";

const REFRESH_MS = 300_000;
const IDEAS = ["Is anything burning near Kelowna?", "I have two dogs and no car. Help me get ready.", "What does an evacuation alert mean?"];

const URGENCY = ["inside_order", "inside_alert", "unknown"];
const rank = (s: Situation) => (URGENCY.indexOf(s.level) + 1) || URGENCY.length + 1;
/** One line a place, the most serious first. */
const withPlace = (places: Situation[], s: Situation) =>
  [...places.filter((p) => p.place.label !== s.place.label), s].sort((a, b) => rank(a) - rank(b));

const phoneQuery = () => window.matchMedia?.("(max-width: 800px)");
const usePhone = () => useSyncExternalStore((changed) => {
  const query = phoneQuery();
  query?.addEventListener("change", changed);
  return () => query?.removeEventListener("change", changed);
}, () => phoneQuery()?.matches ?? false);

export function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [data, setData] = useState<MapData | null>(null);
  const [mapError, setMapError] = useState("");
  const [focus, setFocus] = useState<Focus | null>(null);
  const [pin, setPin] = useState<Place | null>(null);
  const [saved, setSaved] = useState<Saved[]>(loadSaved);
  const [news, setNews] = useState<Record<string, { now: Situation; what: string[] }>>({});
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [candidates, setCandidates] = useState<Place[]>([]);
  const [big, setBig] = useState(false); // on a phone: the map strip made large enough to tap
  const phone = usePhone();
  const session = useRef(crypto.randomUUID());
  const stop = useRef<AbortController | null>(null);
  const nextId = useRef(0);
  const latest = useRef<HTMLElement>(null);

  const places = useMemo(() => saved.map((s) => s.seen.place), [saved]);
  const look = useCallback((f: Omit<Focus, "n">) => setFocus((old) => ({ ...f, n: (old?.n ?? 0) + 1 })), []);
  const lookAt = useCallback((s: Situation) => {
    const far = Math.max(12, Math.min(50, s.fires[0]?.km ?? 12, s.evacuations[0]?.km ?? 50));
    look({ refs: [...s.evacuations.filter((e) => e.km === 0), ...s.fires.slice(0, 1)].map((r) => r.ref), at: s.place, km: far });
  }, [look]);

  useEffect(() => {
    getHealth().then(setHealth).catch(() => {});
    const load = () => { if (!document.hidden) getMap().then((d) => { setData(d); setMapError(""); }).catch((e) => setMapError(e.message)); };
    load();
    const timer = setInterval(load, REFRESH_MS);
    document.addEventListener("visibilitychange", load);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", load); };
  }, []);

  useEffect(() => storeSaved(saved), [saved]);
  useEffect(() => { // compare each saved place with what the user last saw
    if (!data) return;
    for (const s of loadSaved().filter((x) => x.source === data.source))
      checkPlace({ point: s.seen.place })
        .then((now) => setNews((n) => ({ ...n, [s.seen.place.label]: { now, what: changes(s.seen, now) } })))
        .catch(() => {});
  }, [data]);
  // Keep the top of the newest turn in view: that is where an order or alert is stated.
  const last = turns.at(-1);
  useEffect(() => { latest.current?.scrollIntoView?.({ block: "start", behavior: "smooth" }); }, [last?.id, last?.places[0]?.headline]);
  // What started a turn (an example, a follow-up) may have gone with it: the focus goes to the turn.
  useEffect(() => { if (document.activeElement === document.body) latest.current?.focus({ preventScroll: true }); }, [last?.id]);

  const patch = (id: number, change: (t: Turn) => Partial<Turn>) =>
    setTurns((all) => all.map((t) => (t.id === id ? { ...t, ...change(t) } : t)));
  const open = (question: string | null): number => {
    const id = nextId.current++;
    setTurns((all) => [...all, { id, question, work: [], places: [], ui: [], answer: null, error: null }]);
    return id;
  };

  const check = async (where: { place: string } | { point: Place }) => {
    setCandidates([]); setBig(false);
    const id = open(null);
    try {
      const s = await checkPlace(where);
      patch(id, () => ({ places: [s] }));
      lookAt(s);
    } catch (e) {
      patch(id, () => ({ error: (e as Error).message }));
      if (e instanceof ApiError) setCandidates(e.candidates);
    }
  };

  const submit = async (question: string) => {
    if (!question.trim() || busy) return;
    setText(""); setBusy(true); setCandidates([]); setBig(false);
    const id = open(question.trim());
    let found: Situation[] = [];
    const place = (s: Situation) => {
      found = withPlace(found, s);
      const next = found;
      patch(id, () => ({ places: next }));
    };
    stop.current = new AbortController();
    try {
      await ask({ session: session.current, question: question.trim(), pin, saved: places }, (e) => {
        if (e.type === "answer") {
          if (e.situation) place(e.situation);
          patch(id, () => ({ answer: e })); // its `lead` is the headline already shown for that place
        } else if (e.type === "step") {
          patch(id, (t) => ({ work: [...t.work.map((w) => (w.tool === "check_place" ? w : { ...w, done: true })),
            { tool: e.tool, place: String(e.args.place ?? ""), done: false }] }));
        } else {
          const ui = e.ui;
          patch(id, (t) => ({ work: t.work.map((w) => ({ ...w, done: true })) }));
          if (ui.type === "situation") { place(ui.situation); if (found[0] === ui.situation) lookAt(ui.situation); }
          else if (ui.type === "focus") look({ refs: ui.refs });
          else patch(id, (t) => ({ ui: [...t.ui, ui] }));
        }
      }, stop.current.signal);
    } catch (e) {
      patch(id, () => ({ error: (e as Error).name === "AbortError" ? "Stopped." : (e as Error).message }));
    } finally { setBusy(false); }
  };

  const dropPin = (p: Place) => { setPin(p); void check({ point: p }); };
  const save = (s: Situation) => {
    let label = s.place.label;
    if (label === "your pin") {
      label = window.prompt("Name this place", "Home")?.trim().slice(0, 60) ?? "";
      if (!label || label.toLowerCase() === "pin") return;
    }
    const seen = { ...s, place: { ...s.place, label } };
    setSaved((all) => [...all.filter((x) => x.seen.place.label !== label), { source: data?.source ?? "live", seen }].slice(-10));
  };
  const markSeen = (label: string, now: Situation) => {
    if (now.level !== "unknown") setSaved((all) => all.map((x) => (x.seen.place.label === label ? { ...x, seen: now } : x)));
    setNews((n) => { const { [label]: _, ...rest } = n; return rest; });
    setBig(false);
    const id = open(null);
    patch(id, () => ({ places: [now] }));
    lookAt(now);
  };

  const home = turns.length === 0;
  const off = !!health && !health.ai;
  const labels = places.map((p) => p.label);
  const mine = (
    <SavedPlaces saved={saved.filter((s) => s.source === (data?.source ?? s.source))} news={news}
      onOpen={(place, now) => (now ? markSeen(place.label, now) : void check({ point: place }))}
      onRemove={(label) => setSaved((all) => all.filter((x) => x.seen.place.label !== label))} />
  );

  const talk = (
    <div className="talk" key="talk" aria-live="polite">
      {home ? <h1>What do official wildfire records say about a place?</h1> : <>
        {data ? <Gaps data={data} /> : mapError && <p className="gap" role="alert">{mapError}</p>}
        {turns.map((t, i) => (
          <TurnView key={t.id} ref={i === turns.length - 1 ? latest : undefined} turn={t} data={data} phone={phone}
            followUps={i === turns.length - 1 && !busy} savedLabels={labels} onSave={save} onAsk={submit}
            onShow={(s) => { lookAt(s); setBig(true); }}
            onResult={(ui) => patch(t.id, (x) => ({ ui: [...x.ui, ui] }))} />
        ))}
        {candidates.length > 0 && <div className="choices">{candidates.map((c) => <button key={c.label} onClick={() => check({ point: c })}>{c.label}</button>)}</div>}
        {mine}
      </>}
    </div>
  );
  const bar = (
    <div className={off ? "askbar off" : "askbar"} key="bar" onFocus={() => setBig(false)}>
      <Prompt
        label={off ? "Name a B.C. community (AI is off, records still work)" : home ? "Community, address or question" : "Ask another question"}
        placeholder={phone ? (home ? "Community, address or question" : "Ask another question")
          : home ? "1435 Water St, Kelowna"
          : last?.places[0]?.level === "inside_order" ? "How do I register once I am out?" : "Community, address or question"}
        go={home ? "Check" : "Ask"} value={text} onChange={setText} onSubmit={(q) => void submit(q)}
        onStop={() => stop.current?.abort()} busy={busy} />
    </div>
  );
  const rest = home && (
    <div className="rest" key="rest">
      <div>
        {mine}
        <div className="choices">{IDEAS.map((q) => <button key={q} onClick={() => submit(q)}>{q}</button>)}</div>
        <OnTheMap data={data} error={mapError} />
      </div>
      <section className="board">
        <h2>Looking after more than one place?</h2>
        <p>Build a board for your buildings. It ranks them by official status and shows who is doing what.</p>
        <a className="button primary" href="/boards">Build a board</a>
      </section>
    </div>
  );
  const panel = <main className={home ? "panel home" : "panel"} key="panel">{phone ? [talk, rest, bar] : [talk, bar, rest]}</main>;
  const map = (
    <div className={!phone ? "mapbox" : big ? "mapbox big" : "mapbox strip"} key="map">
      {phone && <button className="resize" aria-expanded={big} onClick={() => setBig(!big)}><span>{big ? "Smaller map" : "Larger map"}</span></button>}
      <FireMap data={data} focus={focus} pin={pin} saved={places} onPin={dropPin} onAsk={submit} />
    </div>
  );

  return (
    <div className="app">
      <Drill source={data?.source} />
      <Top on="map" />
      {/* On a phone the map is above the talk, on a wide screen beside it: the reading order follows. */}
      <div className="split">{phone ? [map, panel] : [panel, map]}</div>
    </div>
  );
}
