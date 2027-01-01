import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import {
  ask, checkPlace, getHealth, getMap, getSuggestions, type Have, type Health, type MapData, type Place, type Situation,
} from "./api";
import { Counts, Gaps, SavedPlaces, TurnView, type Turn } from "./cards";
import { Icon } from "./icons";
import { Danger, Drill, EMERGENCY_INFO, Head, Panel, Prompt, type Cover } from "./ui";
import "./styles.css";
import { FireMap, type Focus } from "./Map";
import { changes, loadSaved, report, storeSaved, type News, type Saved } from "./saved";

const REFRESH_MS = 300_000;
// An example, and where the drawing has it, the shorter words a phone shows.
const IDEAS = [
  ["flame", "Is anything burning near Kelowna?"],
  ["bag", "I have two dogs and no car. Help me get ready.", "Two dogs and no car. Help me get ready."],
  ["book", "What does an evacuation alert mean?"],
] as const;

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

const same = (a: Place, b: Place) => a.label === b.label && a.lat === b.lat && a.lon === b.lon;
/** What has been made for a place in this conversation, so that it is not suggested again. */
function made(turns: Turn[], place: Place, saved: boolean): Have[] {
  const ui = turns.filter((t) => t.places.some((s) => same(s.place, place))).flatMap((t) => [...t.ui, ...t.made]);
  const has = (type: "plan" | "message") => ui.some((u) => u.type === type && u.place === place.label);
  return [
    ...(["plan", "message"] as const).filter(has),
    ...(saved || ui.some((u) => u.type === "watch" && u.situation.place.label === place.label) ? ["save" as const] : []),
  ];
}

/** Places already seen in this conversation, most recent last, without the pin or saved places. */
function earlierPlaces(turns: Turn[], saved: Place[]): Place[] {
  const keep = new Set(saved.map((p) => p.label.trim().toLowerCase()));
  const seen = new Map<string, Place>();
  for (const s of turns.flatMap((t) => t.places)) {
    const key = s.place.label.trim().toLowerCase();
    if (s.place.label === "your pin" || keep.has(key)) continue;
    seen.delete(key);
    seen.set(key, s.place);
  }
  return [...seen.values()].slice(-20);
}

