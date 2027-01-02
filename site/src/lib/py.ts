// The page's handle on the Python worker. Nothing loads until something asks for it.
import { useSyncExternalStore } from "react";
import { asset } from "./util";

let worker: Worker | null = null;
let loading: Promise<void> | null = null;
let seq = 0;
const pending = new Map<number, { res: (v: any) => void; rej: (e: Error) => void }>();
let status = "idle";
const subs = new Set<() => void>();

function setStatus(s: string) {
  status = s;
  subs.forEach((f) => f());
}

function failWorker(w: Worker | null, error: Error) {
  if (worker !== w) return;
  worker = null;
  w?.terminate();
  setStatus("error: " + error.message);
  pending.forEach(({ rej }) => rej(error));
  pending.clear();
}

function start(): Worker {
  if (worker) return worker;
  const w = new Worker(new URL("../worker/py.worker.ts", import.meta.url), { type: "module" });
  worker = w;
  w.onmessage = (e) => {
    if (worker !== w) return;
    const m = e.data;
    if (m.status) setStatus(m.status);
    if (m.id == null) return;
    const p = pending.get(m.id);
    if (!p) return;
    pending.delete(m.id);
    if (m.ok) p.res(m.value);
    else p.rej(new Error(m.error));
  };
  w.onerror = (e) => failWorker(w, new Error(e.message || "the worker failed"));
  w.onmessageerror = () => failWorker(w, new Error("the worker response could not be read"));
  return w;
}

function call<T = string>(fn: string, ...args: unknown[]): Promise<T> {
  return new Promise<T>((res, rej) => {
    const w = start();
    const id = ++seq;
    pending.set(id, { res, rej });
    try {
      w.postMessage({ id, fn, args, base: new URL(asset(""), location.href).href });
    } catch (error) {
      pending.delete(id);
      rej(error);
    }
  });
}

/** End whatever Python is doing. The next call starts it anew. */
export function stopPython(why: string) {
  if (!worker) return;
  failWorker(worker, new Error(why));
  setStatus("idle");
}

export function loadPython(): Promise<void> {
  if (status === "ready") return Promise.resolve();
  if (loading) return loading;
  setStatus("Loading Python…");
  const init = call<void>("init");
  const startingWorker = worker;
  loading = init.catch((e) => {
    failWorker(startingWorker, e);
    throw e;
  }).finally(() => {
    loading = null;
  });
  return loading;
}

export const py = {
  run: (source: string, scenario: string, params: Record<string, string>) =>
    call<string>("run", source, scenario, JSON.stringify(params)).then((s) => JSON.parse(s)),
  regsAt: (i: number) => call<string>("regs_at", i).then((s) => JSON.parse(s)),
  encode: (line: string) => call<string>("encode", line).then((s) => JSON.parse(s)),
  learn: (source: string, pin: number, send: string, data = "") =>
    call<string>("learnplay.learn", source, pin, send, data).then((s) => JSON.parse(s)),
  stopReady: (source: string, scenario: string, params: Record<string, string>) =>
    call<string>("stopat.prepare", source, scenario, JSON.stringify(params)).then((s) => JSON.parse(s)),
  stopAt: (source: string, scenario: string, params: Record<string, string>, at: number) =>
    call<string>("stopat.stop", source, scenario, JSON.stringify(params), at).then((s) => JSON.parse(s)),
  /** "Try a peripheral" (site/py/tryplay.py): a project's files, whole, to the package sw/escapement. */
  tryRun: (files: Record<string, string>) => call<string>("tryplay.run", JSON.stringify(files)).then((s) => JSON.parse(s)),
  tryPack: (files: Record<string, string>) => call<string>("tryplay.pack", JSON.stringify(files)).then((s) => JSON.parse(s)),
  tryOpen: (data: string) => call<string>("tryplay.open_", data).then((s) => JSON.parse(s)),
  late: (source: string) => call<string>("lateplay.attempt", source).then((s) => JSON.parse(s)),
};

export function usePyStatus(): string {
  return useSyncExternalStore(
    (f) => {
      subs.add(f);
      return () => subs.delete(f);
    },
    () => status,
  );
}
