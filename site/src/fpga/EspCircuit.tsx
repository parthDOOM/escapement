// The ESP32 bench (fpga/esp32/README.md, Wiring): the ESP32's five lines join breadboard rows on which the
// bring-up wiring already has the Pico W and the Dock. SCL, SDA and the CAN line are open drain, each with a
// pull-up to the Pico W's 3.3 V. One CAN line stands for the bus and both transceivers.
import { DockPin, Dot, Res, W } from "./EthCircuit";

const PART = "var(--brass)";
const ROWS: { y: number; sig: string; dock: string; gp: string; esp: string; role: string; pull?: string; c: string }[] = [
  { y: 130, sig: "SCL on uio[2]", dock: "J6 top row, col 4", gp: "GP19", esp: "D22", role: "I²C controller", pull: "4.7 kΩ", c: "var(--ok)" },
  { y: 210, sig: "SDA on uio[3]", dock: "J6 top row, col 3", gp: "GP20", esp: "D21", role: "I²C controller", pull: "4.7 kΩ", c: "var(--m3)" },
  { y: 290, sig: "CAN on uio[4]", dock: "J6 bottom row, col 6", gp: "GP21", esp: "D25", role: "CAN controller, open drain", pull: "1.5 kΩ", c: "var(--c2)" },
  { y: 370, sig: "uio[0]", dock: "J6 top row, col 6", gp: "GP9", esp: "RX2 (16)", role: "UART, infrared timing", c: "var(--fg-2)" },
  { y: 430, sig: "uio[1]", dock: "J6 top row, col 5", gp: "GP18", esp: "TX2 (17)", role: "UART, infrared timing", c: "var(--fg-2)" },
];

export default function EspCircuit() {
  const top = 62, gnd = 490;
  return (
    <svg className="fig-svg" viewBox="0 0 1110 530" role="img"
      aria-label="The ESP32 bench. Five ESP32 pins join the breadboard rows that connect the Dock to the Pico W. D22 to SCL, uio[2]; D21 to SDA, uio[3]; D25 to the CAN line, uio[4]; pin 16 to uio[0]; pin 17 to uio[1]. SCL and SDA have 4.7 kilohm pull-ups and the CAN line 1.5 kilohms, to 3.3 volts from the Pico W's pin 36. The grounds are joined.">
      <text x={20} y={30} fontSize={13} fill="var(--fg-3)">From the Dock</text>
      <text x={480} y={30} fontSize={13} fill={PART} textAnchor="middle">Rows of the Pico W</text>
      <text x={866} y={30} fontSize={13} fill="var(--fg-3)">ESP32</text>
      <rect x={850} y={44} width={240} height={468} rx={10} fill="none" stroke="var(--line)" strokeWidth={1.4} />
      <W d={`M600 ${top} H720`} c="var(--m3)" />
      <text x={592} y={top + 4} fontSize={12} fontWeight={600} fill="var(--fg)" textAnchor="end">3.3 V, the Pico W's pin 36</text>
      {ROWS.map((r, i) => (
        <g key={r.sig}>
          <DockPin y={r.y} sig={r.sig} where={r.dock} />
          <W d={`M237 ${r.y} H405`} c={r.c} />
          <rect x={405} y={r.y - 9} width={150} height={18} rx={4} fill="var(--bg)" stroke={PART} strokeWidth={1.6} />
          {[0, 1, 2, 3, 4].map((k) => <circle key={k} cx={424 + 28 * k} cy={r.y} r={3} fill={PART} />)}
          <text x={480} y={r.y - 16} fontSize={11} fill="var(--fg-3)" textAnchor="middle">{r.gp}</text>
          <W d={`M555 ${r.y} H862`} c={r.c} />
          {r.pull && <>
            <W d={`M${720 - 40 * i} ${top} V${r.y - 62}`} c="var(--m3)" /><Dot x={720 - 40 * i} y={top} />
            <Res x={720 - 40 * i} y={r.y - 62} len={40} vertical label={r.pull} side="right" />
            <W d={`M${720 - 40 * i} ${r.y - 22} V${r.y}`} c={r.c} /><Dot x={720 - 40 * i} y={r.y} />
          </>}
          <circle cx={867} cy={r.y} r={5} fill="var(--bg)" stroke={r.c} strokeWidth={1.8} />
          <text x={882} y={r.y - 2} fontSize={13} fontWeight={600} fill="var(--fg)">{r.esp}</text>
          <text x={882} y={r.y + 14} fontSize={11} fill="var(--fg-3)">{r.role}</text>
        </g>
      ))}
      <DockPin y={gnd} sig="GND" where="the Pico W's ground" />
      <W d={`M237 ${gnd} H862`} />
      <circle cx={867} cy={gnd} r={5} fill="var(--bg)" stroke="var(--fg-2)" strokeWidth={1.8} />
      <text x={882} y={gnd + 4} fontSize={13} fontWeight={600} fill="var(--fg)">GND</text>
    </svg>
  );
}
