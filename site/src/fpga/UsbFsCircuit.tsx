// The full-speed USB bench (fpga/tangprimer25k/README.md, Full speed; fpga/results/2026-12-22-bench,
// item 24): the low-speed circuit with the 1.5 kohm pull-up moved from D- to D+, since a full-speed
// device announces itself on D+. The chip's D+ and D- leave J6's top row through 27 ohms each to a
// USB cable cut open at its far end; the pull-up hangs from the Pico's GP9, driven high once the
// probe runs; the Pico's GP19 and GP18 (wires 24 and 23) sit on D+ and D- on the cable side as a
// passive PIO sampler that records the host's tokens; J6 col 4 stays empty.
import { CablePin, DockPin, Dot, Res, W } from "./EthCircuit";

const DP = "var(--ok)";
const DM = "var(--fg-3)";
const GND = "var(--fg-2)";
const TAP = "var(--m3)";

export default function UsbFsCircuit() {
  const pu = 86, dp = 176, s1 = 236, dm = 316, s2 = 376, gnd = 446, vbus = 506;
  const N = 540, T1 = 660, T2 = 700;
  return (
    <svg className="fig-svg" viewBox="0 0 1110 540" role="img"
      aria-label="The full-speed USB bench. D+, the chip's uio[0] on J6 top row column 6, goes through 27 ohms to the USB cable's green wire; on the cable side 1.5 kilohms go up to the Pico W's GP9, which drives it high once the probe runs, and the Pico W's GP19 (wire 24) taps the line for its passive sampler. D-, uio[1] on J6 top row column 5, goes through 27 ohms to the cable's white wire, tapped on the cable side by the Pico W's GP18 (wire 23). The cable's black ground wire goes to the Pico W's pin 38. The red VBUS wire is taped off.">
      <text x={20} y={30} fontSize={12} fill="var(--fg-3)" letterSpacing="0.08em">FROM THE DOCK AND THE PICO</text>
      <text x={470} y={30} fontSize={12} fill="var(--brass)" letterSpacing="0.08em" textAnchor="middle">BREADBOARD</text>
      <text x={800} y={30} fontSize={12} fill="var(--fg-3)" letterSpacing="0.08em">USB CABLE TO THE LAPTOP</text>
      <line x1={800} y1={44} x2={800} y2={520} stroke="var(--line)" strokeWidth={1.4} strokeDasharray="3 5" />

      {/* the pull-up's switch, above D+ */}
      <DockPin y={pu} sig="GP9" where="the Pico W (wire 22)" />
      <W d={`M237 ${pu} H${N}`} /><Dot x={N} y={pu} />
      <text x={N + 16} y={pu + 4} fontSize={12} fontWeight={600} fill="var(--brass)">
        3.3 V once the probe runs: the keyboard plugs in at full speed</text>
      <W d={`M${N} ${pu} V${pu + 20}`} />
      <Res x={N} y={pu + 20} len={48} vertical label="1.5 kΩ" sub="full-speed pull-up, on D+" side="right" />
      <W d={`M${N} ${pu + 68} V${dp}`} />

      {/* D+ */}
      <DockPin y={dp} sig="D+ · uio[0]" where="J6 top row, col 6" />
      <W d={`M237 ${dp} H330`} /><Res x={330} y={dp} label="27 Ω" sub="series" />
      <W d={`M386 ${dp} H${N}`} /><Dot x={N} y={dp} />
      <W d={`M${N} ${dp} H800`} c={DP} /><Dot x={T1} y={dp} />
      <CablePin y={dp} c={DP} stripe={false} name="green · D+" role="the laptop's port" />
      {/* GP19 samples D+ */}
      <W d={`M${T1} ${dp} V${s1}`} c={TAP} />
      <DockPin y={s1} sig="GP19" where="the Pico W (wire 24)" />
      <W d={`M237 ${s1} H${T1}`} c={TAP} />
      <text x={T1 - 12} y={s1 + 20} fontSize={11} fill="var(--fg-3)" textAnchor="end">passive sampler: reads only</text>

      {/* D- */}
      <DockPin y={dm} sig="D− · uio[1]" where="J6 top row, col 5" />
      <W d={`M237 ${dm} H330`} /><Res x={330} y={dm} label="27 Ω" sub="series" />
      <W d={`M386 ${dm} H800`} c={DM} /><Dot x={T2} y={dm} />
      <CablePin y={dm} c={DM} stripe={false} name="white · D−" role="the laptop's port" />
      {/* GP18 samples D- */}
      <W d={`M${T2} ${dm} V${s2}`} c={TAP} />
      <DockPin y={s2} sig="GP18" where="the Pico W (wire 23)" />
      <W d={`M237 ${s2} H${T2}`} c={TAP} />
      <text x={T2 - 12} y={s2 + 20} fontSize={11} fill="var(--fg-3)" textAnchor="end">passive sampler: reads only</text>

      {/* ground */}
      <DockPin y={gnd} sig="GND" where="the Pico W's pin 38" />
      <W d={`M237 ${gnd} H800`} c={GND} />
      <CablePin y={gnd} c={GND} stripe={false} name="black · GND" role="" />

      {/* VBUS, not used */}
      <W d={`M760 ${vbus} H800`} c="var(--bad)" dash="3 4" />
      <CablePin y={vbus} c="var(--bad)" stripe={false} name="red · VBUS" role="taped off · separate board power" />
    </svg>
  );
}
