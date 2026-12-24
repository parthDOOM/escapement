// The held-out bench (fpga/tangprimer25k/README.md, "Held-out round on the bench", Wiring;
// fpga/results/2026-12-23-bench/RUNLOG.md, item 14): each recorded line's net, joined on a breadboard row:
// the chip's pin at the Dock, the Pico W's wire for the same pin, 1.5 kohm to 3.3 V and one input of the
// second Pico, which records it. Microwire's second half moves channel 0 to uio[2].
import { DockPin, Dot, Res, W } from "./EthCircuit";

const L0 = "var(--ok)";
const L1 = "var(--m3)";
const ALT = "var(--brass)";

/** A pin of the recorder Pico. */
function Rec({ y, name, role, c }: { y: number; name: string; role: string; c?: string }) {
  return (
    <g>
      <circle cx={812} cy={y} r={5} fill="var(--bg)" stroke={c ?? "var(--fg-2)"} strokeWidth={1.8} />
      <text x={826} y={y - 2} fontSize={13} fontWeight={600} fill="var(--fg)">{name}</text>
      <text x={826} y={y + 14} fontSize={11} fill="var(--fg-3)">{role}</text>
    </g>
  );
}

function Line({ y, c, sig, col, gp, ch, pin }:
  { y: number; c: string; sig: string; col: number; gp: string; ch: number; pin: string }) {
  const N = 520;
  return (
    <g>
      <text x={N + 14} y={y - 76} fontSize={12} fontWeight={600} fill="var(--fg-2)">3.3 V</text>
      <line x1={N - 10} y1={y - 80} x2={N + 10} y2={y - 80} stroke="var(--fg-2)" strokeWidth={1.8} />
      <W d={`M${N} ${y - 80} V${y - 66}`} />
      <Res x={N} y={y - 66} len={44} vertical label="1.5 kΩ" side="right" />
      <W d={`M${N} ${y - 22} V${y}`} />
      <DockPin y={y} sig={sig} where={`the Dock, J6 top row, col ${col}`} />
      <W d={`M237 ${y} H807`} c={c} /><Dot x={N} y={y} /><Dot x={400} y={y} />
      <DockPin y={y + 44} sig={gp} where="the Pico W" />
      <W d={`M237 ${y + 44} H400 V${y}`} c={c} />
      <Rec y={y} name={pin} role={`channel ${ch}`} c={c} />
    </g>
  );
}

export default function HeldoutCircuit() {
  return (
    <svg className="fig-svg" viewBox="0 0 1110 470" role="img"
      aria-label="The held-out bench. The chip's uio[0], J6 top row column 6 on the Dock, joins the Pico W's GP9, a 1.5 kilohm resistor to 3.3 volts and the recorder Pico's GP2, channel 0. uio[1], column 5, joins the Pico W's GP18, a second 1.5 kilohm resistor and the recorder's GP3, channel 1. For the second half of Microwire, channel 0 moves to uio[2], column 4, with the Pico W's GP19. The recorder's debug ground goes to the Pico W's pin 38.">
      <text x={20} y={30} fontSize={13} fill="var(--fg-3)">The chip and its host</text>
      <text x={460} y={30} fontSize={13} fill="var(--brass)" textAnchor="middle">Breadboard</text>
      <text x={800} y={30} fontSize={13} fill="var(--fg-3)">Recorder, a second Pico</text>
      <rect x={792} y={48} width={300} height={400} rx={10} fill="none" stroke="var(--line)" strokeWidth={1.4} />
      <Line y={130} c={L0} sig="uio[0]" col={6} gp="GP9 (wire 22)" ch={0} pin="GP2, pin 4" />
      <Line y={280} c={L1} sig="uio[1]" col={5} gp="GP18 (wire 23)" ch={1} pin="GP3, pin 5" />

      {/* Microwire's data line, recorded in its second half */}
      <DockPin y={376} sig="uio[2]" where="col 4, and the Pico W's GP19" />
      <W d="M237 376 H700 V130" c={ALT} dash="5 5" />
      <text x={250} y={366} fontSize={11} fill="var(--brass)">Microwire’s data line: channel 0 moves here for its second half</text>

      <DockPin y={424} sig="GND" where="the Pico W's pin 38" />
      <W d="M237 424 H807" />
      <Rec y={424} name="GND" role="debug header" />
    </svg>
  );
}
