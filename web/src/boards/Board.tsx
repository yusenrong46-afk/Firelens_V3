/** A saved board, at /b/<id>#<token>. */

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import {
  answerBuild, approveBuild, build as askBuild, changeBoard, getBoard, getHealth, getMap, undoBoard,
  type ApiError, type BoardView, type Health, type MapData, type Op, type Preview, type Site, type Task,
} from "../api";
import { Checklist } from "../cards";
import { Icon } from "../icons";
import { Drill, Num, Prompt, Sheet, SIGN, useCopy } from "../ui";
import { Change } from "./change";
import { Unavailable } from "./draft";
import {
  evacuationsDown, forgetBoard, hideKey, keepBoard, lastSeen, marks, myBoards, news, problems, ranked, see, shortTime, urgent, urgentRefs, where, type Seen,
} from "./lib";
import { Row, Steps, useBuild, useNarrow } from "./pieces";
import { Foot, Shell } from "./shell";
import { AddSiteSheet, LinkText, Message, PersonSheet, ShareSheet, SiteSheet, TaskSheet, TitleSheet } from "./sheets";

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
  const phone = useNarrow();
  const { view, data, gone, setGone, down, loaded, load, write, latest, since } = useBoard(id, token);
  const [health, setHealth] = useState<Health | null>(null);
  const [open, setOpen] = useState<Open | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [ticked, setTicked] = useState<Record<string, boolean | undefined>>({});
  const [all, setAll] = useState(false);
  const [words, setWords] = useState("");
  const [asked, setAsked] = useState("");
  const [more, setMore] = useState(""); // a correction to the change on screen
  const [applying, setApplying] = useState(false);
  const change = useBuild();
  const viewToken = useRef("");
  const bar = useRef<HTMLDivElement>(null);
  // Bumped when what had the focus is gone or disabled: it goes to the change box, or the first button beside it.
  const [home, setHome] = useState(0);
  useEffect(() => { if (home) (bar.current?.querySelector("textarea") ?? bar.current?.querySelector("button"))?.focus(); }, [home]);
  const edit = view?.role === "edit";
  useEffect(() => { getHealth().then(setHealth, () => {}); }, []);
  useEffect(() => { setMore(""); }, [change.shown]);
  useEffect(() => { // printing from the browser's own menu
    window.addEventListener("beforeprint", hideKey);
    return () => window.removeEventListener("beforeprint", hideKey);
  }, []);

  // One shell for loading, missing and loaded: the map stays where it is between them.
  if (gone || !view) return (
    <Shell name="board" data={data} source={view?.source}>
      {gone ? <Missing id={id} /> : <Waiting down={down} retry={load} />}
    </Shell>
  );

  const sites = ranked(view.board.sites, view.sites);
  type Building = (typeof sites)[number];
  const number = new Map(sites.map((s, i) => [s.id, i + 1]));
  const person = (ref: string | null) => view.board.people.find((p) => p.id === ref)?.name;
  const noteFor = (s: Building) => news(since[s.id], s.situation);
  const records = problems(view.sites);
  const evacDown = evacuationsDown(records);
  const inside = sites.filter((s) => urgent(s.situation.level));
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
    setApplying(true);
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
    } finally { setApplying(false); }
    cancel(); setWords("");
    await load();
    setNotice({ text: "Changed.", undo: true });
  };

  const showSite = (site: string) => {
    const row = document.getElementById(`row-${site}`);
    row?.scrollIntoView?.({ block: "center", behavior: "smooth" });
    row?.querySelector("button")?.focus({ preventScroll: true });
  };
  const openSite = (site: string) => setOpen({ kind: "site", id: site });
  const share = () => setOpen({ kind: "share" });
  const message = () => setOpen({ kind: "message" });
  const print = () => { hideKey(); window.print(); };
  const addSite = () => setOpen({ kind: "add-site" });

  const cards = plated.length > 0 && (
    <div key="summary" className="urgent">
      <ul aria-label="Buildings under an order or alert">
        {plated.map((s, i) => (
          <li key={s.id} id={`row-${s.id}`} className={s.situation.level}>
            <p className="word"><Icon name={SIGN[s.situation.level]} size={18} weight={2} />{s.situation.status}</p>
            <Num n={number.get(s.id)!} />
            <h2><button type="button" className="bare stretch" autoFocus={all && i === 4} onClick={() => openSite(s.id)}>{s.name}</button></h2>
            <p>{[s.situation.act, noteFor(s)].filter(Boolean).join(" ")}</p>
            <p>{[where(s.spot), s.detail].filter(Boolean).join(", ")}. {person(s.person) ?? "Nobody assigned"}</p>
          </li>
        ))}
      </ul>
      {inside.length > plated.length && <button type="button" onClick={() => setAll(true)}>Show all {inside.length}</button>}
    </div>
  );

  // A building shown as a card is not listed again.
  const others = sites.filter((s) => !plated.includes(s));
  const rows = (
    <ul className="card rows sites" aria-label={plated.length ? "Other buildings" : "Buildings"}>
      {others.map((s) => (
        <Row key={s.id} id={`row-${s.id}`} n={number.get(s.id)!} of={s.situation}>
          <button type="button" className="bare stretch" onClick={() => openSite(s.id)}>{s.name}</button>
          <span className="soft">{where(s.spot)}, {person(s.person) ?? "nobody assigned"}</span>
          {noteFor(s) && <span className="news">{noteFor(s)}</span>}
        </Row>
      ))}
    </ul>
  );

  const tasks = (view.board.tasks.length > 0 || edit) && (
    <section key="tasks">
      <h2 className="label">To do</h2>
      {!view.board.tasks.length && <p className="fine">No tasks on this board.</p>}
      <ul className="card rows todo">
        {view.board.tasks.map((t) => {
          const done = ticked[t.id] ?? !!t.done_at;
          const site = view.board.sites.find((s) => s.id === t.site)?.name;
          const by = person(t.done_by) ?? person(t.person) ?? (site ? "nobody assigned" : "Nobody assigned");
          const who = [site, by, t.done_at && done ? shortTime(t.done_at) : ""];
          const words = <span>{t.text}<span className="soft">{who.filter(Boolean).join(", ")}</span></span>;
          return (
            <li key={t.id}>
              {edit
                ? <label><input type="checkbox" checked={done} onChange={(e) => tick(t, e.target.checked)} />{words}</label>
                : <div><span className={`tick ${done ? "done" : ""}`} role="img" aria-label={done ? "Done" : "To do"} />{words}</div>}
              {edit && (
                <button type="button" className="round" aria-label={`Change task: ${t.text}`} onClick={() => setOpen({ kind: "task", id: t.id })}>
                  <Icon name="pen" size={19} />
                </button>
              )}
            </li>
          );
        })}
        {edit && <li><button type="button" className="add" onClick={() => setOpen({ kind: "task" })}><Icon name="plus" size={18} weight={2} />Add a task</button></li>}
      </ul>
    </section>
  );

  const people = (view.board.people.length > 0 || edit) && (
    <section key="contacts">
      <h2 className="label">People</h2>
      {!view.board.people.length && <p className="fine">Nobody is on this board.</p>}
      <ul className="card rows people">
        {view.board.people.map((p) => (
          <li key={p.id}>
            <div>
              {edit ? <button type="button" className="bare stretch" onClick={() => setOpen({ kind: "person", id: p.id })}>{p.name}</button> : <span>{p.name}</span>}
              {p.role && <span className="soft">{p.role}</span>}
            </div>
            {edit && p.phone && <a href={`tel:${p.phone.replace(/[^\d+]/g, "")}`}>{p.phone}</a>}
          </li>
        ))}
        {edit && <li><button type="button" className="add" onClick={() => setOpen({ kind: "person" })}><Icon name="plus" size={18} weight={2} />Add a person</button></li>}
      </ul>
    </section>
  );

  const block = (b: BoardView["board"]["blocks"][number]): ReactNode => {
    switch (b.type) {
      case "summary": return cards;
      case "sites": return (
        <section key={b.id}>
          {others.length > 0 && rows}
          {!sites.length && <p className="soft">There are no buildings on this board.</p>}
          {edit && !sites.length && <button type="button" onClick={addSite}>Add a building</button>}
        </section>
      );
      case "map": return null; // the map is behind every page; this block says that it is printed too
      case "tasks": return tasks;
      case "contacts": return people;
      case "message": return <section key={b.id}><h2 className="label">Message tenants</h2><div className="box"><Message view={view} sites={sites} /></div></section>;
      case "checklist": return <Steplists key={b.id} view={view} sites={sites} />;
      case "note": return <p key={b.id} className="box pre">{b.text}</p>;
    }
  };

  const preview = change.shown?.type === "preview" ? change.shown : null;
  // What a change would add or move is shown on the map while it is checked.
  const moved = preview?.board.sites.filter((s) => {
    const was = view.board.sites.find((x) => x.id === s.id);
    return !was || was.spot.lat !== s.spot.lat || was.spot.lon !== s.spot.lon;
  }).map((s): [number, number] => [s.spot.lon, s.spot.lat]) ?? [];
  const chart = {
    view: moved.length ? preview!.preview : "board",
    sites: marks(preview ? ranked(preview.board.sites, preview.sites) : sites),
    near: urgentRefs(sites),
    also: moved,
    onSite: showSite,
  };

  return (
    <Shell name={view.board.blocks.some((b) => b.type === "map") ? "board" : "board nomap"} data={data} source={view.source} chart={chart}
      paper={<Printed view={view} sites={sites} records={records} />}>
      {change.shown ? (
        <Change build={change} asked={asked} title={view.board.title} before={view.board} busy={change.busy || applying}
          onApply={apply} onCancel={cancel} />
      ) : <>
        <header className="title">
          <div>
            <h1>{edit ? <button type="button" className="bare" onClick={() => setOpen({ kind: "title" })}>{view.board.title}</button> : view.board.title}</h1>
            <p className="time">{evacDown ? "Evacuation records failed at " : "Records from "}{view.as_of_text}</p>
            {!edit && <p className="view-only">View only</p>}
          </div>
          {phone && <button type="button" className="round" aria-label="Message tenants" onClick={message}><Icon name="message" /></button>}
          {phone && edit && <button type="button" className="round" aria-label="Share" onClick={share}><Icon name="share" /></button>}
        </header>
        {!phone && (
          <div className="row toolbar">
            <button type="button" className="primary" onClick={message}><Icon name="message" size={19} />Message tenants</button>
            {edit && <button type="button" onClick={share}><Icon name="share" size={19} />Share</button>}
            <button type="button" onClick={print}><Icon name="print" size={19} />Print</button>
          </div>
        )}
        {fresh && <JustSaved url={`${location.origin}/b/${id}#${token}`} onClose={() => { onFreshSeen(); goHome(); }} />}
        {down && (
          <div className="box" role="alert">
            <p>{down}</p>
            <p>Showing records from {view.as_of_text}, loaded at {shortTime(loaded)}.</p>
            <button type="button" onClick={load}>Try again</button>
          </div>
        )}
        {evacDown && <Unavailable />}
        {records.filter((r) => !evacDown || !evacuationsDown([r])).map((r) => <p key={r} className="gap" role="status">{r}</p>)}
        {view.board.blocks.map(block)}
        <p className="fine">A board shows official records. It does not say any building is safe.</p>
        {phone && (
          <div className="row">
            <button type="button" onClick={print}><Icon name="print" size={19} />Print</button>
            <a className="button" href="/boards">Your boards</a>
          </div>
        )}
      </>}

      {edit && (
        <Foot>
          <div className="compose" ref={bar}>
            {change.shown ? (
              <Prompt key="more" label="Say what else to change" placeholder="Say what else to change" go="Update" max={4000}
                busy={change.busy || applying} onStop={change.stop} value={more} onChange={setMore}
                onSubmit={(text) => void change.run((on, signal) => answerBuild(change.shown!, { text }, on, signal))} />
            ) : <>
              {notice && (
                <p className="gap" role="status">{notice.text} {notice.undo && <button type="button" className="quiet" onClick={undo}>Undo</button>}</p>
              )}
              {change.busy && <Steps steps={change.steps} />}
              {change.error && <p className="error" role="alert">{change.error} <button type="button" className="quiet" onClick={addSite}>Add a building</button></p>}
              {health?.ai === false
                ? <div className="row off"><p className="soft">The assistant is off.</p><button type="button" onClick={addSite}>Add a building</button></div>
                : <Prompt key="ask" label="Change this board" go="Update" max={4000} busy={change.busy} onStop={change.stop}
                    placeholder={phone ? "Change this board" : "Add our office in Penticton, Sam looks after it"}
                    value={words} onChange={setWords} onSubmit={(text) => void propose(text)}
                    tool={phone && <button type="button" aria-label="Add a building" onClick={addSite}><Icon name="pen" />Add a building</button>} />}
            </>}
          </div>
        </Foot>
      )}

      {open?.kind === "share" && (
        <ShareSheet view={view} token={token} viewToken={viewToken} onClose={close}
          onDeleted={() => { forgetBoard(id); onDeleted(view.board.title); }} />
      )}
      {open?.kind === "message" && <Sheet title="Message tenants" onClose={close}><Drill source={view.source} /><Message view={view} sites={sites} /></Sheet>}
      {open?.kind === "site" && (
        <SiteSheet view={view} data={data} id={open.id} n={number.get(open.id) ?? 0} change={save} onClose={close} onRemoved={removed}
          note={view.sites[open.id] ? news(since[open.id], view.sites[open.id]!.situation) : ""} />
      )}
      {open?.kind === "add-site" && <AddSiteSheet view={view} change={save} onClose={close} />}
      {open?.kind === "task" && <TaskSheet view={view} id={open.id} change={save} onClose={close} onRemoved={removed} />}
      {open?.kind === "person" && <PersonSheet view={view} id={open.id} change={save} onClose={close} onRemoved={removed} />}
      {open?.kind === "title" && <TitleSheet view={view} change={save} onClose={close} />}
    </Shell>
  );
}

