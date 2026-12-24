# Timed contracts, generated firmware and checked admission

A contract states one operation as rules on the wire: what the peer may do and what the chip must do in return. A compiler writes firmware for it, or explains why no program in its template can meet it. An oracle runs that firmware, or any other, against a hostile peer inside the contract's envelope and judges only the pins. An admission certificate, checked by a small kernel, lets a host refuse an image before loading it. Packages built from different contracts run side by side, and one of them can be replaced while the other runs. Every result below comes from the instruction-set simulator (ISS) unless it says otherwise. The connector measurements and the live reload ran on the FPGA bench on 22 December 2026 ([On the FPGA bench](#on-the-fpga-bench)); [what remains](#what-remains) is listed last.

The work starts from the measured I²C reference, whose wire captures, decoded-image bounds and witness replays are in [fpga/tangprimer25k/I2C-REFERENCE.md](../fpga/tangprimer25k/I2C-REFERENCE.md). That reference stays the evidence for the hand-written controller; this chapter adds a second implementation and the tools that judge both.

## Contracts

A contract is a YAML file in [contracts/](../contracts/). Each rule has one bound (`min` or `max`), a time with its unit, the source of the number and, where it matters, the modelling assumption behind it. The loader ([sw/esccontract/__init__.py](../sw/esccontract/__init__.py)) converts every time to core ticks with exact rational arithmetic and rounds toward the safe side: a minimum up, a maximum down. A time without a unit, a rule with both bounds, a rule without a source and a rule or section whose name no check reads are refused.

| Contract | Clock | What it describes | Sources |
| --- | --- | --- | --- |
| [i2c-measured-50mhz](../contracts/i2c-measured-50mhz.yaml) | 50 MHz | the measured-target I²C register transaction of 13 December | the probe's measured window (T_LOW_M 88, T_HI_M 30, T_DAT_M 12, T_PER_M 125 ticks) and UM10204 Fast-mode limits for START, STOP and bus-free times |
| [i2c-fast-25mhz](../contracts/i2c-fast-25mhz.yaml) | 25 MHz | the same transaction against the specification alone | UM10204 rev. 7.0, Table 11, Fast-mode |
| [i2c-fmplus-50mhz](../contracts/i2c-fmplus-50mhz.yaml) | 50 MHz | Fast-mode Plus limits, plus a 1 MHz bit-rate requirement | UM10204 rev. 7.0, Table 11, Fast-mode Plus |
| [spi-read-mode0-50mhz](../contracts/spi-read-mode0-50mhz.yaml), [mode 3](../contracts/spi-read-mode3-50mhz.yaml) | 50 MHz | a 25xx-style serial-memory READ frame on bank B | `firmware/spi_target.asm`'s own stated limits, and this contract's choice of 400 kHz |

`python -m esccontract rules CONTRACT` prints a contract as the table of requirements the plan asked for, one row per rule with its bound in ticks, source, assumption and how it is checked. Rules under `analog` (the rise time) are carried, not checked: the digital oracle has ideal pull-ups, and connector timing is measured separately.

The 25 MHz Fast-mode contract is the second profile of the reference. Its numbers come from the specification rather than from a measured part, so a pass against it says more than the measured profile alone: the hand-written controller, built with `I2C_KHZ 400` at 25 MHz, meets it under the same 740 oracle runs as the generated one.

## The oracle

[sw/esccontract/oracle.py](../sw/esccontract/oracle.py) runs an image on the ISS against a closed-loop open-drain peer and records three pin channels (the controller's drive, the peer's drive and the resolved level), the host mailbox and the IRQ. It never reads the program. For every SCL clock the peer makes three independent choices inside the contract's `peer` rules. It chooses how
long it holds SCL low after the controller releases it, when its own bit becomes valid after the SCL fall
(until then it drives the opposite value, the worst it may do), and when it lets go of SDA after its last
bit. The judge then checks every `controller` rule on the recorded channels: low and high times, the bit period, data hold and set-up, the START, repeated-START and STOP timings, the bus-free time, the wire transcript, the mailbox reply and its timing, and, for a stuck clock, the IRQ and the release of both lines within their bounds. A hold between the served bound and the stuck bound is refused as a test input, because the contract says nothing about it.

