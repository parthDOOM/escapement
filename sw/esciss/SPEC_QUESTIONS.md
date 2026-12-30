# The simulator: questions about the specification

What the [specification](../../docs/11-SEMANTICS.md) left open when the simulator was drafted from it, and what the
simulator does. The simulator and the RTL were drafted in separate AI sessions that could not read each other's code,
under the authors' supervision and review ([how AI was used](../../docs/29-AI-USE.md)). The specification has since
been made to say most of it, in the section named. The RTL's [list](../../src/ESC_CORE_SPEC_QUESTIONS.md) was written
separately. Where a program can tell the difference, the two must choose alike, and lockstep compares them.

[`machine.py`](machine.py) marks the places as `SPEC-Q n`, so the numbers are kept. 4, 6, 10 and 19 were about an
instruction that version 4 no longer has.

## A program or a host can see these

| | Question | The simulator | Stated in |
| --- | --- | --- | --- |
| 1 | An instruction in flight when its context stops running | Discarded if the context is not RUNNING in its commit cycle, or if the host stops the context at that edge | §3, §9 |
| 3 | What still happens at a stop edge | No commit, no retirement and no fault. A mailbox push, a pop or an IRQ clear from the host at that edge still takes effect. The pins are released and keep their level bits | §9 |
| 5 | Z after a shift by 0 | Set from the unchanged value, with C = 0 | §7.1 |
| 7 | WAITP with a value bit outside its mask | Can never match, so it ends by its timeout | §7.3 |
| 8 | SAMPLE of a pin the context does not own | Allowed: only driving needs ownership | §6.2 |
| 9 | The host and the program at a mailbox in one cycle | The host's push or pop is judged on the state during the cycle. The mailboxes of halted and faulted contexts stay open to the host. The Python interface takes one push and one pop per context and edge and raises an error at a second | §10.2 |
| 11 | Which instructions may complete at the last program address | HALT, JMP, RET and a branch that is taken. Whatever would go on to the next address faults with PC_RANGE and has no effect: a DJNZ does not count down. CALL faults because its return address would not exist. An event that would fail admission reports that fault instead, and a WAIT is allowed | §7 |
| 13 | An IRQ while one is pending | The new code replaces the old one | §7.2 |
| 14 | RXREADY and TXREADY | Z = 1 means *not* ready: the receive mailbox is empty, or the transmit mailbox full | §7.5 |
| 15 | The host's IRQ clear against an IRQ at the same edge | An IRQ that completes wins, one that faults sets nothing. The clear and a fault leave the code as it is | §10.2 |
| 20 | The record of a faulting commit | Holds the word fetched and the state before it, since a fault changes nothing | §3, §10 |

## Unreachable, or about the harness

| | Question | The simulator |
| --- | --- | --- |
| 2, 16 | LATE_HEAD, a queue head past its deadline | Cannot happen (property P2). It is modelled as §8 describes, and tests reach it by planting a stale entry (`test_late_head_*`). If the host stops the late context at the same edge, the stop wins and nothing is recorded, where the RTL would record it |
| 12 | The input synchronisers before a start | One cycle before the start is modelled, with the pins released. No instruction can see it: the first input a program can read is from cycle 1 |
| 17 | Tick width | `now` and every comparison are modulo 2³². The `t` of a trace record is not, so the two differ after 2³² cycles |
| 18 | `stop_when_idle` | Stops when no context runs, every queue is empty, and the capture and line units have nothing left to do. The bus monitor is not asked. A record ends there, so a reader of the waveform has to extend the last level |
