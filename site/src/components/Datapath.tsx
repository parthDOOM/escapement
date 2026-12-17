const BLOCKS = [
  { x: 36, y: 48, w: 160, h: 76, tick: "t", title: "Fetch", lines: ["Select slot owner", "Address by page and PC"] },
  { x: 238, y: 48, w: 160, h: 76, title: "Program SRAM", lines: ["1,024 × 32 bits", "Four pages of 256 words"], memory: true },
  { x: 440, y: 48, w: 160, h: 76, tick: "t + 1", title: "Latch instruction", lines: ["32-bit word", "Track the fetch address"] },
  { x: 642, y: 48, w: 160, h: 76, tick: "t + 2", title: "Decode and read", lines: ["Decode opcode", "Read context operands"] },
  { x: 844, y: 48, w: 160, h: 76, tick: "t + 3", title: "Execute / commit", lines: ["ALU, branch, wait", "Apply instruction effects"] },
  { x: 36, y: 202, w: 160, h: 69, title: "Context state", lines: ["PC, registers, flags, timer", "Four contexts"] },
  { x: 260, y: 202, w: 172, h: 69, title: "Data tape SRAM", lines: ["256 × 32 bits", "Data and packet buffer"], memory: true },
  { x: 548, y: 202, w: 176, h: 69, title: "Tick counter", lines: ["Shared 32-bit timebase", "40 ns per tick at 25 MHz"] },
  { x: 844, y: 202, w: 160, h: 69, title: "Event admission", lines: ["Wait when the FIFO is full", "Check deadline and pins"] },
  { x: 36, y: 326, w: 160, h: 72, title: "Pin banks", lines: ["Value and output enable", "Push-pull or open-drain"] },
  { x: 260, y: 326, w: 172, h: 72, title: "Line unit", lines: ["Send packet bits", "Coding, stuffing and CRC"] },
  { x: 548, y: 326, w: 176, h: 72, title: "Event retirement", lines: ["Use the head at its deadline", "Drive pins or start a packet"] },
  { x: 844, y: 326, w: 160, h: 72, title: "Event FIFO", lines: ["Four entries per context", "Absolute deadlines"] },
];

const PATHS = [
  { d: "M196 86H238" },
  { d: "M398 86H440" },
  { d: "M600 86H642" },
  { d: "M802 86H844" },
  { d: "M94 202V124" },
  { d: "M94 151H722V124", label: "Operands", x: 488, y: 145 },
  { d: "M910 124V168H162V202", label: "State writeback", x: 488, y: 162 },
  { d: "M956 124V185H346V202", label: "LDT / STT", x: 488, y: 179, both: true },
  { d: "M988 124V202", label: "Event", x: 1010, y: 167 },
  { d: "M724 235H844", label: "Current tick", x: 784, y: 229, time: true },
  { d: "M636 271V326", time: true },
  { d: "M924 271V326", label: "Admitted", x: 962, y: 303 },
  { d: "M844 360H724", label: "Head event", x: 784, y: 354 },
  { d: "M548 360H432", label: "LINE event", x: 490, y: 354 },
  { d: "M260 360H196", label: "Bits", x: 228, y: 354 },
  { d: "M346 271V326", label: "Packet words", x: 402, y: 303, both: true },
  { d: "M588 398V422H116V398", label: "DRIVE", x: 350, y: 416 },
];

export default function Datapath() {
  return (
    <figure className="datapath" id="datapath">
      <figcaption>
        <h3>From instruction to pin</h3>
        <p>An instruction fetched in cycle t reaches the commit stage in cycle t + 3. Queued pin changes and packet starts use their own deadlines.</p>
      </figcaption>
      <p className="datapath-hint">Scroll the diagram to follow the signal paths.</p>
      <div className="datapath-scroll" tabIndex={0} role="region" aria-label="Scrollable execution and output datapath">
        <svg viewBox="0 0 1040 446" role="img" aria-labelledby="datapath-title datapath-desc">
          <title id="datapath-title">Escapement execution and output datapath</title>
          <desc id="datapath-desc">
            The slot owner fetches its instruction in cycle t. The pipeline latches it at t plus one,
            decodes it and reads operands at t plus two. A valid instruction commits at the end of
            cycle t plus three. The core writes back
            context state and can load or store data tape words. The FIFO can make an event instruction wait.
            Admission checks the deadline, queue order and ownership rules before adding the event.
            The shared tick counter tells retirement when to apply a DRIVE to the pin banks or retire
            a LINE event to start transmission in the line unit. SEND is the instruction that queues it.
            The line unit exchanges packet words with the data tape and emits the packet on the pins.
          </desc>
          <defs>
            <marker id="datapath-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0 0L8 4L0 8Z" className="datapath-arrow" />
            </marker>
          </defs>
          {PATHS.map(({ d, label, x, y, both, time }) => (
            <g key={d}>
              <path d={d} className={time ? "datapath-path datapath-time" : "datapath-path"}
                markerEnd="url(#datapath-arrow)" markerStart={both ? "url(#datapath-arrow)" : undefined} />
              {label && <text x={x} y={y} className="datapath-label">{label}</text>}
            </g>
          ))}
          <circle className="datapath-arrow" cx="94" cy="151" r="2.8" />
          {BLOCKS.map(({ x, y, w, h, tick, title, lines, memory }) => (
            <g key={title}>
              {tick && <text x={x + w / 2} y={y - 11} className="datapath-tick">{tick}</text>}
              <rect x={x} y={y} width={w} height={h} className={memory ? "datapath-block datapath-memory" : "datapath-block"} />
              <text x={x + w / 2} y={y + 24} className="datapath-block-title">{title}</text>
              {lines.map((line, i) => (
                <text key={line} x={x + w / 2} y={y + 42 + i * 15} className="datapath-text">{line}</text>
              ))}
            </g>
          ))}
        </svg>
      </div>
      <div className="datapath-key">
        <span><i />Signal path</span>
        <span><i className="datapath-time" />Tick comparison</span>
        <span><i className="datapath-memory" />SRAM</span>
      </div>
    </figure>
  );
}
