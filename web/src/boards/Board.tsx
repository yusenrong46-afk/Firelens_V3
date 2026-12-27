/** A saved board, at /b/<id>#<token>. */

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import {
  approveBuild, build as askBuild, changeBoard, getBoard, getHealth, getMap, undoBoard,
  type ApiError, type BoardView, type Health, type MapData, type Op, type Preview, type Site, type Task,
} from "../api";
import { Drill, Num, Plate, Prompt, Sheet, Tag, Top, useCopy, EMERGENCY_INFO } from "../ui";
import { Unavailable } from "./draft";
import {
  evacuationsDown, forgetBoard, hideKey, keepBoard, lastSeen, myBoards, news, ordered, problems, see, shortTime, urgent, urgentRefs, type Seen,
} from "./lib";
import { MapPane, Steps, useBuild, useNarrow } from "./pieces";
import { AddSiteSheet, ChangeSheet, LinkText, Message, PersonSheet, ShareSheet, SiteSheet, StepList, TaskSheet, TitleSheet } from "./sheets";

const REFRESH_MS = 300_000;
const MOVED = "Someone else changed this board, so that was not saved. It has been loaded again: check it, then try again.";

type Open =
  | { kind: "share" | "message" | "add-site" | "title" }
  | { kind: "site"; id: string }
  | { kind: "task" | "person"; id?: string };
type Notice = { text: string; undo?: boolean };

/** The board as loaded, and the only way it is written: one write at a time, each on the newest version. */
function useBoard(id: string, token: string) {
  const [view, setView] = useState<BoardView | null>(null);
  const [data, setData] = useState<MapData | null>(null);
  const [gone, setGone] = useState(false);
  const [down, setDown] = useState("");
  const [loaded, setLoaded] = useState("");
  const latest = useRef<BoardView | null>(null);
  const before = useRef<{ source: string; seen: Seen } | null>(null);
  const queue = useRef<Promise<unknown>>(Promise.resolve());

  const accept = useCallback((next: BoardView) => {
    if (latest.current && next.version < latest.current.version) return; // a slow reload must not undo a change
    latest.current = next;
    // What changed is measured from the visit before this one, so it is read once, before it is overwritten.
    if (before.current?.source !== next.source) before.current = { source: next.source, seen: lastSeen(id, next.source) };
    for (const [site, entry] of Object.entries(see(next))) before.current.seen[site] ??= entry;
    keepBoard({ id, token, role: next.role, title: next.board.title });
    setView(next); setDown(""); setLoaded(new Date().toISOString());
  }, [id, token]);

  const load = useCallback(async () => {
    void getMap().then(setData, () => {});
    try {
      accept(await getBoard(id, token));
    } catch (e) {
      if ((e as ApiError).status === 404) setGone(true);
      else setDown((e as Error).message);
    }
  }, [id, token, accept]);

  useEffect(() => {
    void load();
    const again = () => { if (!document.hidden) void load(); };
    const timer = setInterval(again, REFRESH_MS);
    document.addEventListener("visibilitychange", again);
    window.addEventListener("online", again);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", again); window.removeEventListener("online", again); };
  }, [load]);

  const write = useCallback((send: (now: BoardView) => Promise<BoardView>) => {
    const done = queue.current.then(async () => accept(await send(latest.current!)));
    queue.current = done.catch(() => {});
    return done;
  }, [accept]);

  return { view, data, gone, setGone, down, loaded, load, write, latest, since: before.current?.seen ?? {} };
}

