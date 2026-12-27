import { Component, lazy, Suspense } from "react";
import Header from "../components/Header";
import Footer from "../components/Footer";
import Ruler from "../components/Ruler";
import { History } from "../components/Power";
import { asset } from "../lib/util";

const Slice3D = lazy(() => import("../components/Slice3D"));
const REPO = "https://github.com/parthDOOM/escapement";
const SECTIONS = [["transistors", "Transistors"], ["history", "Layout history"]] as const;

class Guard extends Component<{ children: React.ReactNode }, { err: string | null }> {
  state = { err: null as string | null };
  static getDerivedStateFromError(e: Error) { return { err: e.message }; }
  render() {
    return this.state.err
      ? <div className="loading" style={{ minHeight: 200 }}>This figure could not be drawn ({this.state.err}).</div>
      : this.props.children;
  }
}

// The transistor close-up and layout history. The chip's page carries the full die and power chart.
export default function SiliconApp() {
  return (
    <>
      <Header sections={SECTIONS} page="silicon" />
      <main id="top">
        <section className="hero page-hero">
          <div className="wrap">
            <h1>The layout</h1>
            <p className="lede">Version 4 down to its transistors, and the layouts that led to it: eight by four Tiny
              Tapeout tiles in IHP's SG13CMOS5L, a 130 nm process.
              See the full die and sign-off figures on <a href={asset("#silicon")}>the chip’s page</a>.</p>
          </div>
        </section>
        <Ruler n={31} />
        <section id="transistors">
          <div className="wrap">
            <div className="sec-head">
              <h2>Down to the transistors</h2>
            </div>
            <div className="cols transistor-overview">
              <Guard><Suspense fallback={<div className="loading" style={{ minHeight: 380 }}>loading…</div>}>
                <Slice3D />
              </Suspense></Guard>
              <div className="prose">
                <p>Red polysilicon gates cross green active regions to form transistors.
                  Contacts and vias connect the devices to four signal layers, Metal1 through Metal4.
                  Each standard-cell row is 3.78 µm tall.</p>
                <h3>From the GDS back to the RTL</h3>
                <p>What is manufactured is the GDS and not the netlist. We read it a second time with KLayout, name each
                  cell by a hash of its shapes and trace the wires from Metal1 to Metal4. All <strong>138,034 cells</strong>,
                  fillers included, and <strong>42,365 nets</strong> agree with the sign-off netlist, and the traced netlist
                  is proved sequentially equivalent to the RTL across 337 bits. A deleted via, a short between two signals
                  and a short to a supply rail are drawn into the GDS on every run, and each is caught.{" "}
                  <a href={`${REPO}/blob/master/docs/04-VERIFICATION.md#the-netlist-read-back-from-the-gds`}>How it works</a></p>
              </div>
            </div>
            <div className="cols" style={{ marginTop: "2.5rem" }}>
              <div className="prose">
                <h3>Routing and timing</h3>
                <p>Wiring limits this block, not area. It is more than twice as wide as it is tall, and only two of the
                  signal layers run horizontally, one of them shared with the cells' pins and supply rails. Both SRAMs
                  therefore stand in one column at the right edge, and the logic is one region with no macro in its
                  paths.</p>
                <p>At 50 MHz a 32-bit deadline comparison and the pin update it decides do not fit in one cycle. The chip
                  makes the comparison a cycle ahead and registers the answer, and a proof shows that the early answer is
                  always the right one.</p>
              </div>
              <div className="prose">
                <h3>Area and power</h3>
                <p>Half of the 5,460 storage cells are latches, which take 27 µm² where a flip-flop takes 49. A register bank
                  gets the clock only when it is written, through one of 146 clock gates.</p>
                <p>With version 3.4.2's settings the understudy and six registers did not meet timing. Two repair steps
                  disagreed on how long a wire may be, the second filled the middle of the block with buffers, and the
                  clock's root nets went round by the edges at up to three times the length they needed.</p>
              </div>
            </div>
          </div>
        </section>
        <Ruler n={32} />
        <section id="history" className="band">
          <div className="wrap">
            <div className="sec-head">
              <h2>From version 1.0 to 4.0</h2>
            </div>
            <History />
            <p className="more"><a href={`${REPO}/blob/master/docs/03-PHYSICAL-DESIGN.md`}>Physical design in full:
              floorplan, sign-off at every corner, power</a></p>
          </div>
        </section>
      </main>
      <Footer>Built with Tiny Tapeout, LibreLane and OpenROAD, on SRAM macros from IHP-Open-PDK.</Footer>
    </>
  );
}
