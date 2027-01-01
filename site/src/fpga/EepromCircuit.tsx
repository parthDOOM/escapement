// The EEPROM bench (fpga/esp32/eeprom.svg): the 24C256 and the ESP32 share SCL and SDA.
import { DockPin, Dot, Res, W } from "./EthCircuit";

const PART = "var(--brass)";
const ROWS: [number, string, string, string, string, string, string, number][] = [
  [132, "SCL on uio[2]", "J6 top row, col 4", "GP19", "SCL", "D22", "var(--ok)", 800],
  [202, "SDA on uio[3]", "J6 top row, col 3", "GP20", "SDA", "D21", "var(--m3)", 740],
];

export default function EepromCircuit() {
  return (
    <svg className="fig-svg" viewBox="0 0 1000 330" role="img"
      aria-label="The EEPROM bench. SCL, uio[2], and SDA, uio[3], join the 24C256 and the ESP32's D22 and D21, with 4.7 kilohm pull-ups to 3.3 volts. The 24C256 takes 3.3 volts from the Dock, and its A0, A1, A2 and WP go to ground. The grounds are joined.">
      <text x={20} y={30} fontSize={13} fill="var(--fg-3)">From the Dock</text>
      <text x={400} y={30} fontSize={13} fill={PART} textAnchor="middle">Rows of the Pico W</text>
      <text x={866} y={30} fontSize={13} fill="var(--fg-3)">ESP32</text>
      <rect x={850} y={100} width={130} height={200} rx={10} fill="none" stroke="var(--line)" strokeWidth={1.4} />
      <rect x={535} y={88} width={150} height={222} rx={10} fill="var(--bg)" stroke="var(--line)" strokeWidth={1.4} />
      <text x={610} y={80} fontSize={12} fontWeight={600} fill="var(--fg)" textAnchor="middle">24C256</text>
      <W d="M740 62 H800" c="var(--m3)" />
      <text x={770} y={50} fontSize={12} fontWeight={600} fill="var(--fg)" textAnchor="middle">3.3 V</text>
      {ROWS.map(([y, sig, dock, gp, dev, esp, c, pull]) => (
        <g key={sig}>
          <DockPin y={y} sig={sig} where={dock} />
          <W d={`M237 ${y} H345`} c={c} />
          <rect x={345} y={y - 9} width={110} height={18} rx={4} fill="var(--bg)" stroke={PART} strokeWidth={1.6} />
          {[0, 1, 2, 3].map((k) => <circle key={k} cx={361 + 26 * k} cy={y} r={3} fill={PART} />)}
          <text x={400} y={y - 15} fontSize={11} fill="var(--fg-3)" textAnchor="middle">{gp}</text>
          <W d={`M455 ${y} H862`} c={c} />
          <Dot x={610} y={y} />
          <text x={610} y={y - 11} fontSize={12} fill="var(--fg)" textAnchor="middle">{dev}</text>
          <Res x={pull} y={62} len={40} vertical label="4.7 kΩ" side={pull === 800 ? "right" : "left"} />
          <W d={`M${pull} 102 V${y}`} c={c} /><Dot x={pull} y={y} />
          <circle cx={867} cy={y} r={5} fill="var(--bg)" stroke={c} strokeWidth={1.8} />
          <text x={882} y={y + 4} fontSize={13} fontWeight={600} fill="var(--fg)">{esp}</text>
        </g>
      ))}
      <DockPin y={246} sig="3.3 V" where="the Dock" />
      <W d="M237 246 H535" c="var(--m3)" />
      <text x={546} y={250} fontSize={12} fill="var(--fg)">VCC</text>
      <DockPin y={286} sig="GND" where="the Pico W's ground" />
      <W d="M237 286 H535" /><W d="M685 286 H862" />
      <text x={546} y={290} fontSize={10.5} fill="var(--fg)">GND, A0, A1, A2, WP</text>
      <circle cx={867} cy={286} r={5} fill="var(--bg)" stroke="var(--fg-2)" strokeWidth={1.8} />
      <text x={882} y={290} fontSize={13} fontWeight={600} fill="var(--fg)">GND</text>
    </svg>
  );
}