export function Board({ id, token, fresh, onFreshSeen, onDeleted }: {
  id: string; token: string; fresh: boolean; onFreshSeen: () => void; onDeleted: (title: string) => void;
}) {
  const narrow = useNarrow();
  const { view, data, gone, setGone, down, loaded, load, write, latest, since } = useBoard(id, token);
  const [health, setHealth] = useState<Health | null>(null);
  const [open, setOpen] = useState<Open | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [ticked, setTicked] = useState<Record<string, boolean | undefined>>({});
  const [all, setAll] = useState(false);
  const [words, setWords] = useState("");
  const [asked, setAsked] = useState("");
  const change = useBuild();
  const viewToken = useRef("");
  const bar = useRef<HTMLDivElement>(null);
  // Bumped when what had the focus is gone or disabled: it goes to the change box, or the first button beside it.
  const [home, setHome] = useState(0);
  useEffect(() => { if (home) (bar.current?.querySelector("input") ?? bar.current?.querySelector("button"))?.focus(); }, [home]);
  const edit = view?.role === "edit";
  useEffect(() => { getHealth().then(setHealth, () => {}); }, []);
  useEffect(() => { // printing from the browser's own menu
    window.addEventListener("beforeprint", hideKey);
    return () => window.removeEventListener("beforeprint", hideKey);
  }, []);

  if (gone) return <Missing id={id} />;
  if (!view) return <Waiting down={down} retry={load} />;

  const sites = ordered(view.board.sites, view.sites);
  const number = new Map(sites.map((s, i) => [s.id, i + 1]));
  const situation = (s: Site) => view.sites[s.id]!.situation;
  const person = (ref: string | null) => view.board.people.find((p) => p.id === ref)?.name;
  const noteFor = (s: Site) => news(since[s.id], situation(s));
  const records = problems(view.sites);
  const evacDown = evacuationsDown(records);
  const inside = sites.filter((s) => urgent(situation(s).level));
  const summary = view.board.blocks.some((b) => b.type === "summary");
  const plated = !summary ? [] : all ? inside : inside.slice(0, 4);
  const close = () => setOpen(null);

  const save = async (ops: Op[]) => {
    try {
      await write((now) => changeBoard(id, token, now.version, ops));
    } catch (e) {
      const { status } = e as ApiError;
      if (status === 404) setGone(true);
      if (status !== 409) throw e;
      await load();
      throw new Error(MOVED);
    }
  };
  const goHome = () => setHome((n) => n + 1);
  const removed = () => { close(); goHome(); setNotice({ text: "Removed.", undo: true }); };
  const cancel = () => { change.clear(); goHome(); };
  const undo = async () => {
    setNotice(null);
    try {
      await write((now) => undoBoard(id, token, now.version));
      setNotice({ text: "Undone." });
    } catch (e) {
      if ((e as ApiError).status === 409) await load();
      setNotice({ text: (e as Error).message });
    }
    goHome(); // the Undo button has gone
  };
  const tick = async (task: Task, done: boolean) => {
    setTicked((t) => ({ ...t, [task.id]: done }));
    setNotice(null);
    try {
      await save([{ op: "update_task", task: task.id, done }]);
    } catch (e) {
      setNotice({ text: (e as Error).message });
    } finally { // back to what the board says, unless it has been clicked again since
      setTicked((t) => (t[task.id] === done ? { ...t, [task.id]: undefined } : t));
    }
  };

  const propose = async (text: string) => {
    setNotice(null); setAsked(text); change.setShown(null);
    const failed = await change.run((on, signal) => askBuild({ text, board: id, version: latest.current!.version }, token, on, signal));
    if (failed?.status === 404) setGone(true);
    if (failed?.status === 409) { await load(); change.setError(MOVED); }
  };
  const apply = async (preview: Preview) => {
    try {
      await approveBuild(preview);
    } catch (e) {
      const failed = e as ApiError;
      if (failed.preview) change.setShown(failed.preview);
      else if (failed.status === 409) { // what was typed stays in the box
        cancel();
        await load();
        return setNotice({ text: MOVED });
      }
      return change.setError(failed.message);
    }
    cancel(); setWords("");
    await load();
    setNotice({ text: "Changed.", undo: true });
  };

  const showSite = (site: string) => {
    const row = document.getElementById(`row-${site}`);
    row?.scrollIntoView?.({ block: "center", behavior: "smooth" });
    row?.querySelector("button")?.focus({ preventScroll: true });
  };
  const name = (s: Site) => <button type="button" className="name" onClick={() => setOpen({ kind: "site", id: s.id })}>{s.name}</button>;

  const pane = view.board.blocks.some((b) => b.type === "map") && (
    <MapPane data={data} onSite={showSite} near={urgentRefs(sites.map((s) => view.sites[s.id]!))} sites={sites.map((s, i) => ({
      id: s.id, n: i + 1, name: s.name, lat: s.spot.lat, lon: s.spot.lon, level: situation(s).level }))} />
  );

  const plates = (plated.length > 0) && (
    <div className="plates" key="summary">
      {plated.map((s, i) => (
        <div key={s.id} className="plate-box" id={narrow ? `row-${s.id}` : undefined}>
          <Plate level={situation(s).level} word={situation(s).status} title={s.name}>
            <p>{[situation(s).act, noteFor(s)].filter(Boolean).join(" ")}</p>
          </Plate>
          <button type="button" className="cover" autoFocus={all && i === 4} aria-label={`Open ${s.name}`} onClick={() => setOpen({ kind: "site", id: s.id })} />
        </div>
      ))}
      {inside.length > plated.length && <button type="button" className="all" onClick={() => setAll(true)}>Show all {inside.length}</button>}
    </div>
  );

  const table = () => (
    <table className="sites">
      <thead><tr><th>Building</th><th>Official status</th><th>Looked after by</th></tr></thead>
      <tbody>
        {sites.map((s) => (
          <tr key={s.id} id={`row-${s.id}`}>
            <th scope="row">
              <div className="cell">
                <Num n={number.get(s.id)!} level={situation(s).level} />
                <div>{name(s)}<span className="soft">{[s.spot.label, s.detail].filter(Boolean).join(", ")}</span></div>
              </div>
            </th>
            <td>
              <Tag of={situation(s)} /><br />
              <span className="soft">{situation(s).nearest}</span>
              {noteFor(s) && !plated.includes(s) && <span className="news">{noteFor(s)}</span>}
            </td>
            <td>{person(s.person) ?? "Nobody"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );

  // On a phone a building shown as a plate is not listed again.
  const list = () => (
    <ul className="list">
      {sites.filter((s) => !plated.includes(s)).map((s) => (
        <li key={s.id} id={`row-${s.id}`}>
          <Num n={number.get(s.id)!} level={situation(s).level} />
          <div>
            {name(s)}
            <span className="soft">{situation(s).status}. {situation(s).nearest}</span>
            {noteFor(s) && <span className="news">{noteFor(s)}</span>}
          </div>
          <span className="soft who">{person(s.person)}</span>
        </li>
      ))}
    </ul>
  );

  const tasks = (
    <section key="tasks" className="tasks">
      <header>
        <h2>To do</h2>
        {edit && <button type="button" className="quiet" onClick={() => setOpen({ kind: "task" })}>Add a task</button>}
      </header>
      {!view.board.tasks.length && <p className="soft">No tasks on this board.</p>}
      <ul className="checks">
        {view.board.tasks.map((t) => {
          const done = ticked[t.id] ?? !!t.done_at;
          const by = person(t.done_by) ?? person(t.person);
          const who = [by, t.done_at && done ? shortTime(t.done_at) : ""].filter(Boolean).join(", ");
          const words = <span>{t.text}<span className="soft">{view.board.sites.find((s) => s.id === t.site)?.name}</span></span>;
          return (
            <li key={t.id}>
              {edit
                ? <label><input type="checkbox" checked={done} onChange={(e) => tick(t, e.target.checked)} />{words}</label>
                : <div className="read"><span className={`mark-box ${done ? "done" : ""}`} role="img" aria-label={done ? "Done" : "To do"} />{words}</div>}
              {edit
                ? <button type="button" className="person" aria-label={`Change task: ${t.text}`} onClick={() => setOpen({ kind: "task", id: t.id })}>{who || "Nobody"}</button>
                : <span className="soft">{who}</span>}
            </li>
          );
        })}
      </ul>
    </section>
  );

  const people = (view.board.people.length > 0 || edit) && (
    <section key="contacts" className="people">
      <header>
        <h2>People</h2>
        {edit && <button type="button" className="quiet" onClick={() => setOpen({ kind: "person" })}>Add a person</button>}
      </header>
      {!view.board.people.length && <p className="soft">Nobody is on this board.</p>}
      <ul>
        {view.board.people.map((p) => (
          <li key={p.id}>
            <div>
              {edit ? <button type="button" className="name" onClick={() => setOpen({ kind: "person", id: p.id })}>{p.name}</button> : <b>{p.name}</b>}
              {p.role && <span className="soft">{p.role}</span>}
            </div>
            {edit && p.phone && <a href={`tel:${p.phone.replace(/[^\d+]/g, "")}`}>{p.phone}</a>}
          </li>
        ))}
      </ul>
    </section>
  );

  const block = (b: BoardView["board"]["blocks"][number]): ReactNode => {
    switch (b.type) {
      case "summary": return plates;
      case "sites": return (
        <section key={b.id}>
          {!sites.length && <p className="soft">There are no buildings on this board.</p>}
          {sites.length > 0 && (narrow ? list() : table())}
          {edit && !sites.length && <button type="button" onClick={() => setOpen({ kind: "add-site" })}>Add a building</button>}
        </section>
      );
      // The phone design leaves the map out when it could not draw a single order or alert.
      case "map": return narrow && !evacDown && <div key={b.id} className="map-strip">{pane}</div>;
      case "tasks": return tasks;
      case "contacts": return people;
      case "message": return <section key={b.id}><h2>Message tenants</h2><Message view={view} sites={sites} /></section>;
      case "checklist": return <Checklist key={b.id} view={view} sites={sites} />;
      case "note": return <p key={b.id} className="pre">{b.text}</p>;
    }
  };
  // The phone design has the map above the list, though a board lists its sites first.
  const blocks = [...view.board.blocks];
  const at = blocks.findIndex((b) => b.type === "map");
  if (narrow && at > 0 && blocks[at - 1]!.type === "sites") blocks.splice(at - 1, 0, ...blocks.splice(at, 1));

  const actions = (
    <>
      <button type="button" onClick={() => { hideKey(); window.print(); }}>Print</button>
      {edit && !narrow && <button type="button" onClick={() => setOpen({ kind: "share" })}>Share</button>}
      <button type="button" className="primary" onClick={() => setOpen({ kind: "message" })}>Message tenants</button>
    </>
  );
  const addSite = (className?: string) =>
    <button type="button" className={className} onClick={() => setOpen({ kind: "add-site" })}>Add a building</button>;

  return (
    <div className="board-page">
      <Drill source={view.source} />
      {!narrow && <Top on="boards" />}
      <header className="board-head">
        <div>
          <h1>{edit ? <button type="button" className="title" onClick={() => setOpen({ kind: "title" })}>{view.board.title}</button> : view.board.title}</h1>
          <p className="soft">
            {evacDown ? "Evacuation records failed at " : "Records from "}{narrow ? shortTime(view.as_of) : view.as_of_text}
          </p>
        </div>
        <div className="row">
          {!edit && <p className="view-only">View only</p>}
          {!narrow && actions}
          {narrow && edit && <button type="button" onClick={() => setOpen({ kind: "share" })}>Share</button>}
        </div>
      </header>

      <Printed view={view} sites={sites} records={records} />

      <div className="split">
        <main className="column">
          <div className="scroll">
            {fresh && <JustSaved url={`${location.origin}/b/${id}#${token}`} onClose={() => { onFreshSeen(); goHome(); }} />}
            {down && (
              <div className="stale" role="alert">
                <p>{down}</p>
                <p>Showing records from {view.as_of_text}, loaded at {shortTime(loaded)}.</p>
                <button type="button" onClick={load}>Try again</button>
              </div>
            )}
            {evacDown && <Unavailable />}
            {records.filter((r) => !evacDown || !evacuationsDown([r])).map((r) => <p key={r} className="soft" role="status">{r}</p>)}
            {blocks.map(block)}
            <p className="soft">A board shows official records. It does not say any building is safe.</p>
            {narrow && <>
              <div className="row">{actions}</div>
              <p className="soft emergency">In danger? Call <a href="tel:911">911</a>. Orders and alerts: <a href={EMERGENCY_INFO} target="_blank" rel="noreferrer">EmergencyInfoBC</a></p>
              <nav className="row" aria-label="Pages"><a href="/">Map</a><a href="/boards">Boards</a></nav>
            </>}
          </div>
          {edit && (
            <div className="bar change-bar" ref={bar}>
              {notice && (
                <p role="status">{notice.text} {notice.undo && <button type="button" className="quiet" onClick={undo}>Undo</button>}</p>
              )}
              {!change.shown && change.busy && <Steps steps={change.steps} />}
              {!change.shown && change.error && <p className="error" role="alert">{change.error} {addSite("quiet")}</p>}
              {health?.ai === false
                ? <div className="row"><p>The assistant is off.</p>{addSite()}</div>
                : <Prompt label="Change this board" go="Update" max={4000} busy={change.busy} onStop={change.stop}
                    placeholder={narrow ? "Change this board" : "Add our office in Penticton, Sam looks after it"}
                    value={words} onChange={setWords} onSubmit={propose} />}
            </div>
          )}
        </main>
        {!narrow && pane}
      </div>

      {change.shown && <ChangeSheet build={change} asked={asked} onApply={apply} onCancel={cancel} />}
      {open?.kind === "share" && (
        <ShareSheet view={view} token={token} viewToken={viewToken} onClose={close}
          onDeleted={() => { forgetBoard(id); onDeleted(view.board.title); }} />
      )}
      {open?.kind === "message" && <Sheet title="Message tenants" onClose={close}><Drill source={view.source} /><Message view={view} sites={sites} /></Sheet>}
      {open?.kind === "site" && (
        <SiteSheet view={view} id={open.id} n={number.get(open.id) ?? 0} change={save} onClose={close} onRemoved={removed}
          note={view.sites[open.id] ? news(since[open.id], view.sites[open.id]!.situation) : ""} />
      )}
      {open?.kind === "add-site" && <AddSiteSheet view={view} change={save} onClose={close} />}
      {open?.kind === "task" && <TaskSheet view={view} id={open.id} change={save} onClose={close} onRemoved={removed} />}
      {open?.kind === "person" && <PersonSheet view={view} id={open.id} change={save} onClose={close} onRemoved={removed} />}
      {open?.kind === "title" && <TitleSheet view={view} change={save} onClose={close} />}
    </div>
  );
}

function Checklist({ view, sites }: { view: BoardView; sites: Site[] }) {
  // Buildings with the same steps share one list.
  const groups = new Map<string, Site[]>();
  for (const s of sites) {
    const key = view.sites[s.id]!.steps.map((step) => step.id).join();
    groups.set(key, [...(groups.get(key) ?? []), s]);
  }
  return (
    <section>
      <h2>What to do</h2>
      {[...groups].map(([key, group]) => (
        <div key={key}>
          <h3>{group.map((s) => s.name).join(", ")}</h3>
          <StepList steps={view.sites[group[0]!.id]!.steps} />
        </div>
      ))}
    </section>
  );
}

/** What is printed instead of the page: the buildings, somewhere to write the time each was checked, and the tasks. */
function Printed({ view, sites, records }: { view: BoardView; sites: Site[]; records: string[] }) {
  const person = (ref: string | null) => view.board.people.find((p) => p.id === ref)?.name;
  const open = view.board.tasks.filter((t) => !t.done_at);
  return (
    <div className="printed" hidden>
      <h1>{view.board.title}</h1>
      <p>Official records from {view.as_of_text}. This page is out of date as soon as they change.</p>
      {records.map((r) => <p key={r}><b>{r}</b></p>)}
      <table>
        <thead><tr><th>Building</th><th>Official status</th><th>Looked after by</th><th>Checked at</th></tr></thead>
        <tbody>
          {sites.map((s, i) => {
            const situation = view.sites[s.id]!.situation;
            return (
              <tr key={s.id}>
                <th scope="row"><b>{i + 1}. {s.name}</b><br />{[s.spot.label, s.detail].filter(Boolean).join(", ")}</th>
                <td><Tag of={situation} /><br />{situation.nearest}</td>
                <td>{person(s.person)}</td>
                <td><span className="write" /></td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {open.length > 0 && <>
        <h2>To do</h2>
        <ul className="checks">
          {open.map((t) => (
            <li key={t.id}>
              <div className="read">
                <span className="mark-box" />
                <span>{t.text}<span className="soft">{view.board.sites.find((s) => s.id === t.site)?.name}</span></span>
              </div>
              <span className="soft">{person(t.person)}</span>
            </li>
          ))}
        </ul>
      </>}
      <p>In danger, call <b>911</b>. Orders and alerts: <b>emergencyinfobc.gov.bc.ca</b>. This page does not say any building is safe.</p>
    </div>
  );
}

/** Saved moments ago: said once. */
function JustSaved({ url, onClose }: { url: string; onClose: () => void }) {
  const { said, copy } = useCopy();
  return (
    <div className="just-saved" role="status">
      <p><b>Saved.</b> Keep your edit link: without an account it is the only way back in.</p>
      <div className="row">
        <button type="button" onClick={() => copy(url, "Edit link copied.")}>Copy edit link</button>
        <button type="button" className="quiet" onClick={onClose}>Close this note</button>
        <span>{said}</span>
      </div>
      {said.startsWith("Could not") && <LinkText url={url} />}
    </div>
  );
}

function Waiting({ down, retry }: { down: string; retry: () => void }) {
  return (
    <>
      <Top on="boards" />
      <main className="plain">
        {!down ? <p role="status">Loading your board</p> : <>
          <h1>This board could not be loaded</h1>
          <p role="alert">{down}</p>
          <div className="row"><button type="button" className="primary" onClick={retry}>Try again</button></div>
          <p>Orders and alerts: <a href={EMERGENCY_INFO} target="_blank" rel="noreferrer">EmergencyInfoBC</a></p>
        </>}
      </main>
    </>
  );
}

function Missing({ id }: { id: string }) {
  const [kept, setKept] = useState(() => myBoards().some((b) => b.id === id));
  return (
    <>
      <Top on="boards" />
      <main className="plain">
        <h1>There is no board at this link</h1>
        <p>It may have been deleted, its view link may have been turned off, or part of the link may be missing. Ask whoever sent it for a new one.</p>
        <p><a href="/boards">Your boards</a></p>
        {kept && <div className="row"><button type="button" onClick={() => { forgetBoard(id); setKept(false); }}>Remove it from this browser</button></div>}
      </main>
    </>
  );
}
