import { Component, lazy, Suspense } from "react";
import Header from "../components/Header";
import Ruler from "../components/Ruler";
import { History } from "../components/Power";
import { asset } from "../lib/util";

const Slice3D = lazy(() => import("../components/Slice3D"));
const REPO = "https://github.com/parthDOOM/escapement";
const SECTIONS = [["transistors", "Transistors"], ["history", "Twelve layouts"]] as const;

class Guard extends Component<{ children: React.ReactNode }, { err: string | null }> {
  state = { err: null as string | null };
  static getDerivedStateFromError(e: Error) { return { err: e.message }; }
  render() {
    return this.state.err
      ? <div className="loading" style={{ minHeight: 200 }}>This figure could not be drawn ({this.state.err}).</div>
      : this.props.children;
  }
}

// The layout in depth, moved here from the chip's page: the transistor close-up and the twelve
// adopted layouts from v1.0 to v3.4 (Power.tsx, VERSIONS). The chip's page keeps the die, its sign-off numbers and power.
export default function SiliconApp() {
  return (
    <>
      <Header sections={SECTIONS} page="silicon" />
      <main id="top">
        <section className="hero page-hero">
          <div className="wrap">
            <p className="eyebrow">Physical design · v3.4 · IHP SG13CMOS5L 130 nm · 8×4 tiles</p>
            <h1>The <em>layout</em></h1>
            <p className="lede">The die as it goes to silicon, cut down to its transistors, and the twelve layouts that
              led to it. The whole die, its sign-off numbers and its power are on <a href={asset("#silicon")}>the
              chip's page</a>.</p>
          </div>
        </section>
        <Ruler n={31} />
        <section id="transistors">
          <div className="wrap">
            <div className="cols transistor-overview">
              <Guard><Suspense fallback={<div className="loading" style={{ minHeight: 380 }}>loading…</div>}>
                <Slice3D />
              </Suspense></Guard>
              <div className="prose">
                <h3>Down to the transistors</h3>
                <p>In the final layout, red polysilicon gates cross green active regions to form transistors.
                  Contacts and vias connect the devices to four signal layers, Metal1 through Metal4.
                  Each standard-cell row is 3.78 µm tall.</p>
                <h3>From the GDS back to the RTL</h3>
                <p>In KLayout, we identified cells by shape and rebuilt the wiring from the v3.4 GDS. All{" "}
                  <strong>137,997 placed cells</strong> and <strong>39,339 nets</strong> matched the sign-off netlist.
                  We then proved the extracted netlist sequentially equivalent to the RTL. The comparison caught a
                  deleted via and an added Metal2 short in separate controls.{" "}
                  <a href={`${REPO}/blob/f264186d34f885d8521d6eec975a5469fbbe283c/docs/04-VERIFICATION.md#the-netlist-read-back-from-the-gds`}>
                    Read the extraction and proof results
                  </a>.</p>
              </div>
            </div>
            <div className="cols" style={{ marginTop: "2.5rem" }}>
              <div className="prose">
                <h3>Routing and timing</h3>
                <p>Each SRAM blocks three of the four signal layers over its footprint. Using Metal1 for signals cut
                  global-route overflow from 5,276 to 76 on the six-by-four layouts. On the eight-by-four layout,
                  placing both SRAMs along the east edge leaves a continuous region for the logic and its horizontal routes.</p>
                <p>Moving deadline checks, instruction decode, operand reads and pin-write decisions earlier shortened
                  the path to commit. Version 3.4 is signed off at 20 ns (50 MHz).</p>
              </div>
              <div className="prose">
                <h3>Area and power</h3>
                <p>In v1.4, replacing most register flip-flops with latches that were 44% smaller made room for the
                  line unit. The v3.4 layout has 5,621 storage cells, including 128 clock-gate latches. A gated register
                  bank receives the clock only when written.</p>
                <p>A waiting context reissues its held instruction and saves a program-store read. The SRAMs are
                  selected only for an access.</p>
              </div>
            </div>
          </div>
        </section>
        <Ruler n={32} />
        <section id="history" className="band">
          <div className="wrap">
            <div className="sec-head">
              <p className="eyebrow">History</p>
              <h2>Twelve layouts, one story</h2>
            </div>
            <History />
            <p className="more"><a href={`${REPO}/blob/master/docs/03-PHYSICAL-DESIGN.md`}>Physical design in full:
              floorplan, sign-off at every corner, power →</a></p>
          </div>
        </section>
      </main>
      <footer>
        <div className="wrap">
          <span>Escapement · Apache-2.0 · an entry to the Jane Street protocol emulator competition</span>
          <span>SRAM macros from IHP-Open-PDK · built with Tiny Tapeout, LibreLane and OpenROAD</span>
        </div>
      </footer>
    </>
  );
}