Cross-checked against the reference's own controls, the oracle rejects three of the four broken images that `i2c_witness_bundle.py` plants: a missing repeated START, an ACK instead of the final NACK, and a recovery that keeps SDA driven. It accepts the fourth, a read sample one tick early, and that is the right answer at contract level: the earlier sample still falls inside the window in which the target's bit is valid. The decoded-image check in I2C-REFERENCE.md is what pins the exact sample tick; the contract allows any tick in the window.

The SPI oracle ([sw/esccontract/spi_oracle.py](../sw/esccontract/spi_oracle.py)) is a time-driven controller that picks every SCK half-period, the CS lead, lag and idle times independently, at the minimum or above it. It judges MISO only: the bit sampled at each rising edge of the data phase, MISO's set-up before and hold after that edge, MISO idle outside the data phase, and idle again within `t_release` of CS rising. On bank B idle means high, because a split output pin cannot float; the contract says so.

## Compiling a contract

[sw/esccontract/i2c.py](../sw/esccontract/i2c.py) writes a controller that is built differently from `firmware/i2c_ctrl.asm`. Every byte is the same nine-clock routine, and every clock both drives SDA from the shift register and samples SDA with a SAMPLE event. Writing a byte loads it with a released ninth bit, so the target's ACK is sampled like any other bit; reading loads all ones, so SDA is released for the target and the released ninth bit is the final NACK. The ACK bits and the byte come out of `ish` by shifts, and no branch reads the bus: the program branches only on the command word, on the clock-wait timeouts and on loop counters. The compiler derives each timing parameter's lower bound from the contract and from the instruction
timing. The wire is high for at least H + 11 ticks after the SCL rise, for example, because the rise is
seen in a 4-tick slot after a 2-cycle synchroniser and the RDTIME follows 8 ticks later. It then tries
candidates in order of clock period, and escert must certify each one CHECKED.

It returns one of four verdicts. PASS is a CHECKED image, which the pipeline then validates. BOUND means no program in the template's space meets the contract, and the reason gives the lower bound the contract's limit falls below. REFUTED comes from validation: a legal peer choice breaks the candidate, and the witness replays (`python -m esccontract replay`). TIMEOUT means the candidate budget ran out before escert certified one; no contract here reached it.

Validation ([sw/esccontract/validate.py](../sw/esccontract/validate.py)) runs the image through escert, the structure check below and the oracle suites: the four command shapes at the envelope's edges and with a peer that answers at once, all 256 read values, the longest served hold on every clock, a stuck clock on every clock, the shortest stuck hold on every clock, and random back-to-back command pairs with independent choices per clock.

### Results for the I²C contracts

| Contract | Verdict | Words | Oracle runs | Worst reply after the host's write, every clock held its longest served time |
| --- | --- | ---: | ---: | --- |
| measured, 50 MHz | PASS | 144 | 740 | 241,305 ticks with the payload write; 195,109 without |
| Fast-mode, 25 MHz | PASS | 144 | 740 | 120,985 ticks; 97,829 |
| Fast-mode Plus, 1 MHz bit rate | BOUND | – | – | the template's shortest worst-case unstretched bit period is 65 ticks (1.3 µs); 1 µs is 50 |
| Fast-mode Plus, edited to 1.3 µs | PASS | 144 | 740 | 238,109 ticks; 192,525 |

