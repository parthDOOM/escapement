// The I2C timing bench (fpga/tangprimer25k/README.md, "Measured controller and a target at the timing
// limits"): the controller's pins and the target's are the chip's own, joined at J6 by a jumper from the top
// row to the bottom one; the SSD1306 module's resistors pull both lines up and the analyser listens.
import { DockPin, Dot, Res, W } from "./EthCircuit";

const SCL = "var(--ok)";
const SDA = "var(--m3)";

function End({ y, name, role, c }: { y: number; name: string; role: string; c?: string }) {
  return (
    <g>
      <circle cx={812} cy={y} r={5} fill="var(--bg)" stroke={c ?? "var(--fg-2)"} strokeWidth={1.8} />
      <text x={826} y={y - 2} fontSize={13} fontWeight={600} fill="var(--fg)">{name}</text>
      <text x={826} y={y + 14} fontSize={11} fill="var(--fg-3)">{role}</text>
    </g>
  );
}

function Bus({ y, c, name, col, up, down, gp }:
  { y: number; c: string; name: string; col: number; up: number; down: number; gp: string }) {
  const J = 360, N = 560;
  return (
    <g>
      <DockPin y={y} sig={`controller, uio[${up}]`} where={`J6 top row, col ${col}`} />
      <DockPin y={y + 50} sig={`target, uio[${down}]`} where={`J6 bottom row, col ${col}`} />
      <W d={`M237 ${y} H807`} c={c} /><W d={`M237 ${y + 50} H${J} V${y}`} c={c} /><Dot x={J} y={y} />
      <text x={J + 14} y={y + 32} fontSize={11} fill="var(--fg-3)">jumper</text>
      <text x={430} y={y - 10} fontSize={13} fontWeight={600} fill={c}>{name}</text>
      <line x1={N - 10} y1={y - 80} x2={N + 10} y2={y - 80} stroke="var(--fg-2)" strokeWidth={1.8} />
      <text x={N + 14} y={y - 76} fontSize={12} fontWeight={600} fill="var(--fg-2)">3.3 V</text>
      <W d={`M${N} ${y - 80} V${y - 66}`} />
      <Res x={N} y={y - 66} len={44} vertical label="pull-up" sub="on the OLED module" side="right" />
      <W d={`M${N} ${y - 22} V${y}`} /><Dot x={N} y={y} />
      <End y={y} name={gp} role={`analyser: ${name}`} c={c} />
    </g>
  );
}

export default function I2cCircuit() {
  return (
    <svg className="fig-svg" viewBox="0 0 1110 410" role="img"
      aria-label="The I2C timing bench. SCL joins the controller's uio[2], J6 top row column 4, by a jumper to the target's uio[6] on the bottom row, to a pull-up on the SSD1306 module and to the analyser's GP2. SDA joins uio[3] and uio[7], column 3, to the module's other pull-up and the analyser's GP3. The analyser's ground goes to the bench ground.">
      <text x={20} y={30} fontSize={13} fill="var(--fg-3)">The chip, both ends of the bus</text>
      <text x={800} y={30} fontSize={13} fill="var(--fg-3)">Logic analyser, a second Pico</text>
      <Bus y={130} c={SCL} name="SCL" col={4} up={2} down={6} gp="GP2" />
      <Bus y={280} c={SDA} name="SDA" col={3} up={3} down={7} gp="GP3" />
      <DockPin y={380} sig="GND" where="the bench ground" />
      <W d="M237 380 H807" /><End y={380} name="GND" role="" />
    </svg>
  );
}
