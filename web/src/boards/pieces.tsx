/** What both the draft screens and the saved board are made of. */

import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { ApiError, type BuildEvent, type MapData, type Person, type Place, type Preview, type Question, type Spot } from "../api";
import { FireMap, type Focus, type Site as MapSite } from "../Map";
import { offView } from "./lib";

export function useNarrow(): boolean {
  const query = () => window.matchMedia?.("screen and (max-width: 800px)");
  const [narrow, setNarrow] = useState(() => query()?.matches ?? false);
  useEffect(() => {
    const media = query();
    // Printing swaps the media under the page. Rearranging the board then prints blank sheets.
    const on = () => { if (!window.matchMedia("print").matches) setNarrow(media!.matches); };
    media?.addEventListener("change", on);
    return () => media?.removeEventListener("change", on);
  }, []);
  return narrow;
}

/** A build or a correction, as its events arrive. What was shown stays until something replaces it. */
export function useBuild() {
  const [shown, setShown] = useState<Preview | Question | null>(null);
  const [steps, setSteps] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const running = useRef<AbortController | null>(null);
  useEffect(() => () => running.current?.abort(), []);

  /** Resolves with what was thrown, so that the caller can act on its status. */
  const run = async (start: (on: (e: BuildEvent) => void, signal: AbortSignal) => Promise<void>): Promise<ApiError | null> => {
    running.current?.abort();
    const mine = (running.current = new AbortController());
    setBusy(true); setSteps([]); setError("");
    try {
      await start((e) => {
        if (e.type === "step") setSteps((s) => [...s, e.step]);
        else if (e.type === "failed") setError(e.message);
        else setShown(e);
      }, mine.signal);
      return null;
    } catch (e) {
      if ((e as Error).name === "AbortError") return null;
      setError((e as Error).message);
      return e as ApiError;
    } finally {
      if (running.current === mine) setBusy(false);
    }
  };
  const stop = () => running.current?.abort();
  const clear = () => { stop(); setShown(null); setError(""); };
  return { shown, setShown, steps, error, setError, busy, run, stop, clear };
}
export type Build = ReturnType<typeof useBuild>;

const STEP: Record<string, string> = {
  planning: "Reading what you wrote", "finding addresses": "Finding addresses", checking: "Checking official records",
};

export function Steps({ steps }: { steps: string[] }) {
  const list = steps.length ? steps : ["planning"];
  return (
    <ul className="steps" aria-label="Progress" aria-live="polite">
      {list.map((step, i) => <li key={i} className={i < list.length - 1 ? "done" : ""}>{STEP[step] ?? step}</li>)}
    </ul>
  );
}

/** One question for each address with no single match. Nothing is picked for the person. */
export function Ask({ id, question, onAnswer }: { id: string; question: Question; onAnswer: (choices: Record<string, Spot | string>) => void }) {
  const [picked, setPicked] = useState<Record<string, number>>({});
  const [typed, setTyped] = useState<Record<string, string>>({});
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const choices: Record<string, Spot | string> = {};
    for (const q of question.sites) {
      const i = q.candidates.length ? picked[q.name] : -1;
      const choice = i === -1 ? typed[q.name]?.trim() : q.candidates[i ?? -2];
      if (!choice) return;
      choices[q.name] = choice;
    }
    onAnswer(choices);
  };
  return (
    <form id={id} className="asks" onSubmit={submit}>
      {question.sites.map((q, n) => {
        const elsewhere = !q.candidates.length || picked[q.name] === -1;
        return (
          <div key={q.name} className="question" role="group" aria-labelledby={`${id}-${n}`}>
            <h2 id={`${id}-${n}`}>Where is {q.name}?</h2>
            <p className="soft">{q.candidates.length ? `You wrote “${q.address}”.` : `No match for “${q.address}”.`}</p>
            {q.candidates.length > 0 && [...q.candidates, null].map((c, i) => (
              <label key={i} className="option">
                <input type="radio" name={`${id}-${n}`} required checked={picked[q.name] === (c ? i : -1)}
                  onChange={() => setPicked((p) => ({ ...p, [q.name]: c ? i : -1 }))} />
                <span><b>{c ? c.label : "Somewhere else"}</b>{!c && <span className="soft"> type the address</span>}</span>
              </label>
            ))}
            {elsewhere && (
              <label className="field">Address of {q.name}
                <input type="text" required maxLength={120} value={typed[q.name] ?? ""}
                  onChange={(e) => setTyped((t) => ({ ...t, [q.name]: e.target.value }))} />
              </label>
            )}
          </div>
        );
      })}
    </form>
  );
}

const NOBODY_SAVED: Place[] = [];