Against the hand-written controller on the same stimulus, with a peer that does not stretch (ticks from the host's write):

| Command | Measured 50 MHz: generated / hand-written | Fast-mode 25 MHz: generated / hand-written |
| --- | --- | --- |
| payload write, then read | 6,680 / 6,900 | 3,860 / 3,800 |
| read only | 5,412 / 5,628 | 3,132 / 3,092 |
| payload write only | 4,016 / 4,084 | 2,336 / 2,280 |
| set register only | 2,748 / 2,812 | 1,608 / 1,572 |

The generated controller is 144 words to the hand-written 149. It is about 3 % faster at 50 MHz, where the measured profile's long low time lets the schedule absorb its sampling on every clock, and about 1.5 % slower at 25 MHz, where every clock carries a SAMPLE that write clocks in the hand-written controller do not.

### Two edits to one contract, and a peer that matters

The Fast-mode Plus contract asks for a 1 µs bit period. The compiler refuses it before writing any code. With the contract's low time and the target's
0.45 µs data-valid time, the low phase is at least 25 ticks. H is at least 21, so that the SAMPLE and the SCL
fall are admitted after the RDTIME. The high phase adds up to 19 ticks for the wait slots, the synchroniser
and the 8 ticks from the wait to RDTIME. That is 65 ticks, against 50 allowed. Edited to 1.3 µs (65 ticks) the same contract compiles and passes 740 oracle runs. The bound is the firmware's, not the chip's: a dedicated line engine would not pay the instruction latency, and this is the measured limit that the plan's RTL-backend follow-on would start from.

A Fast-mode target on Fast-mode Plus timing (data valid up to 0.9 µs after the SCL fall, with a 0.5 µs minimum low time) shows why the peer model is part of the contract. The compiler lengthens the low phase so that the resolved rise comes after the target's bit, and the result passes. Compiled with `--ignore-peer`, an ablation that schedules from the controller rules alone, the image is still certified CHECKED by escert, which cannot see the peer, and it passes every test with a target that answers at once: eight of eight commands. The oracle's envelope-edge peer refutes it on its first run, at the first ACK clock, and the witness replays from its file. A fixed-delay test would have accepted this image.

### The structure check and the bounds

The bound column comes from one run per command shape, arrival phase and ACK pattern in which every clock is held for the longest served time. [sw/esccontract/structure.py](../sw/esccontract/structure.py) reads the decoded words and checks the conditions under which that run bounds every peer in the envelope: every WAITP is the release, WAITT, timeout and wait sequence with one timeout and one recovery block, entered only in that order; after a wait match or a POP the timer is set from a register read by RDTIME before anything uses it; and every branch tests either a wait or the command register, which only POP writes. Then a later match at one wait moves everything after it by the same multiple of four ticks, the argument I2C-REFERENCE.md makes for the hand-written controller. The generated controller passes; the hand-written one does not, because it branches on the target's ACK, which is why its bounds come from enumerating the 24 ACK paths instead.

## The SPI target

[sw/esccontract/spi.py](../sw/esccontract/spi.py) compiles the serial-memory READ frame for modes 0 and 3. The generated target samples MOSI at each rising edge and changes MISO at each falling edge, as the modes define, while `firmware/spi_target.asm` puts the next MISO bit out just after each rising edge so that one image serves both modes. The generated mode-0 build fails a mode-3 controller, as it should; the mode-3 build also serves mode 0, because its opening wait for SCK low is already satisfied when a mode-0 controller lowers CS.

The compiler's bound comes from the template's instruction counts. After the sixteenth rising edge the
target reads the address and loads the tape word and the shift register (64 ticks) before it waits for SCK
low. An edge can be matched up to 29 ticks late, when a wait's timeout lands just before it. The first
data bit then needs 22 ticks to reach the pin and the contract's 5 ticks of set-up. The shortest period is therefore 120 ticks (416 kHz at 50 MHz). At exactly that period both modes pass 107 oracle runs; at 118 ticks the compiler refuses. The oracle caught three mistakes in that arithmetic while the template was written: an extra JMP on the matched path, the timeout's blind window, and then that window counted four ticks short. Each was a REFUTED verdict with a replayable witness before it was a fix.

| | Generated, mode 0 | Generated, mode 3 | `spi_target.asm` |
| --- | ---: | ---: | ---: |
| Words | 105 | 115 | 211 (READ and WRITE) |
| Shortest SCK period passing the oracle | 120 ticks (416 kHz) | 120 ticks | 60 ticks (833 kHz), its stated limit |
| Oracle runs at the contract's 400 kHz (every frame kind 11 times, all 256 start addresses in 16 runs, 40 random sequences) | 67 | 67 | 67 |

The hand-written target is twice as fast. It polls SCK and CS together with GETP every 12 ticks, while the template waits with WAITP and must leave the wait to look at CS; that is the next thing to change in the template.

## Admission certificates

[sw/escproof](../sw/escproof/) makes the timing property of an image checkable at load by something
much smaller than escert. A certificate gives, for every reachable program counter, an abstract
state for each depth of the FIFO at the instruction's first commit attempt: the possible return
addresses, the timer's lead as an interval, which registers hold times and their offsets, and the
FIFO entries still pending with their deadlines' offsets and, where exact, their distance from the
timer. The kernel ([kernel.py](../sw/escproof/kernel.py), 333 lines) accepts when the entry state is
covered, every successor of every listed state is covered by that successor's listed state, and
every event admission meets the rules of [11-SEMANTICS §6.2](11-SEMANTICS.md): a deadline at least
one tick after the commit and less than 2^31 ahead, later than the newest pending entry, and a pin
the context owns. A full FIFO is modelled as the stall the ISA makes it; the head entry's exact
distance from the timer, which does not move during the wait, places the lead after it in a
four-tick window.

The RX mailbox is followed where a program checks it. A state may say that the previous instruction
was RXREADY (so Z = 0 means a word is waiting) and that a word is waiting. The second holds on the
edge taken with Z = 0 and until the context's own POP, since the host only pushes and a restart is a
new entry. With it, that POP commits at its first attempt. The kernel follows Z only straight after
RXREADY.

The kernel does not search; the producer that finds the states
([produce.py](../sw/escproof/produce.py)) is not trusted.

The certificate binds the image's words, its configuration (contexts, entry points, pages, pin ownership and drive modes), its initial tape and the declared clock through one SHA-256 over a canonical encoding. Admission recomputes the binding from the image being loaded and compares the declared clock with the board's. In the tests a changed instruction bit, a wrong clock, a moved entry point, a changed page, a changed tape word, a certificate for another image, a missing certificate, a tightened (non-inductive) state, a missing state and four malformed states are all refused, before and after the certificate is serialised and read back. A program with a late deadline and one that drives a pin it does not own cannot get a certificate. `load_checked` admits, then loads with read-back of the program words (READ_IMEM) and the tape (READ_TAPE); a refusal writes nothing, and a link that corrupts one word on the way back is caught. The configuration has no read command and the host cannot measure the clock: both are trusted, and the certificate lists them, together with the ISS decoder and the kernel's timing rules.

The kernel's soundness is tested, not proved. Four checks stand for it:

- **The library.** Of the 108 programs in `firmware/` the kernel accepts 39, both I²C controllers among them, and none that escert does not certify CHECKED.
- **States.** Each accepted program runs on the ISS with input pins that change at random or stay quiet and with dense or sparse mailbox traffic, and every first commit attempt, on every context, must lie inside its certified state. All 2,162,220 attempts of the 39 do ([the runs](../contracts/results/2026-12-23/soundness-library.txt), `contracts/results/kernel_soundness.py`). The same holds for about 2,600 attempts of each I²C controller against the contract's peer, a stuck-clock recovery included; that check found a modelling error while it was written (the link register is 0 at start, not unknown).
- **Random programs.** The kernel is given random small programs and asked about each: 1,116 it admitted ran without a fault. This check, new on 23 December, found the first kernel unsound: a wait on a full FIFO merged the states of different depths, and it admitted programs that faulted. A certificate now keeps one state for each depth.
- **Planted errors.** A certified lead narrowed by one tick is caught, and so are two kernels with a wrong mailbox rule (a word still waiting after the POP; a word assumed after any JZ).

It refuses 69. 47 need a relation it does not keep, between a register and the timer or between a new event and the FIFO's newest entry, where escert keeps relational zones and per-loop-count states, or a POP the mailbox check does not reach straight before. 22 use what it leaves out: ten pair or span, eight use the line unit, three the capture unit and one the monitor.  Both generated SPI targets are accepted.

## Packages and a live reload

A package ([packages/](../packages/)) names a contract, the context and page it gets, and, if it may be replaced while others run, the label of its idle wait. [sw/eschost/packages.py](../sw/eschost/packages.py) compiles each package, places it in its page and checks the deployment as it will run: escert certifies every context, the admission kernel accepts the whole image, and `plan_reload` accepts replacing each reloadable package by itself, which checks shared pages, pins that read back, the tape, the capture unit, the line unit and the monitor. Two packages asking for one page or one context are refused.

`live_reload` replaces one package as a host does: `plan_reload` first; then the package must be at its idle wait with an empty FIFO, read through READ_DBG selects 7 and 10; then CTX_STOP, a second read of the PC, the differing words page by page, and CTX_START. The package restarts with its registers, FIFO and mailboxes reset and the tape kept. State transfer between versions is not attempted.

The experiment ([sw/eschost/reload_experiment.py](../sw/eschost/reload_experiment.py)) runs the generated I²C controller on context 0 (bank A, page 0) against the I²C oracle's peer, and the generated SPI target on context 1 (bank B, page 1) against the SPI oracle's controller. The SPI controller switches between mode-0 and mode-3 segments, and the host replaces the SPI package with the matching build in the gap before each segment: four reloads of 79 words at four different tick phases. The same I²C stimulus and the same SPI waveform run a second time with no reload. Over six seeds (24 reloads) the I²C pin channels (1,378 to 1,683 transitions per run) and its twelve replies are identical with and without the reloads, both runs pass the I²C oracle, every SPI segment passes in the mode served at the time, and without the reloads the mode-3 segments fail, so the reloads did take effect.

Four kinds of update are refused. `plan_reload` refuses one whose words land in the I²C package's page and one
that changes the pin configuration. One asked for while an SPI frame is in progress is refused because the
context is not at its idle wait. When the frame begins between the check and the stop, the context is
found stopped outside its idle wait, left stopped and reported, and the I²C service still passes its
oracle.

This shows two separate packages working together. It does not show a package written from the contract and the harness alone, which has not been tried.

## On the RTL and the release netlist

The generated images also run on the RTL. [test/cosim/test_contract_rtl.py](../test/cosim/test_contract_rtl.py) compiles each passing contract and runs every case twice: on the ISS through the oracle, and on the RTL core with a fresh copy of the same closed-loop peer or SPI controller, which answers what the RTL drives. The recorded pin channels, the mailbox replies with their ticks, the IRQ and the fault flag must be equal, and the oracle must accept the RTL run. For each I²C contract the cases are the four command shapes with every byte acknowledged and with every byte refused, a served hold, the first timed-out hold, a stuck clock and two random back-to-back pairs; for each SPI build, every frame kind at the edge and with hostile times, and a run of eight addresses through the wrap. All 34 cases matched over about 470,000 cycles, with the ISA checker reporting nothing ([record](../contracts/results/2026-12-21/contract-rtl.json)). With `CONTRACT_RTL_SUITE=full` the same test replays every run of the oracle's suites from the generators the validator itself uses (`suite_cases`, `bound_cases` and `spi_cases` in validate.py): the 740 runs of each I²C contract, the 32 latest-slot bound runs included, and the 67 of each SPI build. Split over 18 simulators, all 1,614 runs matched over 22.7 million cycles, and the oracle accepted every RTL run ([summary](../contracts/results/2026-12-21/contract-rtl-full.json)).

[test/test_contract_pins.py](../test/test_contract_pins.py) goes through the chip's pins: the image
is written and read back over the SPI host link, commands go through the SPI mailbox, and the
oracle's peer and controller sit on the I/O pins. For the measured I²C contract's controller, six
cases (three command shapes, a served hold, the first timed-out hold and a stuck clock) matched the
ISS from the first START: the controller, peer and resolved-bus transitions, the wire events, the
replies read over SPI, the IRQ word (0x1EE for both timeouts) and the IRQ pin's tick, with no proof
tripwire set. The mode-0 and mode-3 SPI targets on bank B ran every frame kind at the edge and with
hostile times, and the oracle accepted the MISO the pins presented. The SPI target's polling phase
depends on its start tick, which the host link sets only to within a frame, so this run is judged
rather than compared tick for tick; the core-level run compares it.

The same test passed on the RTL and on the v3.4.1 release netlist (SHA-256 `3901bdcd…0c1902b`, the
netlist of I2C-REFERENCE.md's routed-netlist replay) in a zero-delay gate simulation with the pinned
IHP cell models, and again on that netlist with the release's SDF delays at 50 MHz at the slow (1.08
V, 125 °C), typical (1.2 V, 25 °C) and fast (1.32 V, −40 °C) corners, each run's SDF messages
audited by test/sdf_audit.py (three known harmless kinds, none rejected)
([RTL](../contracts/results/2026-12-21/contract-pins-rtl.json), [zero
delay](../contracts/results/2026-12-21/contract-pins-netlist.json), [slow
corner](../contracts/results/2026-12-21/contract-pins-sdf-nom_slow_1p08V_125C.json), [typical
corner](../contracts/results/2026-12-21/contract-pins-sdf-nom_typ_1p20V_25C.json), [fast
corner](../contracts/results/2026-12-21/contract-pins-sdf-nom_fast_1p32V_m40C.json)).

[test/test_contract_pins_full.py](../test/test_contract_pins_full.py) runs the oracle's whole suites
through the pins in the same way, from the same generators as the RTL run above: the 740 runs of
each I²C contract (bounds included) and the 67 of each SPI build, 1,614 runs. A pair of back-to-back
commands is queued at once, so the second waits in the SPI mailbox while the first runs, and the
test checks that it arrived before the first STOP. Every I²C run must equal the ISS from the first
START, as in the directed cases; every SPI run is judged by the oracle.

All 1,614 runs passed on the same release netlist four times: in the zero-delay gate simulation, and
with the release's SDF delays at the slow, typical and fast corners, the 25 MHz contract at its own
40 ns clock and the rest at 50 MHz. That is 6,456 runs through the pins with none failed. The SDF
audit passed on all 96 SDF shards, with the same three harmless kinds and nothing rejected. At every
timing the runs gave the same counts: 76,135 pin transitions for the measured I²C contract and
78,541 for the 25 MHz one, and 2,041 and 1,841 MISO changes over the 431 frames of the mode-0 and
mode-3 SPI targets. Split into 110 shards on 23 simulators, the run took 13 hours on the laptop
([summary](../contracts/results/2026-12-21/contract-pins-full.json)).

The directed cases of both tests ran again on version 3.4.2: at the core and through the pins on the RTL
([CI](https://github.com/parthDOOM/escapement/actions/runs/51469330070)), and through the pins of its netlist (SHA-256
`465360ed06f5…`) without delays and with SDF timing at 50 MHz at the three corners, all passing. The full suites were not
repeated: nothing version 3.4.2 changed affects these images, which run the same, instruction for instruction, on both
versions' simulators.

## On the FPGA bench

On 22 December 2026 the contract work ran on the Tang Primer 25K bench, on the version 3.4.1
release bitstream, with a second Pico recording the wires
([the record](../fpga/results/2026-12-22-bench/RUNLOG.md), items 8 and 15–21). On 23 December `load_checked` and the
live reload passed again on version 3.4.2 ([the record](../fpga/results/2026-12-23-bench/RUNLOG.md), items 8 and
13). The rest was not repeated: nothing version 3.4.2 changed affects it.

- **The compiled I²C controller.** At 50 MHz, with the measured bench's target on context 1
  through two J6 bridges, it gave the hand-written controller's outcome in all three cases:
  late data and a stretched clock each read 0xA5 and ended with the controller's NACK, and a
  clock held past 100 µs timed out with IRQ 0x1EE and the bus left idle. On the wire SCL stayed
  high at least 640 ns, low 2,040 ns and a period of 2,700 ns, against the contract's 600,
  1,760 and 2,500. The outside witness could not establish one check of the bench *target*: its
  deliberately late answer lands exactly on Fast-mode's 900 ns limit with this controller, one
  tick later than with the hand-written one (on the ISS too), which a 20 ns sample cannot
  separate from 900.
- **The connector replay.** The six trials of [I2C-REFERENCE.md](../fpga/tangprimer25k/I2C-REFERENCE.md)
  ran: both guards held (complete at a hold of 4,920 ticks, timeout at 5,080), and on the real
  connector the boundary lies between 4,920 and 4,997 ticks, a little earlier than the ideal
  model's 5,000, most likely the SCL rise through the pull-ups.
- **`load_checked` over the real host link.** The admission code ran unchanged on the laptop
  with every frame sent to the chip through the Pico W. It admitted `uart_tx` with its
  certificate (the image read back equal and ran to its halt), and refused four: no
  certificate, a certificate with the state at one PC removed, another image's certificate,
  and a board clock other than the certificate's. Each refusal sent no frame, and the chip still
  held the admitted image.
- **SPI targets on the wire.** The generated READ target, mode 0 and mode 3, answered eight
  READs at eight addresses with the tape's bytes, read by the Pico and off the wire, and moved
  MISO only at SCK's falling edges; each control with one MISO pulse inverted read wrong. The
  Pico's SCK runs at about 5 kHz, so this shows the behaviour, not the 416 kHz bound.
- **A live reload.** With the I²C pair running, the SPI context was replaced four times
  (CTX_STOP, WRITE_IMEM, CTX_START, 79 words, about 0.70 s each over the bit-banged link),
  switching between mode 0 and mode 3. Every I²C command before and after was served correctly
  inside the contract's minima, with the same spread of transaction lengths as a control run
  without reloads, and every SPI READ matched the tape at its address in the mode then loaded.

## Reproduce

From the repository root, with `sw/` on `PYTHONPATH`:

```sh
python -m esccontract compile contracts/i2c-measured-50mhz.yaml --out out/measured --compare
python -m esccontract compile contracts/i2c-fmplus-50mhz.yaml --out out/fmplus                 # BOUND
python -m esccontract compile contracts/i2c-fmplus-50mhz.yaml --out out/fmplus-1300 --edit "controller.t_period_max=1300 ns"
python -m esccontract replay contracts/... --image IMAGE.json --witness out/.../witness.json
python -m escproof certify IMAGE.json --clock 50000000 --out cert.json
python -m escproof admit IMAGE.json cert.json --clock 50000000
python -m escproof corpus
python -m eschost.reload_experiment --seeds 6 --out reload.json
make contract-rtl                     # the generated images on the RTL, then through the chip pins
# every run of the suites on the RTL, in shards: from test/cosim, for k in 0..n-1,
#   CONTRACT_RTL=<name> CONTRACT_RTL_SUITE=full CONTRACT_RTL_SHARD=k/n make COCOTB_TEST_MODULES=test_contract_rtl SIM_BUILD=<own dir>
# on a netlist: from test/, CLK_NS=20 make GATES=yes [SDF=<final/sdf/<corner>/*.sdf>] COCOTB_TEST_MODULES=test_contract_pins
# every suite run through the pins, one contract per run, in shards (CLK_NS=40 for the 25 MHz contract):
#   CONTRACT_PINS_FULL=<name> CONTRACT_PINS_SHARD=k/n CLK_NS=20 make GATES=yes ... COCOTB_TEST_MODULES=test_contract_pins_full
```

`make contracts` runs all of it into `contracts/results/` in about 16 minutes; the results of 21 December are in [contracts/results/2026-12-21](../contracts/results/2026-12-21/). The admission corpus was run again on 22 December, after the kernel learned to follow the RX mailbox: [admission-corpus.json](../contracts/results/2026-12-22/admission-corpus.json) (26 of 92 accepted, none without escert's CHECKED), and again with held-out round 2's sixteen programs in `firmware/`: [admission-corpus-round2.json](../contracts/results/2026-12-22/admission-corpus-round2.json) (33 of 108 accepted, none without CHECKED). The CI smoke tests are `sw/tests/test_esccontract.py`, `test_escproof.py` and `test_packages.py` (37 tests, under half a minute with six workers), which `make sw-test` runs. CI's test workflow also runs `make contract-rtl` on every push: the 34 directed cases at the core and the ten through the chip pins, on the RTL.

## What remains

- **At the bench.** A reload in the middle of an I²C transaction (the bench's reloads land between transactions; a host frame takes milliseconds and a transaction 139 µs); SPI at its rated clock, which needs a faster controller than the Pico's bit-banged SPI; SPI's release timing, which needs CS recorded on a third channel; and the SCL rise at the connector, which a logic recorder cannot see.
- **A machine-checked kernel.** The kernel's soundness is argued in its text and tested against the ISS, not proved; a proof in a proof assistant over the ISA's semantics is the next step for D.
- **Breadth.** The kernel accepts 39 of 108 programs; relations between registers, the timer and the FIFO's entries would widen it further. The SPI template polls slower than the hand-written target.
- **A package from the contract alone.** An SPI package written from the contract and the harness, and a review that starts from the contracts, the source and the bundles.
