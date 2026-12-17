import { useState } from "react";

// From info.yaml. Each Tiny Tapeout design gets 8 inputs, 8 outputs and 8 bidirectional pins.
type Pin = { id: string; name: string; kind: "host" | "a" | "b" | "status"; about: string };
const IN: Pin[] = [
  { id: "ui[0]", name: "HOST_CS_N", kind: "host", about: "Host SPI chip select, active low. A command is one CS_N-low frame." },
  { id: "ui[1]", name: "HOST_SCK", kind: "host", about: "Host SPI clock, mode 0, up to f_clk / 8. Oversampled in the core clock: one clock domain." },
  { id: "ui[2]", name: "HOST_MOSI", kind: "host", about: "Host SPI data in: commands, memory images, mailbox words." },
  ...[0, 1, 2, 3, 4].map((k): Pin => ({ id: `ui[${k + 3}]`, name: `B${k}_IN`, kind: "b",
    about: `Bank B pin ${k}, input half. A bank B context reads it as its logical pin ${k}.` })),
];
const OUT: Pin[] = [
  { id: "uo[0]", name: "HOST_MISO", kind: "host", about: "Host SPI data out: status, read-backs, mailbox words, debug registers." },
  { id: "uo[1]", name: "IRQ_OR_FAULT", kind: "status", about: "High while a context has a pending interrupt or the first-fault record is valid. IRQ_CLEAR clears selected interrupt bits." },
  { id: "uo[2]", name: "RUN", kind: "status", about: "High after START until STOP or reset. The run remains active if all contexts halt." },
  ...[0, 1, 2, 3, 4].map((k): Pin => ({ id: `uo[${k + 3}]`, name: `B${k}_OUT`, kind: "b",
    about: `Bank B pin ${k}, separate push-pull output. The output is driven high when its internal output enable is clear.` })),
];
const IO: Pin[] = [0, 1, 2, 3, 4, 5, 6, 7].map((k) => ({ id: `uio[${k}]`, name: `P${k}`, kind: "a",
  about: `Bank A pin ${k} can be push-pull or open-drain. Its owner can schedule DRIVE events, and the line unit drives it when it claims the pin.` }));
const KIND = { host: ["--m2", "host link"], status: ["--brass", "status"], a: ["--c1", "bank A protocol pin"], b: ["--c2", "bank B protocol pin"] };

export default function Pinout() {
  const [sel, setSel] = useState<Pin>(IO[0]);
  const col = (title: string, pins: Pin[]) => (
    <div className="pin-col" role="group" aria-label={title}>
      <h4>{title}</h4>
      {pins.map((p) => (
        <button key={p.id} type="button" className={"pin" + (sel.id === p.id ? " on" : "")}
          aria-pressed={sel.id === p.id} aria-controls="pin-detail"
          style={{ ["--k" as string]: `var(${KIND[p.kind][0]})` }}
          onMouseEnter={() => setSel(p)} onFocus={() => setSel(p)} onClick={() => setSel(p)}>
          <span className="mono dim">{p.id}</span><b className="mono">{p.name}</b>
        </button>
      ))}
    </div>
  );
  return (
    <figure className="panel pinout">
      <div className="pin-grid">
        {col("Inputs", IN)}
        {col("Outputs", OUT)}
        {col("Bidirectional", IO)}
      </div>
      <div className="pin-about" id="pin-detail" aria-live="polite">
        <b className="mono">{sel.id} · {sel.name}</b>
        <p>{sel.about}</p>
      </div>
      <div className="arch-key">
        {Object.values(KIND).map(([v, n]) => <span key={n}><i style={{ background: `var(${v})` }} />{n}</span>)}
      </div>
      <figcaption>Select a pin for details. The 24 user pins include four host-link pins, two status pins and
        18 protocol pins. Tiny Tapeout also supplies clock, reset and enable. Escapement defaults to 25 MHz
        and is rated to 50 MHz.</figcaption>
    </figure>
  );
}
