import type { Fpga } from "./types";
import { cssColour, wireColour } from "./types";

const ROLE: Record<string, string> = {
  "ui_in[0]": "CS_n", "ui_in[1]": "SCK", "ui_in[2]": "MOSI",
  "uo_out[0]": "MISO", "uo_out[1]": "IRQ", "uo_out[2]": "RUN",
};

const CONNECTORS = [
  { dock: "J4", label: "Inputs" },
  { dock: "J5", label: "Outputs" },
  { dock: "J6", label: "Bidirectional pins" },
  { dock: "J3", label: "Clock and reset" },
] as const;

export default function PinSchematic({ d }: { d: Fpga }) {
  return (
    <div className="pin-schematics">
      {CONNECTORS.map(({ dock, label }) => (
        <table className="pin-schematic" key={dock}>
          <caption>{dock} <span>{label}</span></caption>
          <thead>
            <tr><th scope="col">Pico W pin</th><th scope="col">Net</th><th scope="col">Dock pin</th></tr>
          </thead>
          <tbody>
            {d.wires.filter((w) => w.dock === dock).sort((a, b) => a.pin - b.pin).map((w) => {
              const colour = wireColour(w);
              return (
                <tr key={w.pin}>
                  <td>{d.pico[w.pico - 1]} <span className="pin-number">{w.pico}</span></td>
                  <td className="pin-connection" style={{ color: cssColour(colour) }} title={`${colour} wire`}>
                    <span className="pin-net">{w.sig}{ROLE[w.sig] && <small> {ROLE[w.sig]}</small>}</span>
                    <span className="visually-hidden">, {colour} wire</span>
                  </td>
                  <td>{w.pin}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ))}
    </div>
  );
}