/** The map, with a way back to the buildings that are off it. */
export function MapPane({ data, sites, near, onSite }: {
  data: MapData | null; sites: MapSite[]; near: string[]; onSite?: (id: string) => void;
}) {
  const pane = useRef<HTMLDivElement>(null);
  const [hidden, setHidden] = useState<string[]>([]);
  const [focus, setFocus] = useState<Focus | null>(null);
  const off = sites.filter((s) => hidden.includes(s.id)).map((s) => s.n);
  const framed = useRef(false);

  // Once, when there are records to frame: a refresh must not move a map someone is reading.
  useEffect(() => {
    if (framed.current || !data || !near.length) return;
    framed.current = true;
    setFocus({ refs: near, n: 1 });
  }, [data, near]);

  useEffect(() => { // printed, the map keeps its size on screen, which its markers need, and is scaled to the paper
    const style = () => pane.current!.style;
    const fit = () => {
      const { offsetWidth: w, offsetHeight: h } = pane.current!;
      if (w && h) Object.assign(style(), { width: `${w}px`, height: `${h}px`, zoom: String(Math.min(1, 700 / w, 440 / h)) });
    };
    const back = () => { Object.assign(style(), { width: "", height: "", zoom: "" }); };
    window.addEventListener("beforeprint", fit);
    window.addEventListener("afterprint", back);
    return () => { window.removeEventListener("beforeprint", fit); window.removeEventListener("afterprint", back); };
  }, []);

  return (
    <div ref={pane} className={`pane ${off.length ? "chipped" : ""}`}>
      {off.length > 0 && (
        <button type="button" className="offview" onClick={() => {
          setFocus((f) => ({ refs: [], n: (f?.n ?? 0) + 1 }));
          pane.current?.querySelector("canvas")?.focus({ preventScroll: true }); // this button is about to go
        }}>
          {offView(off)} <span>Show all</span>
        </button>
      )}
      <FireMap data={data} focus={focus} pin={null} saved={NOBODY_SAVED} sites={sites} onSite={onSite} onView={setHidden} />
    </div>
  );
}

/** A button that asks again before it does something that cannot simply be taken back. */
export function Confirm({ go, ask, yes, onYes }: { go: string; ask: string; yes: string; onYes: () => Promise<void> }) {
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState("");
  const was = useRef(false);
  if (!asking) return <button type="button" className="danger" autoFocus={was.current} onClick={() => { was.current = true; setAsking(true); }}>{go}</button>;
  return (
    <div className="confirm">
      <p>{ask}</p>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="row">
        <button type="button" className="danger" onClick={() => onYes().catch((e: Error) => setError(e.message))}>{yes}</button>
        <button type="button" autoFocus onClick={() => { setAsking(false); setError(""); }}>Keep it</button>
      </div>
    </div>
  );
}

export type Field = {
  key: string; label: string; value?: string; required?: boolean; max: number; placeholder?: string;
  /** "person": pick someone on the board or name someone new. */
  kind?: "person" | "choice"; options?: [string, string][];
};
const NEW = "new";

/** The person a form chose: an id, or the name of someone to add first. "" is nobody. */
export function who(values: Record<string, string>, key: string, people: Person[]): { ref: string; add?: string } {
  if (values[key] !== NEW) return { ref: values[key] ?? "" };
  const name = (values[`${key}.new`] ?? "").trim();
  const known = people.find((p) => p.name.toLowerCase() === name.toLowerCase());
  return known ? { ref: known.id } : { ref: name, add: name || undefined };
}

/**
 * A short form that keeps what was typed when saving fails. Where an address has no single match,
 * the places offered are buttons, and choosing one saves with it.
 */
export function Form({ fields, people = [], go, onSave, children }: {
  fields: Field[]; people?: Person[]; go: string; children?: ReactNode;
  onSave: (values: Record<string, string>, spot?: Spot) => Promise<void>;
}) {
  const [values, setValues] = useState<Record<string, string>>(() => Object.fromEntries(
    fields.map((f) => [f.key, f.value ?? (f.kind === "person" && !people.length ? NEW : "")])));
  const [error, setError] = useState("");
  const [offered, setOffered] = useState<Place[]>([]);
  const [busy, setBusy] = useState(false);
  const id = useId();
  const set = (key: string, value: string) => setValues((v) => ({ ...v, [key]: value }));
  const save = async (spot?: Spot) => {
    setBusy(true); setError(""); setOffered([]);
    try {
      await onSave(values, spot);
    } catch (e) {
      setError((e as Error).message);
      setOffered((e as ApiError).candidates ?? []);
    } finally { setBusy(false); }
  };

  return (
    <form className="form" onSubmit={(e) => { e.preventDefault(); void save(); }}>
      {fields.map((f) => {
        const text = (key: string, label: string) => (
          <label className="field" key={key}>{label}
            <input type="text" id={`${id}-${key}`} maxLength={f.max} required={f.required} placeholder={f.placeholder} value={values[key] ?? ""}
              onChange={(e) => set(key, e.target.value)} />
          </label>
        );
        if (!f.kind || (f.kind === "person" && !people.length)) return text(f.kind ? `${f.key}.new` : f.key, f.label);
        const options = f.options ?? [["", "Nobody"], ...people.map((p) => [p.id, p.name]), [NEW, "Someone else"]];
        return (
          <div key={f.key} className="pair">
            <label className="field">{f.label}
              <select value={values[f.key]} onChange={(e) => set(f.key, e.target.value)}>
                {options.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
            {f.kind === "person" && values[f.key] === NEW && text(`${f.key}.new`, "Their name")}
          </div>
        );
      })}
      {error && <p className="error" role="alert">{error}</p>}
      {offered.length > 0 && (
        <div className="offered" role="group" aria-label="Places that match">
          {offered.map((p) => <button type="button" key={`${p.label} ${p.lat} ${p.lon}`} onClick={() => save(p)}>{p.label}</button>)}
        </div>
      )}
      <div className="row"><button className="primary" disabled={busy}>{go}</button>{children}</div>
    </form>
  );
}
