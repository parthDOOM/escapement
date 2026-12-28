// The shared CAN bus (fpga/esp32/bus.svg): one wire with one pull-up, and three nodes that only pull it low.
import { Dot, Res, W } from "./EthCircuit";

const NODES: [number, string, string, string, string][] = [
  [180, "Escapement", "on the FPGA", "uio[4]", "can_tx_lu"],
  [445, "ESP32", "DevKit V1", "D25", "its own CAN controller"],
  [710, "Raspberry Pi Pico", "the third node", "GP2, pin 4", "can2040, from RAM"],
];

export default function CanBusCircuit() {
  const bus = 130, gnd = 320;
  return (
    <svg className="fig-svg" viewBox="0 0 930 350" role="img"
      aria-label="One CAN wire joins the chip's uio[4], the ESP32's pin D25 and a Pico's GP2, all open drain. A 1.5 kilohm resistor pulls it up to the Pico W's 3.3 volts. The grounds are joined.">
      <W d={`M60 ${bus} H870`} c="var(--c2)" />
      <text x={60} y={bus - 14} fontSize={13} fontWeight={600} fill="var(--fg)">The CAN wire</text>
      <W d={`M60 ${gnd} H870`} />
      <text x={60} y={gnd + 20} fontSize={12} fill="var(--fg-3)">Common ground</text>
      {NODES.map(([x, name, sub, pin, role]) => (
        <g key={name}>
          <W d={`M${x} ${bus} V182`} c="var(--c2)" /><Dot x={x} y={bus} />
          <W d={`M${x} 284 V${gnd}`} /><Dot x={x} y={gnd} />
          <rect x={x - 100} y={182} width={200} height={102} rx={10} fill="var(--bg)" stroke="var(--line)" strokeWidth={1.4} />
          <text x={x} y={207} fontSize={14} fontWeight={600} fill="var(--fg)" textAnchor="middle">{name}</text>
          <text x={x} y={225} fontSize={12} fill="var(--fg-3)" textAnchor="middle">{sub}</text>
          <text x={x} y={248} fontSize={12} fill="var(--fg)" textAnchor="middle">{pin}, open drain</text>
          <text x={x} y={267} fontSize={12} fill="var(--fg-3)" textAnchor="middle">{role}</text>
        </g>
      ))}
      <W d={`M850 38 V58`} c="var(--m3)" />
      <Res x={850} y={58} len={40} vertical label="1.5 kΩ" side="left" />
      <W d={`M850 98 V${bus}`} c="var(--c2)" /><Dot x={850} y={bus} />
      <text x={870} y={28} fontSize={12} fontWeight={600} fill="var(--fg)" textAnchor="end">3.3 V, the Pico W's pin 36</text>
    </svg>
  );
}
