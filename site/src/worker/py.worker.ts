/// <reference lib="webworker" />
// Runs the real toolchain (sw/escasm, esciss, escert, eschost, escmodels, escgen, esccontract, esclearn, escproof, escapement)
// in Pyodide, off the main thread. The runtime and the bundle are served from the site itself.

type Req = { id: number; fn: string; args: unknown[] };

let py: any = null;
let booting: Promise<void> | null = null;

let root = "";

/** Pyodide waits for ever when one of its files does not arrive: report that instead. */
async function whole<T>(load: () => Promise<T>): Promise<T> {
  const real = self.fetch;
  let fail: (e: Error) => void;
  const broken = new Promise<never>((_, rej) => { fail = rej; });
  broken.catch(() => {});
  self.fetch = async (...args: Parameters<typeof fetch>) => {
    const name = String(args[0] instanceof Request ? args[0].url : args[0]).split("/").pop();
    try {
      const r = await real(...args);
      // a static host may answer a missing file with its front page
      if (!r.ok || r.headers.get("content-type")?.includes("text/html")) throw new Error(`HTTP ${r.status}`);
      return r;
    } catch (e) {
      const err = new Error(`${name} did not load (${(e as Error).message}). Reload the page to try again.`);
      fail(err);
      throw err;
    }
  };
  try {
    return await Promise.race([load(), broken]);
  } finally {
    self.fetch = real;
  }
}

async function boot(): Promise<void> {
  post({ status: "Loading Python…" });
  const mod = await import(/* @vite-ignore */ root + "pyodide/pyodide.mjs");
  py = await whole(() => mod.loadPyodide({ indexURL: root + "pyodide/", stdLibURL: root + "pyodide/python_stdlib.zip" }));
  post({ status: "Loading the toolchain…" });
  const bundle = await fetch(root + "py/bundle.json");
  if (!bundle.ok) throw new Error(`Toolchain bundle: HTTP ${bundle.status}`);
  const files: Record<string, string> = await bundle.json();
  for (const [path, text] of Object.entries(files)) {
    const full = "/esc/" + path;
    py.FS.mkdirTree(full.slice(0, full.lastIndexOf("/")));
    py.FS.writeFile(full, text);
  }
  py.runPython(`
import sys
sys.path[:0] = ["/esc/shim", "/esc/sw", "/esc/site/py"]
import escplay, learnplay, lateplay, stopat, tryplay
escplay.set_firmware_dir("/esc/firmware")
learnplay.set_data_dir("/esc/sw/tests/data/sigrok")
`);
  post({ status: "ready" });
}

function post(msg: object) {
  (self as unknown as Worker).postMessage(msg);
}

self.onmessage = async (e: MessageEvent) => {
  const msg = e.data as Req & { base?: string };
  if (msg.base) root = msg.base;
  try {
    await (booting ??= boot().catch((err) => {
      py = null;
      booting = null;
      throw err;
    }));
    if (msg.fn === "init") {
      post({ id: msg.id, ok: true });
      return;
    }
    const [mod, name] = msg.fn.includes(".") ? msg.fn.split(".") : ["escplay", msg.fn];
    const fn = py.pyimport(mod)[name];
    const t0 = performance.now();
    const out = fn(...msg.args);
    post({ id: msg.id, ok: true, value: out, ms: performance.now() - t0 });
  } catch (err) {
    post({ id: msg.id, ok: false, error: String(err) });
  }
};
