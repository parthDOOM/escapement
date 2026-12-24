import { useJson } from "../lib/util";

type Item = { name: string; status: string; secs?: number | null; text?: string };
type Check = { name: string; status: string; detail?: string; items?: Item[] };
type Wf = {
  workflow: string; what: string; running: boolean; unavailable?: boolean;
  conclusion?: string; sha?: string; date?: string; url?: string; checks?: Check[];
};
type Ci = { repo: string; generated: string; workflows: Wf[] };

const TITLE: Record<string, string> = {
  formal: "Formal proofs", equivalence: "Netlist equals RTL", mutation: "Planted faults",
  test: "Tests and co-simulation", gds: "Layout and sign-off",
  "fw-mutants": "Planted firmware bugs",
};

const when = (iso?: string) =>
  iso ? new Date(iso).toLocaleString(undefined, { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "";

const STATUS: Record<string, [string, "ok" | "wait" | "bad"]> = {
  pass: ["passed", "ok"], success: ["passed", "ok"], fail: ["failed", "bad"], failure: ["failed", "bad"],
  error: ["error", "bad"], startup_failure: ["startup failed", "bad"], timeout: ["timed out", "bad"], timed_out: ["timed out", "bad"],
  skip: ["skipped", "wait"], skipped: ["skipped", "wait"], cancelled: ["cancelled", "wait"],
  cached: ["cached pass", "wait"], unavailable: ["unavailable", "wait"], "not run": ["not run", "wait"],
  queued: ["queued", "wait"], in_progress: ["in progress", "wait"], unknown: ["unknown", "wait"],
};

const describe = (s: string) => STATUS[s.toLowerCase()] ?? [s.replace(/_/g, " ").toLowerCase(), "wait"];

function Status({ wf }: { wf: Wf }) {
  const [label, style] = wf.conclusion ? describe(wf.conclusion)
    : [wf.unavailable ? "unavailable" : wf.running ? "running" : "no run yet", "wait"];
  return <span className={"pill " + style}>{label}</span>;
}

function Mark({ s }: { s: string }) {
  const [label, style] = describe(s);
  return <span role="img" className={"mark " + style} aria-label={label} title={label}>{style === "ok" ? "✓" : style === "bad" ? "✗" : "–"}</span>;
}

/** CI splits a long job into parts. When every part is there, show the job once with its counts added up. */
function joined(checks: Check[]): Check[] {
  const PART = /^(.*) \(part \d+ of (\d+)\)$/, COUNT = /^(\d+) of (\d+) pass$/;
  const out: Check[] = [], done = new Set<string>();
  for (const c of checks) {
    const m = c.name.match(PART);
    if (!m) { out.push(c); continue; }
    if (done.has(m[1])) continue;
    const parts = checks.filter((x) => x.name.match(PART)?.[1] === m[1]);
    const counts = parts.map((x) => x.detail?.match(COUNT));
    const same = parts.every((x) => x.status === c.status && !x.items?.length);
    if (parts.length !== +m[2] || !same || counts.some((x) => !x)) { out.push(c); continue; }
    done.add(m[1]);
    const sum = (i: number) => counts.reduce((a, x) => a + +x![i], 0);
    out.push({ name: m[1], status: c.status, detail: `${sum(1)} of ${sum(2)} pass` });
  }
  return out;
}

/** The latest master run of each verification workflow, as the site's build found it. */
export default function CiResults() {
  const [ci, err, retry] = useJson<Ci>("data/ci.json");
  if (err) return (
    <p className="ci-note">CI results are unavailable. <button type="button" className="icon-btn" onClick={retry}>Retry</button>{" "}
      <a href="https://github.com/parthDOOM/escapement/actions">Run logs on GitHub Actions</a></p>
  );
  if (!ci) return null;
  const repo = "https://github.com/" + ci.repo;
  return (
    <div className="ci">
      <div className="ci-rows">
        {ci.workflows.map((wf) => (
          <div className="ci-wf" key={wf.workflow}>
            <div className="ci-about">
              <div className="ci-head">
                <h3>{TITLE[wf.workflow] ?? wf.workflow}</h3>
                <Status wf={wf} />
              </div>
              <p className="ci-what">{wf.what}</p>
              {wf.conclusion && (
                <p className="ci-meta">
                  <a href={`${repo}/commit/${wf.sha}`}>{wf.sha?.slice(0, 7)}</a>, {when(wf.date)}, <a href={wf.url}>run log</a>
                  {wf.running && <>. A newer run is in progress</>}
                </p>
              )}
            </div>
            {!!wf.checks?.length && (
              <ul className={"ci-checks" + (wf.checks.length > 1 ? " two" : "")}>
                {joined(wf.checks).map((c, i) => (
                  <li key={i}>
                    <Mark s={c.status} />
                    <div>
                      <b>{c.name}</b>{c.detail && <>{" "}<span>{c.detail}</span></>}
                      {!!c.items?.length && (
                        <details>
                          <summary>{c.items.length} tasks</summary>
                          <ul className="ci-items">
                            {c.items.map((it, j) => (
                              <li key={j} title={it.text}>
                                <Mark s={it.status} /> <span>{it.name}</span>
                                {it.secs != null && <span className="secs">{it.secs} s</span>}
                              </li>
                            ))}
                          </ul>
                        </details>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
      </div>
      <p className="ci-note">Latest completed master runs collected at {when(ci.generated)}.</p>
    </div>
  );
}
