// The flash, display and keyboard bench (fpga/esp32/flash-display.svg): the display and the ESP32 share SCL and SDA, the
// flash and the ESP32 the four SPI lines, and the laptop's USB port has uio[1:0] with the low-speed pull-up on the Pico's GP9.
import { CablePin, DockPin, Dot, Res, W } from "./EthCircuit";

const PART = "var(--brass)";
const ROWS: { y: number; sig: string; dock: string; gp: string; dev: string; esp: string; c: string; pull?: number }[] = [
  { y: 132, sig: "SCL on uio[2]", dock: "J6 top row, col 4", gp: "GP19", dev: "SCL", esp: "D22", c: "var(--ok)", pull: 800 },
  { y: 202, sig: "SDA on uio[3]", dock: "J6 top row, col 3", gp: "GP20", dev: "SDA", esp: "D21", c: "var(--m3)", pull: 740 },
  { y: 300, sig: "SCK on uio[4]", dock: "J6 bottom row, col 6", gp: "GP21", dev: "CLK", esp: "D18", c: "var(--c2)" },
  { y: 354, sig: "MOSI on uio[5]", dock: "J6 bottom row, col 5", gp: "GP22", dev: "DI", esp: "D23", c: "var(--c2)" },
  { y: 408, sig: "MISO on uio[6]", dock: "J6 bottom row, col 4", gp: "GP26", dev: "DO", esp: "D19", c: "var(--c2)" },
  { y: 462, sig: "CS on uio[7]", dock: "J6 bottom row, col 3", gp: "GP27", dev: "CS", esp: "D5", c: "var(--c2)" },
];
const DEVICES: [number, number, string][] = [[88, 140, "SSD1306, 3.3 V"], [256, 232, "W25Q32, 3.3 V"]];

export default function FlashCircuit() {
  const top = 62, dp = 556, dm = 616, pu = 712, gnd = 772, N = 560;
  return (
    <svg className="fig-svg" viewBox="0 0 1110 810" role="img"
      aria-label="The flash, display and keyboard bench. SCL, uio[2], and SDA, uio[3], join the SSD1306 display and the ESP32's D22 and D21, with 4.7 kilohm pull-ups to the Pico W's 3.3 volts. The flash's CLK, DI, DO and CS are on uio[4] to uio[7] and on the ESP32's D18, D23, D19 and D5. uio[0] and uio[1] go through 27 ohms each to D+ and D minus of the laptop's USB port, and 1.5 kilohms go from D minus to the Pico W's GP9. The grounds are joined.">
      <text x={20} y={30} fontSize={13} fill="var(--fg-3)">From the Dock</text>
      <text x={400} y={30} fontSize={13} fill={PART} textAnchor="middle">Rows of the Pico W</text>
      <text x={866} y={30} fontSize={13} fill="var(--fg-3)">ESP32</text>
      <rect x={850} y={100} width={240} height={388} rx={10} fill="none" stroke="var(--line)" strokeWidth={1.4} />
      {DEVICES.map(([y, h, name]) => (
        <g key={name}>
          <rect x={535} y={y} width={150} height={h} rx={10} fill="var(--bg)" stroke="var(--line)" strokeWidth={1.4} />
          <text x={610} y={y - 8} fontSize={12} fontWeight={600} fill="var(--fg)" textAnchor="middle">{name}</text>
        </g>
      ))}
      <W d={`M740 ${top} H800`} c="var(--m3)" />
      <text x={730} y={top - 12} fontSize={12} fontWeight={600} fill="var(--fg)" textAnchor="middle">3.3 V, the Pico W's pin 36</text>
      {ROWS.map((r) => (
        <g key={r.sig}>
          <DockPin y={r.y} sig={r.sig} where={r.dock} />
          <W d={`M237 ${r.y} H345`} c={r.c} />
          <rect x={345} y={r.y - 9} width={110} height={18} rx={4} fill="var(--bg)" stroke={PART} strokeWidth={1.6} />
          {[0, 1, 2, 3].map((k) => <circle key={k} cx={361 + 26 * k} cy={r.y} r={3} fill={PART} />)}
          <text x={400} y={r.y - 15} fontSize={11} fill="var(--fg-3)" textAnchor="middle">{r.gp}</text>
          <W d={`M455 ${r.y} H862`} c={r.c} />
          <Dot x={610} y={r.y} />
          <text x={610} y={r.y - 11} fontSize={12} fill="var(--fg)" textAnchor="middle">{r.dev}</text>
          {r.pull && <>
            <Res x={r.pull} y={top} len={40} vertical label="4.7 kΩ" side={r.pull === 800 ? "right" : "left"} />
            <W d={`M${r.pull} ${top + 40} V${r.y}`} c={r.c} /><Dot x={r.pull} y={r.y} />
          </>}
          <circle cx={867} cy={r.y} r={5} fill="var(--bg)" stroke={r.c} strokeWidth={1.8} />
          <text x={882} y={r.y + 4} fontSize={13} fontWeight={600} fill="var(--fg)">{r.esp}</text>
        </g>
      ))}

      <text x={800} y={dp - 34} fontSize={13} fill="var(--fg-3)">USB cable to the laptop</text>
      <DockPin y={dp} sig="D+ on uio[0]" where="J6 top row, col 6" />
      <W d={`M237 ${dp} H345`} /><Res x={345} y={dp} label="27 Ω" />
      <W d={`M401 ${dp} H800`} c="var(--ok)" />
      <CablePin y={dp} c="var(--ok)" stripe={false} name="green, D+" role="the laptop's port" />
      <DockPin y={dm} sig="D− on uio[1]" where="J6 top row, col 5" />
      <W d={`M237 ${dm} H345`} /><Res x={345} y={dm} label="27 Ω" side="below" />
      <W d={`M401 ${dm} H800`} c="var(--fg-3)" /><Dot x={N} y={dm} />
      <CablePin y={dm} c="var(--fg-3)" stripe={false} name="white, D−" role="the laptop's port" />
      <W d={`M${N} ${dm} V${dm + 22}`} />
      <Res x={N} y={dm + 22} len={48} vertical label="1.5 kΩ" sub="low-speed pull-up" side="right" />
      <W d={`M${N} ${dm + 70} V${pu}`} />
      <DockPin y={pu} sig="GP9" where="the Pico W" />
      <W d={`M237 ${pu} H${N}`} />
      <text x={250} y={pu + 20} fontSize={12} fontWeight={600} fill={PART}>3.3 V once usb_hid runs</text>
      <DockPin y={gnd} sig="GND" where="the Pico W's ground" />
      <W d={`M237 ${gnd} H800`} />
      <CablePin y={gnd} c="var(--fg-2)" stripe={false} name="black, GND" role="display, flash and ESP32 too" />
    </svg>
  );
}
