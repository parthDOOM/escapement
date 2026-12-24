# FPGA full-speed USB transaction bench

20 December 2026. Tang Primer 25K Dock and Pico W, with a cut USB-A cable
connected to the Windows host. The target was the v3.4.1 release FPGA
build from `ce3139c91be4ebdc3aeb69cd4860f979d6cf6cb1`.
The bitstream SHA-256 was
`1d004ab3d8f48038d9c83f039437f7dde7359bb446638f64425882e21ce0e21f`.
It was loaded into FPGA SRAM. The Pico configured the target clock for
48 MHz from its 144 MHz system clock. Consecutive host frame markers
were 48,000 or 48,001 target ticks apart.

The data pair used J6 top column 6 (D+) and column 5 (D−), each through
27 Ω to the cable. Pico GP9 switched the 1.5 kΩ pull-up on the cable side
of D+. The test cable shared ground with the Pico. Its VBUS was isolated.

| Check | Result |
| --- | --- |
| Passive digital capture | Nine complete 12 Mb/s SOF packets with valid CRC5. The 256-record buffer filled during the tenth packet. [Capture](passive-sof.json) |
| ACK enabled | The FPGA received a valid address-zero, endpoint-zero SETUP and the DATA0 payload `80 06 00 01 00 00 40 00` (GET_DESCRIPTOR, device, 64-byte request). The host advanced to a valid IN for address zero, endpoint zero. |
| ACK suppressed | The same SETUP and CRC16-valid DATA0 arrived. The next non-SOF packet was another SETUP for address zero, endpoint zero. |
| Target checks | Both active probes halted with zero faults and zero tripwires. Both image certificates returned CHECKED. |

The active probe validates the request and schedules a single ACK. It then
records the next non-SOF packet in tape word 0x30 and its receiver status
in word 0x34. The control replaces the single `SEND r2` with `NOP` in
[the same probe](setup-ack.asm). [Selected raw words and certificates](transactions.json)

The host's advance to IN is the evidence that it received the ACK. The four-phase simulator
replay measured 21 ticks to the ACK and rejected wrong PID and bad CRC16 controls. This run did
not measure ACK turnaround or analogue edge quality (the captures below give the turnaround).
The probe sends no descriptor payload. The later runs below extend that initial transaction.

## Descriptor and address assignment

Three further probes ran on the same bitstream and fixture. The first probe
sent an eight-byte DATA1 packet and received Windows's ACK. The next returned
an 18-byte device descriptor declaring a 64-byte endpoint-zero maximum.
Windows ACKed it and sent OUT/DATA1 for its status stage. The FPGA's line
status showed a completed ACK transmit.

The address probe additionally received SET_ADDRESS(28), sent its zero-length
DATA1 status packet and received Windows's ACK. It then received a SETUP with
valid CRC5 at address 28. That addressed transaction was the end of the probe.

The eight-byte and 18-byte descriptor probes each passed 48 model cases across
four slot phases, six gaps and two frame-marker placements. The address probe
passed 36 cases across three addresses, four phases and three gaps. The
descriptor response started at 26 ticks in the model, the 6.5-bit limit.
The bench recorded the host's handshakes. Connector turnaround and analogue
signal quality remain unmeasured. All three probes had CHECKED certificate
verdicts and zero hardware faults or tripwires.

[Address probe source](descriptor-address.asm) · [Raw reads and certificates](descriptor-address.json)

## Windows HID enumeration

The endpoint-zero firmware returned the device, configuration, string and HID
report descriptors after address assignment and accepted configuration 1.
Windows listed `USB\VID_1209&PID_0001` as an **OK USB Input Device** and
`HID\VID_1209&PID_0001` as an **OK HID Keyboard Device**. The same firmware
passed 24 host-model enumeration cases across two addresses, four slot phases
and three packet gaps.

The Pico exhausted RAM while formatting the full tape readback after that
enumeration run. Windows device status was captured independently.

## Interrupt report attempt

The FPGA completed configuration 1 and verified the host ACK of the
one-byte HID SET_REPORT LED transfer's status stage. The harness then
queued an X press and release. The target continued to receive SOF packets.
It recorded no valid endpoint-1 IN token, no report transmit and no report
ACK during the test window. Windows recorded no key event. The target ended
with zero faults and zero tripwires.