/** What to do, once for each set of buildings that have the same steps. */
function Steplists({ view, sites }: { view: BoardView; sites: Site[] }) {
  const groups = new Map<string, Site[]>();
  for (const s of sites) {
    const key = view.sites[s.id]!.steps.map((step) => step.id).join();
    groups.set(key, [...(groups.get(key) ?? []), s]);
  }
  return (
    <section>
      <h2 className="label">What to do</h2>
      <div className="steplists">
        {[...groups].map(([key, group]) => (
          <div key={key} className="plan">
            <p>{group.map((s) => s.name).join(", ")}</p>
            <Checklist steps={view.sites[group[0]!.id]!.steps} ticks={false} />
          </div>
        ))}
      </div>
    </section>
  );
}

/** What is printed instead of the page: the buildings, somewhere to write the time each was checked, and the tasks. */
function Printed({ view, sites, records }: { view: BoardView; sites: Site[]; records: string[] }) {
  const person = (ref: string | null) => view.board.people.find((p) => p.id === ref)?.name;
  const open = view.board.tasks.filter((t) => !t.done_at);
  return (
    <div className="paper" hidden>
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
                <td><b>{situation.status}</b><br />{situation.nearest}</td>
                <td>{person(s.person)}</td>
                <td><span className="write" /></td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {open.length > 0 && <>
        <h2>To do</h2>
        <ul>
          {open.map((t) => (
            <li key={t.id}>
              <span className="box-mark" />
              <span>{t.text}<br />{view.board.sites.find((s) => s.id === t.site)?.name}</span>
              <span>{person(t.person)}</span>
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
    <div className="box" role="status">
      <p><b>Saved.</b> Keep your edit link: without an account it is the only way back in.</p>
      <div className="row">
        <button type="button" className="primary" onClick={() => copy(url, "Edit link copied.")}><Icon name="copy" size={18} />Copy edit link</button>
        <button type="button" onClick={onClose}>Close this note</button>
        <span>{said}</span>
      </div>
      {said.startsWith("Could not") && <LinkText url={url} />}
    </div>
  );
}

function Waiting({ down, retry }: { down: string; retry: () => void }) {
  return !down ? <p className="time" role="status">Loading your board</p> : <>
    <h1>This board could not be loaded</h1>
    <p role="alert">{down}</p>
    <div className="row"><button type="button" className="primary" onClick={retry}>Try again</button></div>
  </>;
}

function Missing({ id }: { id: string }) {
  const [kept, setKept] = useState(() => myBoards().some((b) => b.id === id));
  return <>
    <h1>There is no board at this link</h1>
    <p>It may have been deleted, its view link may have been turned off, or part of the link may be missing. Ask whoever sent it for a new one.</p>
    <div className="row">
      <a className="button primary" href="/boards">Your boards</a>
      {kept && <button type="button" onClick={() => { forgetBoard(id); setKept(false); }}>Remove it from this browser</button>}
    </div>
  </>;
}
