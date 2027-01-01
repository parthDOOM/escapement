import { asset, useJson } from "../lib/util";

/** site/tools/revision.py: the sources a run comes from, and their commit if there is one. */
export type Revision = { sources?: string; commit?: string | null };
const REPO = "https://github.com/parthDOOM/escapement";

const same = (a: Revision, b: Revision | null) => !!a.sources && a.sources === b?.sources;

/** Under a figure: where its data come from. `live`: simulated on this page, by the tools it loaded. */
export default function Provenance({ of, live = false }: { of: Revision | null; live?: boolean }) {
  const [tools, error, retry] = useJson<Revision>("py/revision.json");
  if (!of && !live) return null;
  const rev = live ? tools : of;
  const old = !live && !!tools && !same(of!, tools);
  return (
    <p className="dim small provenance">
      {live ? "Simulated in your browser" : "Simulated when the site was built"}
      {rev?.sources && <>, from {rev.commit
        ? <a href={`${REPO}/tree/${rev.commit}`}>commit {rev.commit.slice(0, 7)}</a>
        : <>sources <code>{rev.sources}</code></>}</>}.{" "}
      {old && <b className="bad">The tools on this page are another version: reload it. </b>}
      {error && !live && <span className="bad">Whether that is this page's version could not be checked.{" "}
        <button type="button" className="icon-btn" onClick={retry}>Retry</button>{" "}</span>}
      The FPGA's own pins were <a href={asset("fpga/#takeovers")}>recorded around 12,000 takeovers</a>.
    </p>
  );
}
