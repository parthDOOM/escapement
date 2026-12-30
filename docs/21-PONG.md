# Pong

One game on two displays, on a chip that has no video hardware. On a VGA monitor the programs have to make every pixel
at its own time, about 60 pictures a second. An OLED keeps its picture, and there they only have to send what has moved.

[The game](#the-game) ·
[On a monitor](#on-a-monitor) ·
[On an OLED](#on-an-oled) ·
[Playing it](#playing-it) ·
[Verification](#verification)

| [![VGA Pong](img/vga-pong.png)](img/vga-pong.png) | [![OLED Pong](img/oled-pong-poster.jpg)](img/oled-pong.mp4) |
| --- | --- |
| A frame, read off the simulator's pins as a monitor reads them | [Video](img/oled-pong.mp4) |

| | VGA | OLED |
| --- | --- | --- |
| Display | 640 × 480 at 59.5 Hz | SSD1306, 128 × 64, I²C at 400 kHz |
| Clock | 25 MHz | 25 MHz; any from 23 to 50 |
| Programs | `vga_pong`, two contexts on one page, 251 of its 256 words | `oled_disp`, `oled_pong`, `oled_text` and `oled_menu`, 679 instructions, a context and a page each |
| The picture is kept | on the tape, 96 words | in the display |
| What must be on time | every edge of the picture | every edge of the I²C bus |
| If drawing takes long | cannot happen, by the certificate | the game waits until the last step is drawn |

## The game

The court has 64 × 48 cells. The ball moves in every second step, always diagonally, one column and one row. In the
steps between, the paddles move by one row. A paddle is six rows high: its top two rows send the ball up, the bottom
two down, and the middle two leave its direction up or down as it was. A missed ball scores for the other side and is
served from the centre, on a random row, towards the side that missed.

In any step in which neither button of a paddle is pressed, the chip plays that paddle. A player who lets go of both
therefore hands it over at once. The chip follows the ball only in its own half of the court and aims a random row of
the paddle at it. Its paddle climbs and falls as fast as the ball and no faster, so it cannot catch up with a ball
that runs away from it until the ball bounces off a border. Playing itself it returns 88% of the balls. The random
numbers come from a 16-bit shift register that advances with every move of the ball.

The buttons are inputs of [bank B](11-SEMANTICS.md#5-pins), active high: `ui_in[4]` and `ui_in[5]` move the left
paddle up and down, `ui_in[6]` and `ui_in[7]` the right one. At ten points VGA Pong starts a new game, and OLED Pong
shows the winner. On the OLED any of the four starts a game from the title, and `ui_in[3]` goes back there from the
countdown, the game and the winner's screen. VGA Pong does not use it.

## On a monitor

The pixel clock is the core clock. At 25 MHz, against the 25.175 MHz of the [640 × 480
mode](https://en.wikipedia.org/wiki/Video_Graphics_Array#Signal_timings), a line takes 32 µs and the picture comes
59.5 times a second. Porches and pulses have the lengths of the mode, to the pixel:

| | Visible | Front porch | Sync | Back porch | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Pixels in a line | 640 | 16 | 96 | 48 | 800 |
| Lines in a frame | 480 | 10 | 2 | 33 | 525 |

Context 0 makes the two sync signals, both active low, with two events in a line. Context 1 draws the picture and
plays the game. A cell of the court is 10 × 10 pixels and one bit on the tape, so a line is two words. The program
shifts them out with `EMITX`, which sets the three colour pins from the next bit, the lowest first. That is the
leftmost cell:

```text
v_left:
    EMITX RGB, 0, RGB             ; the colour pins = the next bit of the row
    ADDT  CELL                    ; 10 pixels later
    EMITX RGB, 0, RGB
    ADDT  CELL
    DJNZ  v_left
```

These five instructions take 20 ticks and make two cells of 10, so the loop runs exactly as fast as the beam. The four
entries of the event queue cover the pause in the middle of a line, where the second word is loaded. The loop cannot
win that time back, but the blank at the end of the line does.

**No deadline depends on the picture.** Every edge is a constant number of ticks from the start of the run, in both
contexts. They never signal each other and stay in step by arithmetic, so a picture cannot shift or tear whatever is
on it.

**The game is played between two pictures.** The 45 lines of the vertical blank are 36,000 ticks. A step of the game
takes a few hundred of them. The program then waits for a fixed tick, 2,000 before the next picture, and redraws all
96 words in about 1,260 ticks without a branch.

```text
$ python -m escert firmware/vga_pong.asm
ctx 0: CHECKED, min_lead >= 1597 (457 event sites, 1144 states)
ctx 1: CHECKED, min_lead >= 8 (513 event sites, 2131 states)
```

The fixed tick and the redraw without branches are there for this [certificate](33-CERTIFICATES.md). An event site is
one event counted once for each state in which the program reaches it, which is why there are more of them than
instructions. When paths of different length led into the redraw, the analysis had to follow each of them through the
whole picture. Now there is one starting state. The simulator, the RTL, the netlist and the FPGA all measure 1,597 and
8, the bounds themselves.

### The connector

Bank B's outputs are the pads of the Tiny VGA Pmod:

| Pad | `uo_out[3]` | `uo_out[4]` | `uo_out[5]` | `uo_out[6]` | `uo_out[7]` |
| --- | --- | --- | --- | --- | --- |
| Tiny VGA | VSYNC | R0 | G0 | B0 | HSYNC |

These are the low bits of the colours. The high bits, R1, G1 and B1, are on the pads of the host link: MISO, the
interrupt and RUN. RUN is high while a program runs. So is MISO between two SPI frames, because it shows the top bit
of the [status byte](12-HOST-PROTOCOL.md), which is the same signal. The interrupt stays low. White is therefore a
third of full brightness on a constant red and blue, and an SPI frame during the game disturbs the red. A monitor that
takes its black level from the back porch removes the constant part, and another shows a tint.

On a demo board, with the files and bundles of the [bring-up](16-BRING-UP.md#running-it) copied, this starts the game
and leaves it running. The RP2 chip drives the inputs, so it also presses the buttons:

```python
import bringup
b = bringup.Bringup(bringup.DemoBoardIO.open())
b.stage0(); b.stage1(); b.connect()
v = bringup.load_bundle("bundles/vga_pong.json")
b.load(v["words"], v["cfg"], [v["tape"].get(str(a), 0) for a in range(256)])
b.host.start()
b.io.set_ui_bit(4, 1)            # the left paddle goes up until this is 0 again
```

## On an OLED

A cell is two pixels wide and one high. The court fills the lower 48 rows of the display and the score the 16 above.
The SSD1306 has a memory of its own. To send all of it takes 23 ms at 400 kHz, longer than a step of the game, which
comes 60 times a second. A step therefore sends two strips, the columns of both paddles or the ball's old and new one,
which is 44 bytes. They take 1.4 ms, a quarter of it between the bytes and around the start and stop conditions.

| Context | Program | Job |
| --- | --- | --- |
| 0 | `oled_disp` | Draws rectangles over I²C. It knows nothing of the game |
| 1 | `oled_pong` | The game |
| 2 | `oled_text` | Turns text into strips, in four sizes, from a font on the tape |
| 3 | `oled_menu` | Title, countdown, the first picture of a game, winner |

**Queues on the tape connect them.** The game and the menu write commands into a queue of 16 words. The text program
passes them on to the display's queue of eight and turns each character into five strips on the way, one for each
column of its cell in the font. Only the reader of a queue writes its head and only the writer its tail. The menu and
the game share the writer's side of the first queue, and a word on the tape says whose turn it is, so no word ever has
two writers at a time. A reader moves the head when it has finished a command and not when it takes it. A step is
drawn when first the text queue and then the display queue is empty, and the game waits for that before the next one.

**The bus** has the timing of the library's I²C controller: each edge is an event, the high phase counts from the rise
that the chip sees, so that the display can stretch the clock, and time spent between two bytes only makes a low phase
longer. `escert` certifies the four programs together, each with one slot in four. The display program queues its
edges at least 2 ticks ahead, and the other three have no events. If the display does not acknowledge a byte, the
program counts it, sends a stop and goes on with the next command.

### Playing it

The display is on `uio[2]` (SCL) and `uio[3]` (SDA) and brings its own pull-ups.

```sh
cd sw
python -m eschost.pong_keys --bundle oled_pong.json   # the four programs in one image
python -m eschost.pong_keys --port COM8               # load it and play; --bare for a bare Pico and an FPGA
python -m eschost.pong_keys --sim                     # the model of the game in a window, no chip
```

Before the second command, copy `oled_pong.json`, `sw/rp2350/oled_pong_host.py`, `sw/rp2350/bringup.py` and
`sw/eschost/protocol.py` to the top of the board's file system with `mpremote fs cp`. The board then drives `ui_in[3]`
to `ui_in[7]` as the laptop's keys say. W and S or the arrows move the left paddle, and the chip plays the right one.
Pressing 2 switches to two players, with the arrows for the right paddle, and 1 switches back. Esc goes to the title.

![The FPGA bench](img/bench-setup.jpg)

## Verification

Both programs are compared with one [model of the game](../sw/tests/pong_model.py) in Python, written from the rules
at the head of the firmware.

| | VGA | OLED |
| --- | --- | --- |
| Simulator | Sync timing; every pixel of two frames, black outside them; 14 single steps, each also against an outcome written down by hand | After every step the whole display memory; the font; all screens and the way from one to the next; a display that does not acknowledge. The display's model checks I²C Fast-mode timing on every edge |
| RTL | The first frame off the chip's pins and both leads, on the netlist too | Lockstep with the simulator, the title and a game under way |
| FPGA, 28 December 2026 | A million ticks: the digest is the simulator's, both leads equal their bounds | Title, countdown, a paddle moved by its button, 381 steps of play, back to the title; no byte refused, no fault |

On the FPGA the VGA signal was compared through the [digest](13-TAPE-AND-DIGEST.md) and not shown on a monitor.
