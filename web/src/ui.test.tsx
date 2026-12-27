import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { flushSync } from "react-dom";
import { afterEach, expect, test, vi } from "vitest";
import { ApiError, approveBuild, build, changeBoard, deleteBoard, type BuildEvent } from "./api";
import { Drill, Prompt, Sheet } from "./ui";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const answering = (response: () => Response) => {
  const fetch = vi.fn(async (_: string, __?: RequestInit) => response());
  vi.stubGlobal("fetch", fetch);
  return fetch;
};
const events = (...list: object[]) => () => new Response(list.map((e) => `data: ${JSON.stringify(e)}\n\n`).join(""));

test("a board's token is in the header and never in the address", async () => {
  const fetch = answering(() => Response.json({}));
  await changeBoard("abc", "sekret", 3, [{ op: "update_task", task: "t_1", done: true }]);
  await approveBuild({ draft: "d1", draft_token: "sekret", preview: "p1" });
  answering(() => new Response(null, { status: 204 }));
  await deleteBoard("abc", "sekret");
  for (const [url, init] of fetch.mock.calls) {
    expect(url).not.toContain("sekret");
    expect((init?.headers as Record<string, string>).Authorization).toBe("Bearer sekret");
  }
  expect(JSON.parse(String(fetch.mock.calls[0]![1]?.body))).toEqual({ version: 3, ops: [{ op: "update_task", task: "t_1", done: true }] });
});

test("a refusal keeps its words, status and candidates", async () => {
  const candidates = [{ label: "210 Mill St, Nelson", lat: 49.5, lon: -117.3, exact: true }];
  answering(() => Response.json({ detail: { message: "No single match.", candidates } }, { status: 422 }));
  const refused = await changeBoard("abc", "t", 1, []).catch((e: ApiError) => e) as ApiError;
  expect([refused.message, refused.status, refused.candidates]).toEqual(["No single match.", 422, candidates]);
});

test("a build ends with a preview, a question or a failure, or it was cut off", async () => {
  const seen: BuildEvent[] = [];
  const run = () => build({ text: "Six buildings" }, undefined, (e) => seen.push(e), new AbortController().signal);
  answering(events({ type: "step", step: "planning" }, { type: "failed", message: "No." }));
  await run();
  expect(seen.map((e) => e.type)).toEqual(["step", "failed"]);
  answering(events({ type: "step", step: "planning" }));
  await expect(run()).rejects.toThrow("nothing was saved");
});

test("a drill is labelled and live records are not", () => {
  const { rerender, container } = render(<Drill source="drill" />);
  expect(screen.getByText(/these fires are invented/)).toBeTruthy();
  rerender(<Drill source="live" />);
  expect(container.innerHTML).toBe("");
});

test("the prompt sends trimmed words once, and offers Stop while busy", () => {
  const onSubmit = vi.fn(), onStop = vi.fn();
  const props = { label: "Ask", placeholder: "", go: "Ask", onChange: () => {}, onSubmit, onStop };
  const { rerender } = render(<Prompt {...props} value="  " busy={false} />);
  const send = screen.getByRole("button", { name: "Ask" });
  expect(send.getAttribute("aria-disabled")).toBe("true");
  fireEvent.click(send);
  rerender(<Prompt {...props} value=" Kelowna " busy={false} />);
  fireEvent.click(screen.getByRole("button", { name: "Ask" }));
  rerender(<Prompt {...props} value="Kelowna" busy />);
  fireEvent.submit(screen.getByRole("textbox").closest("form")!);
  fireEvent.click(screen.getByRole("button", { name: "Stop" }));
  expect(onSubmit.mock.calls).toEqual([["Kelowna"]]);
  expect(onStop).toHaveBeenCalledOnce();
});

test("Stop only stops: words typed while the answer ran are not sent", () => {
  const onSubmit = vi.fn();
  function Running() {
    const [busy, setBusy] = useState(true);
    return <Prompt label="Ask" placeholder="" go="Ask" value="and my cat" onChange={() => {}} onSubmit={onSubmit} onStop={() => flushSync(() => setBusy(false))} busy={busy} />; // as a browser does: redrawn before the click is done
  }
  render(<Running />);
  fireEvent.click(screen.getByRole("button", { name: "Stop" }));
  expect(screen.getByRole("button", { name: "Ask" })).toBeTruthy();
  expect(onSubmit).not.toHaveBeenCalled();
});

test("Enter sends, and Shift with Enter only starts a new line", () => {
  const onSubmit = vi.fn();
  render(<Prompt label="Ask" placeholder="" go="Ask" value="two dogs" onChange={() => {}} onSubmit={onSubmit} busy={false} />);
  const box = screen.getByRole("textbox", { name: "Ask" });
  expect(box.tagName).toBe("TEXTAREA");
  expect(fireEvent.keyDown(box, { key: "Enter", shiftKey: true })).toBe(true); // left to the text area
  expect(onSubmit).not.toHaveBeenCalled();
  expect(fireEvent.keyDown(box, { key: "Enter" })).toBe(false);
  expect(onSubmit).toHaveBeenCalledWith("two dogs");
});

test("a sheet opens as a dialog and closes from its button and Escape", () => {
  const onClose = vi.fn();
  render(<Sheet title="Share this board" onClose={onClose}>words</Sheet>);
  const dialog = screen.getByRole("dialog", { name: "Share this board" }) as HTMLDialogElement;
  expect(dialog.open).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  fireEvent(dialog, new Event("cancel", { cancelable: true }));
  expect(onClose).toHaveBeenCalledTimes(2);
});
