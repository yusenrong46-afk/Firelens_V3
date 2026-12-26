import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  ApiError, ask, checkPlace, getHealth, getMap, type Answer, type Health, type MapData, type Place, type Situation, type Ui,
} from "./api";
import { Actions, Extra, Route, Status } from "./cards";
import { FireMap, type Focus } from "./Map";
import { changes, loadSaved, storeSaved, type Saved } from "./saved";

type Turn = {
  id: number; question: string | null; steps: string[]; situation: Situation | null; ui: Ui[];
  answer: Answer | null; error: string | null;
};
const REFRESH_MS = 300_000;

const doing = (tool: string, args: Record<string, unknown>): string => ({
  check_place: `Checking official records for ${args.place === "pin" ? "your pin" : args.place}`,
  find_fires: "Searching fires across B.C.", find_evacuations: "Searching evacuation orders and alerts",
  show_on_map: "Moving the map", make_plan: "Building your checklist", draft_message: "Drafting a message",
  watch_place: "Setting up a saved place", search_guidance: "Looking up the guidance",
}[tool] ?? "Working");

/** Only **bold** and "- " lists; everything else is plain text. */
function Prose({ text }: { text: string }) {
  const bold = (s: string) => s.split(/\*\*(.+?)\*\*/g).map((p, i) => (i % 2 ? <strong key={i}>{p}</strong> : p));
  return <>{text.split(/\n+/).filter(Boolean).map((l, i) =>
    /^[-*] /.test(l) ? <p className="item" key={i}>{bold(l.slice(2))}</p> : <p key={i}>{bold(l)}</p>)}</>;
}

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
  useEffect(() => { latest.current?.scrollIntoView?.({ block: "start", behavior: "smooth" }); }, [last?.id, last?.situation]);

  const patch = (id: number, change: (t: Turn) => Partial<Turn>) =>
    setTurns((all) => all.map((t) => (t.id === id ? { ...t, ...change(t) } : t)));
  const open = (question: string | null): number => {
    const id = nextId.current++;
    setTurns((all) => [...all, { id, question, steps: [], situation: null, ui: [], answer: null, error: null }]);
    return id;
  };

  const check = async (where: { place: string } | { point: Place }) => {
    setCandidates([]);
    const id = open(null);
    try {
      const s = await checkPlace(where);
      patch(id, () => ({ situation: s }));
      lookAt(s);
    } catch (e) {
      patch(id, () => ({ error: (e as Error).message }));
      if (e instanceof ApiError) setCandidates(e.candidates);
    }
  };

  const submit = async (question: string) => {
    if (!question.trim() || busy) return;
    setText(""); setBusy(true); setCandidates([]);
    const id = open(question.trim());
    stop.current = new AbortController();
    try {
      await ask({ session: session.current, question: question.trim(), pin, saved: places }, (e) => {
        if (e.type === "step") patch(id, (t) => ({ steps: [...t.steps, doing(e.tool, e.args)] }));
        else if (e.type === "answer") patch(id, () => ({ answer: e, situation: e.situation }));
        else if (e.ui.type === "situation") lookAt(e.ui.situation);
        else if (e.ui.type === "focus") look({ refs: e.ui.refs });
        else patch(id, (t) => ({ ui: [...t.ui, e.ui] }));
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
    const id = open(null);
    patch(id, () => ({ situation: now }));
    lookAt(now);
  };

  const drill = data && data.source !== "live";
  const labels = places.map((p) => p.label);
  const missing = data && Object.entries(data.layers).filter(([, v]) => v.state === "unavailable").map(([k]) => k);
  const ideas = ["Is anything burning near Kelowna?", "I have two dogs and no car. Help me get ready in West Kelowna.", "What does an evacuation alert mean?"];

  return (
    <div className="app">
      {drill && <p className="drill">Drill: these fires are invented. This is not wildfire information.</p>}
      <main className="panel">
        <header>
          <h1>FireLens</h1>
          <p>{data ? `${drill ? "Invented drill records" : "Official B.C. records"}, ${data.taken_at_text}` : mapError || "Loading official records"}</p>
          <p className="emergency">In danger? Call <a href="tel:911">911</a>. Orders and alerts: <a href="https://www.emergencyinfobc.gov.bc.ca/" target="_blank" rel="noreferrer">EmergencyInfoBC</a></p>
        </header>
        {!!missing?.length && <p className="warning" role="alert">Could not load: {missing.join(", ")}. Missing records do not mean there are none.</p>}

        {saved.length > 0 && (
          <ul className="saved" aria-label="Saved places">
            {saved.filter((s) => s.source === (data?.source ?? s.source)).map(({ seen: { place, as_of } }) => {
              const item = news[place.label];
              return (
                <li key={place.label}>
                  <button onClick={() => item ? markSeen(place.label, item.now) : check({ point: place })}>
                    <strong>{place.label}</strong>
                    {item?.what.length ? <span className="changed">{item.what[0]}{item.what.length > 1 && `, and ${item.what.length - 1} more`}</span>
                      : <span>No change since {new Date(as_of).toLocaleDateString("en-CA", { month: "short", day: "numeric" })}</span>}
                  </button>
                  <button className="link" aria-label={`Remove ${place.label}`} onClick={() => setSaved((all) => all.filter((x) => x.seen.place.label !== place.label))}>Remove</button>
                </li>
              );
            })}
          </ul>
        )}

        <div className="talk" aria-live="polite">
          {turns.length === 0 && (
            <div className="start">
              <h2>What do you need to know?</h2>
              <p>Ask about a place, or tap the map to check an exact spot.</p>
              {ideas.map((q) => <button key={q} onClick={() => submit(q)}>{q}</button>)}
            </div>
          )}
          {turns.map((t, i) => (
            <article key={t.id} ref={i === turns.length - 1 ? latest : undefined}>
              {t.question && <p className="question">{t.question}</p>}
              {!t.answer && !t.error && !t.situation && <p className="working">{t.steps.at(-1) ?? "Looking at official records"}…</p>}
              {t.situation && <Status s={t.situation} onSave={save} saved={labels.includes(t.situation.place.label)} onShow={() => lookAt(t.situation!)} />}
              {t.answer && <div className="answer"><Prose text={t.answer.text} /></div>}
              {t.ui.map((u, k) => <Extra key={k} ui={u} onSave={save} savedLabels={labels} />)}
              {t.situation && !t.ui.some((u) => u.type === "plan") &&
                <Actions place={t.situation.place} onResult={(ui) => patch(t.id, (x) => ({ ui: [...x.ui, ...ui] }))} />}
              {t.answer && <Route answer={t.answer} />}
              {t.error && <p className="error" role="alert">{t.error}</p>}
              {i === turns.length - 1 && !busy && t.answer?.follow_ups.map((q) => <button className="follow" key={q} onClick={() => submit(q)}>{q}</button>)}
            </article>
          ))}
          {candidates.map((c) => <button className="follow" key={c.label} onClick={() => check({ point: c })}>{c.label}</button>)}
        </div>

        <form className="ask" onSubmit={(e: FormEvent) => { e.preventDefault(); void submit(text); }}>
          <label htmlFor="q">{health && !health.ai ? "Name a B.C. community (AI is off, records still work)" : "Ask about a place, a fire, or what to do"}</label>
          <div>
            <input id="q" value={text} maxLength={1000} onChange={(e) => setText(e.target.value)} placeholder="Is my family in Vernon affected?" autoComplete="off" />
            {busy ? <button type="button" onClick={() => stop.current?.abort()}>Stop</button> : <button className="primary" disabled={!text.trim()}>Ask</button>}
          </div>
        </form>
      </main>
      <FireMap data={data} focus={focus} pin={pin} saved={places} onPin={dropPin} onAsk={submit} />
    </div>
  );
}
