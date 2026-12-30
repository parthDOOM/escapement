# esciss: the simulator

A cycle-by-cycle model in Python of the machine that [11-SEMANTICS](../../docs/11-SEMANTICS.md) defines. It was
drafted from that document and not from the RTL, in an AI session of its own under the authors' supervision and review
([how AI was used](../../docs/29-AI-USE.md)). The two share only the instruction encodings in `isa/isa.yaml`,
so that comparing them in [lockstep](../../docs/04-VERIFICATION.md#two-implementations-of-one-specification) means
something. Everything else in `sw/` that needs to know what a program does runs it here: the bus models' tests,
`escert`'s searches, the tape tools, the bench's predictions and the site's playground.

From `sw/`:

```python
from escasm import assemble_file
from esciss import Machine

m = Machine(assemble_file("../firmware/uart_tx.asm"))
m.run(20000)                    # stops early once nothing is left to do
m.commits                       # [{"t", "ctx", "pc", "insn", "outcome", "post": {r0..r5, sh, lc, tmr, z, c, pc}}]
m.pins                          # [{"t", "uio_out", "uio_oe", "ob"}] for every cycle; ob is uo_out[7:3]
m.dbg_read(0, 9)                # what the chip's debug select 9 would read
m.write_trace("out.jsonl")      # commits, pins and the final state
```

`python -m esciss PROGRAM --ticks N [--trace out.jsonl]` does the same from a shell, for an `.asm` file or an
assembled image. `--understudy` adds a second copy of the program, and `--stop 0:300` stops context 0 at tick 300.

| Argument of `Machine` | What it is | Without it |
| --- | --- | --- |
| `board` | `board(t, uio_out, uio_oe)` returns the eight levels of `uio` | Each pin reads its own output, or 1 when released |
| `board_b` | `board_b(t, ob)` returns the five levels of `ui_in[7:3]` | Bank B's inputs are 0 |
| `half` | The levels at the falling edge inside a cycle, for the [half-tick sample](../../docs/01-ARCHITECTURE.md#seeing-the-inputs) | A pin changes after the falling edge |
| `record=False` | Keeps no commits and no pins, for runs of tens of millions of ticks | Everything is kept |

The [bus models](../escmodels) are boards. `escmodels.SplitBoard` puts one on bank B.

## The host's side

Each call acts at the next edge, as a command that arrives there would, and the commit at that edge does not see it.

| Call | Host command |
| --- | --- |
| `host_rx_push(ctx, v)`, `host_tx_pop(ctx)` | Mailbox push and pop |
| `host_irq_clear(mask)` | IRQ clear |
| `host_ctx_stop(mask)`, `host_ctx_start(mask)`, `imem_write(addr, word, page)` | Live reload |
| `host_ctx_swap(pair, n, cancel)` | The swap of an [understudy](../../docs/32-UNDERSTUDY.md) with the lead copy |
| `host_tape_ack(rptr)` | Acknowledge streamed capture records |
| `stop()` | Stop the run |

`irq_pending`, `fault_valid` and `outputs()` read the status and the pins.

## How a cycle is computed

Each pass of the loop is one cycle *t* and ends with its edge ([`machine.py`](machine.py), `_cycle`):

1. The outputs come from the pin registers. They are recorded and given to the boards, which answer with the inputs of
   the same cycle.
2. The context that owns the slot fetches a word, which will commit three ticks later. A paired context guesses the
   address and checks it at the commit.
3. The edge is worked out in two passes. The first decides everything from the state during *t*: which queue heads
   retire and what the committing instruction does. The second writes it all. No decision can therefore see another's
   result, as in the hardware.
4. The inputs move through the synchronisers and *t* advances.

An understudy is one tick behind in what it sees and when it acts. The model gives its context the tick and the inputs
of the cycle before and keeps the two contexts' pin registers apart.

| File | What it models |
| --- | --- |
| [`machine.py`](machine.py) | Contexts, queues, admission, pins, mailboxes, capture, digest, faults, reload and understudies |
| [`line.py`](line.py) | The line unit |
| [`monitor.py`](monitor.py) | The bus monitor |
| [`decode.py`](decode.py) | Instruction words, from `isa/isa.yaml` |
| [`cover.py`](cover.py) | Counters of the specification's corners, off by default, for [`corner_cov.py`](../../test/cosim/corner_cov.py) |

The code cites the specification by section. [`SPEC_QUESTIONS.md`](SPEC_QUESTIONS.md) lists what the specification
left open while we wrote the model. The model's own tests take their expected values from the specification by hand:
`python -m pytest tests/test_esciss.py` from `sw/`.
