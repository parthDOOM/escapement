import type { MeasuredI2c as Measurement } from "./types";
import { REPO } from "./types";
import Sources from "../components/Sources";
import TableBox from "../components/TableBox";

const EVIDENCE = `${REPO}/blob/e906d180bbb248bb8094cb963f2c70e3abc1a3b8`;
const hexByte = (value: number) => `0x${value.toString(16).toUpperCase().padStart(2, "0")}`;

export default function MeasuredI2c({ result }: { result: Measurement }) {
  const path = `${EVIDENCE}/${result.files}`;
  return (
    <section id="measured-i2c">
      <div className="wrap">
        <div className="sec-head">
          <h2>An I²C target at the timing limits</h2>
          <p className="lede">One Escapement context runs the controller. A second acts as the target on the same
            FPGA, deliberately delaying its ACK and read data or holding SCL low. An independent
            logic analyser records the physical bus.
            <span className="run-dates">Measured on {new Date(result.date + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" })}; last repeated on version 3.4.1, 22 December 2026 (version 3.4.2 changed nothing that affects it).</span></p>
        </div>
        <div className="cols">
          <div className="prose">
            <p>The laptop uses the earlier SSD1306 address-probe measurements and the Fast-mode limits to
              set <code>i2c_ctrl</code>’s low, high and data-hold schedule. The certified image uses
              <strong> {result.low_ticks} / {result.high_ticks} / {result.hold_ticks} ticks</strong> at
              {" "}{result.clock_mhz} MHz.</p>
            <TableBox label="The measured cases" panel={false}>
              <table>
                <thead><tr><th scope="col">Target behaviour</th><th scope="col">Bench result</th></tr></thead>
                <tbody>
                  <tr><th scope="row">Late data</th><td>{result.late_lag_ns} ns maximum data-valid delay
                    against a 900 ns limit. Read <code>{hexByte(result.late_reply)}</code>.</td></tr>
                  <tr><th scope="row">Clock stretch</th><td>{result.stretch_setup_ns} ns minimum data
                    setup. Read <code>{hexByte(result.stretch_reply)}</code>.</td></tr>
                  <tr><th scope="row">Timeout</th><td>Stretch exceeded 100 µs. IRQ <code>{hexByte(result.timeout_irq)}</code>.
                    SCL and SDA returned idle.</td></tr>
                </tbody>
              </table>
            </TableBox>
            <p>Both reads completed after a repeated START and ended with a controller NACK. The wire
              measurements have one {result.sample_ns} ns analyser sample of uncertainty.</p>
            <p><Sources><a href={`${path}/RUNLOG.md`}>Bench record</a>
              <a href={`${path}/witness.json`}>Independent measurements</a>
              <a href={`${EVIDENCE}/fpga/tangprimer25k/README.md#measured-controller-and-a-target-at-the-timing-limits`}>Wiring and commands</a></Sources></p>
          </div>
          <figure className="panel photo">
            <img src="../img/i2c-measured-bench.jpg" width={1400} height={1050} loading="lazy"
              alt="The measured I²C bench with a Tang Primer 25K Dock, a Pico W and an SSD1306 display beside the breadboard wiring." />
            <figcaption>J6 jumpers join the top and bottom pins in column 4 for SCL and column 3 for SDA.
              The powered SSD1306 module supplies the pull-ups.</figcaption>
          </figure>
        </div>
      </div>
    </section>
  );
}