The report probe passed 48 model cases including keyboard enumeration,
the LED request, a press and release, and retransmission after a lost ACK.
The hardware result leaves open whether Windows sent interrupt tokens
that the FPGA missed, or whether Windows never issued those tokens.
Built-in capture on this run did not observe both sides of that distinction.
Connector turnaround and analogue measurements remain open.

[Report probe source](hid-report-probe.asm) · [Hardware status and tape](hid-report-attempt.json)

## Pico digital capture and successful key report

A passive Pico PIO sampler used GP19 for D+ and GP18 for D− on the cable
side of the resistors. The rest of the fixture used the three USB
connections already on the bench. At 24 MS/s the independent traces
decoded Windows issuing valid IN tokens to address 64, endpoint 1. After
the LED control transfer, the FPGA answered idle polls with NAK. Two
captured NAK transactions began 14 Pico samples after the token ended.

On that run Windows registered the device as an OK HID Keyboard Device.
The test window received exactly one X down and one X up. The FPGA
recorded two host ACKs for the endpoint-1 reports, zero faults and zero
tripwires. The report trial sent the 8-byte press report
`00 00 1b 00 00 00 00 00` and the all-zero release. The Pico capture
verified host polling and the idle NAKs. Windows events and FPGA
telemetry supplied the report acceptance evidence for this run.

The idle-NAK probe passed 48 model runs with idle polls, press and release,
and a missed-ACK retransmission control. Its certificate verdict was
CHECKED. A subsequent wire-capture attempt reached the HID report
descriptor without an LED request, and this revision's idle endpoint
activation still depended on the LED path. That attempt did not deliver
a key. A further attempt with that probe ended when Windows did not list
the keyboard within the harness's 11-second window, so no key was sent.
The bench demonstrates the successful host session and records the
initialization dependency. The next section covers the revised probe.

[Successful probe](hid-report-idle-nak.asm) · [Windows and FPGA result](hid-report-pass.json) ·
[Pico traces](pico-wire-trace.json)

## Report descriptor waveform

A separate 48 MS/s Pico capture recorded one complete GET_DESCRIPTOR transaction for the 63-byte
HID report descriptor. It decoded the SETUP/DATA0/ACK sequence, the IN/DATA1/host ACK sequence,
and the OUT status stage. The FPGA's SETUP ACK began 22 samples after the host packet ended. The
DATA1 reply and the final ACK each began 27 samples after the corresponding host packet ended.
In bit times at 12 Mb/s, the SETUP ACK came at 5.5 and the other two at 6.75, and the two idle
NAKs of the 24 MS/s capture above at 7.0. The limit is 6.5, so four of these five replies are up
to half a bit past it. The model's latest reply is at 26 ticks, 6.5 bit times exactly, so there
was no margin for the wire. Windows accepted every reply. These are digital samples at
approximately 20.83 ns per sample. They quantify the observed turnaround at the probe point with
sample-level uncertainty. Analogue edge rates and voltage remain unmeasured.

Correction, 24 December: 6.5 is the limit for a device with a socket. This bench's cable is wired straight
to the board, and for that USB 2.0 (7.1.18.1) allows up to 7.5 at the plug, so none of these replies is past
the limit that applies to it.

## Endpoint activation without the LED request

The revised probe enables endpoint-1 NAK replies after the LED transfer or
after Windows fetches the HID report descriptor, whichever comes first. It
also answers a string-descriptor request that arrives after the interrupt
endpoint is active. It passed 96 model runs across two addresses, four slot
phases and three gaps, each with and without a lost ACK and with and without
the LED request. Its certificate verdict was CHECKED.

CHECKED here means that no pin event is late. The certificates mark the
replies MAY DROP, in this probe and in the others of this record: that a reply is
always started in time was tested with the model, not proved.

The Dock was power-cycled before these runs, and the same bitstream was
loaded into SRAM again. Six consecutive runs on the same fixture each
passed. In every run Windows listed the OK HID Keyboard Device and received
one X down and one X up. The FPGA recorded both endpoint-1 reports as
acknowledged, with zero faults and zero tripwires.

Windows sent the LED request in all six runs. The path without it is
covered by the model runs only. No hardware run in this session observed it.

[Revised probe](hid-report-resume.asm) · [Six runs, certificate and Windows results](hid-report-resume-runs.json)
