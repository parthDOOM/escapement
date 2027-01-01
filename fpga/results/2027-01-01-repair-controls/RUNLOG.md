# Refusing a handover, 1 January 2027

The [ESP32 bench](../../esp32/README.md) ran the repair on the FPGA with a Pico W as host.
The ESP32 identified itself as `escbench 5`. The host used [run.py](../../esp32/run.py)
with SHA-256 `08cc6f68a51fde799be168bfe43dade79c01abe92ac7b3604df356989035bfd2`.
The FPGA was already configured. These runs did not read back its bitstream.

## Normal repair

From `fpga/esp32`, `python run.py repair` checked the wires first. The old program alone
had errors in 51 of 2,608 transfers. With the old program driving and the corrected one
silent, 49 of 2,461 had errors. The corrected program alone had none in 8,951.

The corrected copy then drove while the Pico trapped the fault in the silent copy,
replaced it and handed it the pins. All 21,964 transfers succeeded, including 2,747
current-address reads. The final bus read, the ESP32's expected bytes and the Pico's
read of the chip's tape agreed on all 256 bytes. Fault and tripwire registers were clear.
See the [transcript](repair.txt) and [complete board replies](repair.jsonl).

## Two deliberate failures

The [control transcript](controls.txt) shows the commands. Long lines are shortened on
the console. The [board replies](controls.jsonl) retain the complete memory and status
records. The two lines marked `WRONG` are the failed readiness and memory checks in the
first control.

1. During the repair itself, after `s.first()`, start the ESP32 with `i2c 10 31 60 4`
   and ask for status after a 50 ms wait. It reported `ready=0` and zero transfers.
   The only further Pico calls in this step were `s.loose(False)` and `s.close()`.
   The ESP32 reported an interrupted fill, stopped, returned its counters and memory,
   and acknowledged `off`. Its final read differed from the intended contents in 80
   bytes. The incomplete fill must fail the repair.
2. Start another pair at 400 kHz. Trap the fault and write the fix. Count frames with
   opcode `0x25` at the Pico's host transfer function. After the first check in
   `s.swap()` and before the second, reload the old program in context 0 and wait
   60 ms. The first read showed agreement, the next showed disagreement, and the Pico
   issued **zero swap frames**. Context 1 kept driving. The ESP32 completed 7,576 more
   transfers without error between the two status samples around a three-second wait.
   Trap and fix the silent copy again. This time one swap frame went out and context 0
   drove. Across this whole second control 18,587 transfers succeeded, including the
   7,576 above. The final memory agreed and the chip reported no fault or tripwire.

The second check narrows the window for a disagreement. A change after that read and
before the command can still escape it. The frame count comes from the host.

## Earlier attempts

Two attempts failed to induce the first condition. The ESP32 had finished filling
memory by the time the host asked. The first attempt also skipped the trap required
before the patch and never established an in-step pair. On the third attempt the
10 kHz setup produced the intended refusal and exposed a separate host error. The
asynchronous `filled` event carried an `ok` field. Treating it as the reply to `off`
lost the final reports and raised `StopIteration`. The host now matches the command
name and checks both reports. The two runs above used that fix. The
[regression tests](../../../sw/tests/test_esp32_repair.py) exercise both serial
orderings and incomplete shutdowns.
