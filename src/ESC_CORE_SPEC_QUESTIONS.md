# esc_core: questions about the specification

What had to be decided while the core was drafted from the [specification](../docs/11-SEMANTICS.md), and what the RTL
does. The core and the simulator were drafted in separate AI sessions that could not read each other's code, under the
authors' supervision and review ([how AI was used](../docs/29-AI-USE.md)).
Most of the answers are in the specification now, under the section named. The [simulator's
list](../sw/esciss/SPEC_QUESTIONS.md) was written separately. Numbers are kept because the code and the tests cite
them. Q2 and Q3 were about an instruction that version 4 no longer has, and Q14 about a testbench.

## A program or a host can see these

| | Question | The RTL | Stated in | Test in [`test_core.py`](../test/rtl_unit/test_core.py) |
| --- | --- | --- | --- | --- |
| Q5 | `start` and `stop` in one cycle | The start wins | §9 | `test_start_wins_over_stop` |
| Q7 | The instruction that would commit at a stop edge | Discarded: no record, no effect. The same at a start edge | §9 | `test_stop` |
| Q9 | Z after a shift by 0 | Set from the unchanged value, with C = 0 | §7.1 | `test_flags_shifts` |
| Q10 | An IRQ while one is pending, or while the host clears | A second IRQ overwrites the code. The clear leaves the code, so select 13 still shows it with bit 8 at 0. An IRQ that completes at the edge of a clear wins, and one that faults there sets nothing | §7.2, §10.2 | `test_irq_and_clear` |
| Q11 | The host and the program at a mailbox in one cycle | Full and empty are judged as they stand during the cycle, so a push into a full mailbox is lost even if a POP frees a place at that edge. At a start edge the mailboxes are emptied and the host's access is lost. Stops and faults leave them alone. `mbx_tx_data` is meaningful only while `mbx_tx_empty` is 0 | §9, §10.2 | `test_mailboxes` |
| Q12 | When `running` falls | At a stop. It stays 1 after every context has halted or faulted, and `now` goes on counting | §9 | `test_four_context_slots` |
| Q16 | Telemetry of an event at the last program address | One that finds the queue full waits, and counts in `wait_full`. One that would be admitted faults with PC_RANGE and changes no telemetry | §7, §7.4 | `test_fault_suppresses_same_edge` |
| Q17 | The order check when the queue's only entry retires at the same edge | The queue counts as empty, so there is nothing to be in order with | §6.2 | follows from `test_fifo_full_wait` |

## No port shows these

| | Question | The RTL |
| --- | --- | --- |
| Q6 | `now` at the stop edge | Keeps the value of that cycle. The simulator's is one higher |
| Q8 | Reset values the specification once left out | Those a start gives, as §9 now says |
| Q13 | `imem_addr` in a cycle that fetches nothing | The slot owner's address, with `imem_re` low |
| Q20 | `dbg_commit_ctx`, `pc`, `insn` and `outcome` while `dbg_commit_valid` is 0 | They hold the last commit |

## Unreachable

A queue head past its deadline faults its context with LATE_HEAD. Admission makes that impossible: each queued
deadline is ahead of the commit that queued it and of the entry before it, and the head is compared at every tick, so
it is always met at its own. [Property P2](../docs/04-VERIFICATION.md#never-late) proves it. The check is in the
silicon all the same, and these are its rules.

| | Question | The RTL | Stated in |
| --- | --- | --- | --- |
| Q1 | A context that faults this way with an instruction in flight | The instruction is discarded | §3 |
| Q4 | A late head at the edge of the same context's commit, or at an edge where another context faults | The commit becomes the fault, with no effect, and records its own cause if it has one. A commit's fault, or an invalid CONFIG's, is recorded before a late head, and the lowest-numbered context's late head before the others | §8 |