export function App() {
  const phone = usePhone();
  const [health, setHealth] = useState<Health | null>(null);
  const [data, setData] = useState<MapData | null>(null);
  const [mapError, setMapError] = useState("");
  const [focus, setFocus] = useState<Focus | null>(null);
  const [pin, setPin] = useState<Place | null>(null);
  const [saved, setSaved] = useState<Saved[]>(loadSaved);
  const [news, setNews] = useState<News>({});
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [big, setBig] = useState(false); // on a phone: the map made large enough to tap
  const [picking, setPicking] = useState(false); // "Drop a pin": the next tap on the map is a place
  const [cover, setCover] = useState<Cover>(); // what lies over the map
  const [noMap, setNoMap] = useState(false);
  const kept = useRef(saved); // for answers that arrive later
  const session = useRef(crypto.randomUUID());
  const stop = useRef<AbortController | null>(null);
  const nextId = useRef(0);
  const latest = useRef<HTMLElement>(null);
  const bar = useRef<HTMLDivElement>(null);

  const places = useMemo(() => saved.map((s) => s.seen.place), [saved]);
  const look = useCallback((f: Omit<Focus, "n">) => setFocus((old) => ({ ...f, n: (old?.n ?? 0) + 1 })), []);
  const lookAt = useCallback((s: Situation) => {
    // A phone's strip of map is short: frame a place closer there, so that it can still be seen.
    const far = Math.max(phone ? 4 : 12, Math.min(50, s.fires[0]?.km ?? 12, s.evacuations[0]?.km ?? 50));
    look({ refs: [...s.evacuations.filter((e) => e.km === 0), ...s.fires.slice(0, 1)].map((r) => r.ref), at: s.place, km: far });
  }, [look, phone]);

  /** Compare a saved place with what the user last saw there. */
  const compare = useCallback((place: Place, now: Situation) => {
    const entry = kept.current.find(({ seen: { place: p } }) => p.label === place.label && p.lat === place.lat && p.lon === place.lon);
    if (!entry) return;
    setNews((n) => ({ ...n, [place.label]: { now, what: report(entry.seen, now) } }));
    // Saved from a wider or narrower search: from here on it is compared at the distance it is checked at.
    if (entry.seen.radius_km !== now.radius_km && !changes(entry.seen, now).length)
      setSaved((all) => all.map((x) => (x === entry ? { ...x, seen: { ...now, place } } : x)));
  }, []);
  /** Say so, but never in place of a change already found. */
  const failed = useCallback((labels: string[]) => setNews((n) => ({
    ...n, ...Object.fromEntries(labels.filter((l) => n[l] === undefined || n[l] === "failed" || !n[l].what.length).map((l) => [l, "failed" as const])),
  })), []);
  const recheck = useCallback((place: Place) => {
    checkPlace({ point: place }).then((now) => compare(place, now)).catch(() => failed([place.label]));
  }, [compare, failed]);

  useEffect(() => {
    getHealth().then(setHealth).catch(() => {});
    const load = () => {
      if (!document.hidden) getMap().then((d) => { setData(d); setMapError(""); })
        .catch((e) => { setMapError(e.message); failed(kept.current.map((s) => s.seen.place.label)); });
    };
    load();
    const timer = setInterval(load, REFRESH_MS);
    document.addEventListener("visibilitychange", load);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", load); };
  }, [failed]);

  useEffect(() => { kept.current = saved; storeSaved(saved); }, [saved]);
  useEffect(() => {
    if (data) for (const s of kept.current) if (s.source === data.source) recheck(s.seen.place);
  }, [data, recheck]);
  // Keep the top of the newest turn in view: that is where an order or alert is stated, and what could not be checked.
  const last = turns.at(-1), unchecked = last?.ui.filter((u) => u.type === "unchecked").length;
  useEffect(() => { latest.current?.scrollIntoView?.({ block: "start", behavior: "smooth" }); }, [last?.id, last?.places[0]?.headline, unchecked]);
  // What started a turn (an example, a follow-up) may have gone with it: the focus goes to the turn.
  useEffect(() => { if (document.activeElement === document.body) latest.current?.focus({ preventScroll: true }); }, [last?.id]);

  const patch = (id: number, change: (t: Turn) => Partial<Turn>) =>
    setTurns((all) => all.map((t) => (t.id === id ? { ...t, ...change(t) } : t)));
  const open = (question: string | null): number => {
    const id = nextId.current++;
    setTurns((all) => [...all, { id, question, work: [], places: [], ui: [], made: [], suggestions: [], answer: null, error: null }]);
    return id;
  };

  /** Under its own name, or under the one a pin was given. */
  const isSaved = (place: Place) => places.some((p) => p.label === place.label || (p.lat === place.lat && p.lon === place.lon));

  // Once an answer or a check is on screen, what to do next is asked for. It never holds the answer up, and a
  // failure shows nothing: the status, the answer and the buttons stand without it.
  const settled = !!last?.places.length && (!!last.answer || last.question === null);
  useEffect(() => {
    if (!settled || !last) return;
    const [about] = last.places as [Situation];
    const asked = session.current;
    const others = new Map<string, Situation>(); // as each was last seen: a pin moves, and keeps its name
    for (const s of turns.flatMap((t) => t.places)) if (s.place.label !== about.place.label) others.set(s.place.label, s);
    const points = [about, ...[...others.values()].reverse().sort((a, b) => rank(a) - rank(b))].slice(0, 10).map((s) => s.place);
    getSuggestions({ points, radius_km: about.radius_km, question: last.question ?? "", have: made(turns, about.place, isSaved(about.place)) })
      // The records may have moved on since. Only an order is shown beside a status it does not match.
      .then(({ level, situation, suggestions }) => {
        if (asked !== session.current) return;
        if (level === "inside_order" && situation) {
          const seenOrder = turns.some((t) => t.places.some((p) => p.place.label === situation.place.label && p.level === "inside_order"));
          patch(last.id, (t) => {
            const hadUnchecked = t.ui.some((u) => u.type === "unchecked" && u.text.includes(situation.place.label));
            const ui = t.ui.filter((u) => !(u.type === "unchecked" && u.text.includes(situation.place.label) && !u.text.includes("; ")));
            return {
              suggestions,
              ui,
              ...(!seenOrder || hadUnchecked ? { places: withPlace(t.places, situation) } : {}),
            };
          });
        } else if (level === about.level || level === "inside_order") {
          patch(last.id, () => ({ suggestions }));
        }
      })
      .catch(() => {});
  }, [last?.id, settled]);

  const read = () => { setBig(false); setPicking(false); }; // back from the map to the talk
  const check = async (point: Place) => {
    read();
    const id = open(null), asked = session.current;
    try {
      const s = await checkPlace({ point });
      if (asked !== session.current) return;
      patch(id, () => ({ places: [s] }));
      lookAt(s);
      compare(point, s);
    } catch (e) {
      patch(id, () => ({ error: (e as Error).message }));
    }
  };

  const submit = async (question: string) => {
    if (!question.trim() || busy) return;
    setText(""); setBusy(true); read();
    // Put a touch keyboard away, so that the answer can be read.
    if (window.matchMedia?.("(pointer: coarse)").matches) (document.activeElement as HTMLElement).blur();
    const earlier = earlierPlaces(turns, places);
    const id = open(question.trim()), asked = session.current;
    let found: Situation[] = [];
    const place = (s: Situation) => {
      found = withPlace(found, s);
      const next = found;
      patch(id, () => ({ places: next }));
    };
    const controller = (stop.current = new AbortController());
    try {
      await ask({ session: asked, question: question.trim(), pin, saved: places, earlier }, (e) => {
        if (asked !== session.current) return;
        if (e.type === "answer") {
          if (e.situation) place(e.situation);
          patch(id, () => ({ answer: e })); // its `lead` is the status already shown for that place
        } else if (e.type === "step") {
          patch(id, (t) => ({ work: [...t.work.map((w) => (w.tool === "check_place" ? w : { ...w, done: true })),
            { tool: e.tool, place: String(e.args.place ?? ""), done: false }] }));
        } else {
          const ui = e.ui;
          patch(id, (t) => ({ work: t.work.map((w) => ({ ...w, done: true })) }));
          if (ui.type === "situation") { place(ui.situation); if (found[0] === ui.situation) lookAt(ui.situation); }
          else if (ui.type === "focus") look({ refs: ui.refs });
          else patch(id, (t) => ({ ui: [...t.ui.filter((u) => JSON.stringify(u) !== JSON.stringify(ui)), ui] })); // made twice, shown once
        }
      }, controller.signal);
    } catch (e) {
      patch(id, () => ({ error: (e as Error).name === "AbortError" ? "Stopped." : (e as Error).message }));
    } finally { if (asked === session.current) setBusy(false); }
  };

  const restart = () => {
    stop.current?.abort();
    session.current = crypto.randomUUID();
    setTurns([]); setText(""); setBusy(false); setPin(null); read();
    setFocus((old) => old && { n: old.n, refs: [] }); // the spot's marker goes; the view stays
    bar.current!.querySelector("textarea")!.focus();
    bar.current!.closest(".panel")!.querySelector(".scroll")!.scrollTop = 0;
  };

  const dropPin = (p: Place) => { setPin(p); void check(p); };
  const togglePicking = () => { setPicking(!picking); if (phone) setBig(!picking); };
  useEffect(() => {
    if (!picking) return;
    const cancel = (e: KeyboardEvent) => { if (e.key === "Escape") read(); };
    window.addEventListener("keydown", cancel);
    return () => window.removeEventListener("keydown", cancel);
  }, [picking]);

  const save = (s: Situation) => {
    let label = s.place.label;
    if (label === "your pin") {
      label = window.prompt("Name this place", "Home")?.trim().slice(0, 60) ?? "";
      if (!label || label.toLowerCase() === "pin") return;
    }
    const seen = { ...s, place: { ...s.place, label } };
    setSaved((all) => [...all.filter((x) => x.seen.place.label !== label), { source: data?.source ?? "live", seen }].slice(-10));
    setNews((n) => ({ ...n, [label]: { now: seen, what: report(seen, seen) } }));
    recheck(seen.place); // it may have been looked up a while ago, or at another distance
  };
  const markSeen = (label: string, now: Situation) => {
    if (now.level !== "unknown") setSaved((all) => all.map((x) => (x.seen.place.label === label ? { ...x, seen: now } : x)));
    setNews((n) => ({ ...n, [label]: { now, what: report(now, now) } }));
    read();
    const id = open(null);
    patch(id, () => ({ places: [now] }));
    lookAt(now);
  };

  const home = turns.length === 0;
  const off = !!health && !health.ai;
  const boards = !!health?.boards; // offered once the server says it has them
  const mine = (
    <SavedPlaces saved={saved.filter((s) => s.source === (data?.source ?? s.source))} news={news} title={!home}
      onOpen={(place, now) => (now ? markSeen(place.label, now) : void check(place))}
      onRemove={(label) => setSaved((all) => all.filter((x) => x.seen.place.label !== label))} />
  );

  const head = (
    <Head on="map" boards={boards} key="head">
      {!home && <button className="fresh round" aria-label="Start a new question" onClick={restart}><Icon name="pen" size={21} /></button>}
    </Head>
  );
  const hint = home ? "Community, address or question" : "Ask another question";
  const panel = (
    <Panel key="panel" phone={phone} big={big} onBig={(on) => { setBig(on); if (!on) setPicking(false); }} onCover={setCover}
      head={!phone && head}
      foot={<div ref={bar} onFocus={(e) => { if (e.target instanceof HTMLTextAreaElement) read(); }}>
        {off && <p className="aside">AI is off. Records work. A community name is enough.</p>}
        <Prompt label={hint} go={home ? "Check" : "Ask"} value={text} onChange={setText} onSubmit={(q) => void submit(q)}
          placeholder={!phone && last?.places[0]?.level === "inside_order" ? "How do I register once I am out?" : hint}
          onStop={() => stop.current?.abort()} busy={busy}
          tool={!noMap && <button type="button" aria-label="Drop a pin" aria-pressed={picking} onClick={togglePicking}><Icon name="pin" />Drop a pin</button>} />
        {phone && <p className="official">Orders and alerts: <a href={EMERGENCY_INFO} target="_blank" rel="noreferrer">EmergencyInfoBC</a></p>}
      </div>}>
      {home && (
        <div className="home">
          <h1>Ask about any place in B.C.</h1>
          <p className="lead">Answers come from official wildfire records.</p>
          <Counts data={data} error={mapError} onShow={(refs) => look({ refs })} />
          {mine}
          {!phone && boards && (
            <a className="boards card" href="/boards">
              <Icon name="building" size={21} />
              <span><b>Looking after several buildings?</b> <span className="soft">One board, ranked by official status.</span></span>
              <Icon name="next" size={17} weight={2} />
            </a>
          )}
          <div className="ideas">
            {IDEAS.map(([icon, long, short]) => {
              const q = (phone && short) || long;
              return <button key={icon} onClick={() => submit(q)}><Icon name={icon} />{q}</button>;
            })}
          </div>
        </div>
      )}
      <div className="talk" aria-live="polite">
        {!home && <>
          {data ? <Gaps data={data} /> : mapError && <p className="gap" role="alert">{mapError}</p>}
          {turns.map((t, i) => (
            <TurnView key={t.id} ref={i === turns.length - 1 ? latest : undefined} turn={t} earlier={turns.slice(0, i)} data={data} phone={phone}
              newest={i === turns.length - 1} followUps={i === turns.length - 1 && !busy} isSaved={isSaved} onSave={save} onAsk={submit}
              onShow={(s) => { lookAt(s); setBig(true); }}
              onResult={(ui) => patch(t.id, (x) => ({ made: [...x.made, ui] }))} />
          ))}
          {mine}
        </>}
      </div>
    </Panel>
  );
  const chart = (
    <div className="mapbox" key="map">
      {/* A phone's strip is for looking: a tap makes it large, and only then is a tap a place. */}
      <FireMap data={data} focus={focus} pin={pin} saved={places} onPin={dropPin} onAsk={submit} padding={cover} onBroken={setNoMap}
        onTap={phone && !big ? () => setBig(true) : undefined}
        picking={picking ? `${phone ? "Tap" : "Click"} the spot on the map to check it.` : undefined} />
    </div>
  );

  return (
    <div className={`app ${home ? "home" : "talking"}${big ? " big" : ""}`}>
      {phone && head}
      <Danger />
      <Drill source={data?.source} />
      {/* On a phone the map is above the talk, on a wide screen beside it: the reading order follows. */}
      {phone ? [chart, panel] : [panel, chart]}
    </div>
  );
}
