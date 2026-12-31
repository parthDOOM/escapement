# DOOM console

DOOM runs on a Raspberry Pi Pico W, and Escapement makes every signal of its display and its sound.

| ![DOOM on the panel](img/doom-panel.jpg) | ![DOOM on the bench](img/doom-console.jpg) |
| --- | --- |

A couple of our team members have been lifelong DOOM fans (if the team lead's name didn't make it obvious already).
The game has run on nearly anything that computes since MS-DOS, and [lab-grown
neurons](https://www.smithsonianmag.com/smart-news/a-clump-of-human-brain-cells-on-a-computer-chip-learned-to-play-the-nostalgic-video-game-doom-180988447/)
have played it. Once the bench worked, the chip had to have its turn.

[The picture](#the-picture) ·
[The sound](#the-sound) ·
[The host link](#the-host-link) ·
[On the bench](#on-the-bench) ·
[In the simulator](#in-the-simulator) ·
[The Pico's side](#the-picos-side) ·
[Credits](#credits)

| Where | Program | Job |
| --- | --- | --- |
| Pico W | [rp2040-doom](https://github.com/kilograham/rp2040-doom) with our output code | The game, the picture for the panel, the sound mixer, the chip's mailboxes |
| Context 0 | [`i2c_burst`](../firmware/i2c_burst.asm) | Each picture to an SSD1306 display on `uio[2]` (SCL) and `uio[3]` (SDA): the control byte 0x40 and 1,024 bytes of pixels, over I²C at 400 kHz |
| Context 1 | [`pwm_audio`](../firmware/pwm_audio.asm) | 8-bit sound, 11,023 samples a second, as pulse widths on `uio[6]` |
| Context 2 | [`i2c_timing`](../firmware/i2c_timing.asm) | Checks the display's bus against Fast mode's minimums for clock high, clock low, data setup and period, and reports a clock held low for 2.6 ms |
| Context 3 | [`logic_analyzer`](../firmware/logic_analyzer.asm) | Records the edges of the sound pin on the tape, always the last 88, which is half a millisecond |
| Laptop | a small window | Keys and mouse, to the Pico over USB serial |

Each context has a page of the program store to itself. The tape is shared: the sound has words 0x00 to 0x82, the
capture 0x88 to 0xDF, the monitor's rules 0xE0 to 0xE7, and the word of the picture that is being sent is in 0xFF.

The game produces its data unevenly, and the edges of a bus and of a sound have to come on time. Both programs that
make them are written so that a late host cannot move an edge out of its limits: the display's clock waits low, and
the sound falls silent. `i2c_burst` takes a picture's words only while it holds the clock low, and a new time base
after each. `pwm_audio` looks first and takes a word only if one is there. Their [certificates](33-CERTIFICATES.md)
cover the image the console loads, at 25 MHz: every edge is queued at least 2 ticks early on the I²C bus and at least
7 on the sound pin, whatever the Pico does.

## The picture

DOOM draws 320 × 200 pixels in 256 colours. The panel has 128 × 64, each on or off.

- **Smaller.** Five columns become two, weighted 2, 2, 1 and 1, 2, 2, so that each counts the same. The 200 rows are
  averaged into 64, three or four to one.
- **Brighter.** Most of DOOM is dark, and a fixed threshold shows almost nothing. Each picture is stretched from its
  2nd to its 98th percentile of brightness. The Pico works row by row and does not have the whole picture yet, so it
  takes them from the histogram of the one before and moves a quarter of the way towards them, which also stops
  flicker.
- **Black and white.** Atkinson's dithering passes three quarters of each pixel's rounding error on to six neighbours.
  The lost quarter keeps dark areas black. Our first version used Floyd-Steinberg, which passes on all of it, and
  filled them with speckle.

**The words go straight through.** The host cannot write the tape during a run, so `i2c_burst` has a stream mode for
this. One command word carries a prefix byte and a word count, and the words follow through the mailbox, four bytes in
each. If a word is not there when its first byte is due, the controller holds SCL low. I²C sets no longest low time,
and the timing of the next byte starts from where the bus then is. If the display refuses a byte, the controller sends
the stop condition and takes the rest of the words off the mailbox, because the next command comes after them.

A picture takes 24 ms on the bus, so the panel could show 40 a second.

## The sound

The Pico packs four samples into a word. A sample lasts 2,268 ticks at 25 MHz, which makes 11,023 a second, 0.02%
below the 11,025 of the game's mix. It is played as eight pulses, 283 and 284 ticks apart in turn, a carrier of 88
kHz. Each pulse is 8 ticks long and one more for every step of the sample. The mean level is therefore linear in the
sample, and even a sample of 0 or 255 has both edges.

The program adds the sample to the time of the falling edge one bit at a time, 1, 2, 4 and so on. Every path through
those eight tests is a constant, so the checker can bound every edge without knowing the sound.

**A ring of 127 words on the tape** holds 46 ms of sound. The program takes at most one word from its mailbox for each
sample it plays, so the ring can fill four times as fast as it empties. With the ring full it leaves the word there,
and the full mailbox stops the host. With the ring empty it plays the middle level, which is silence, and counts the
samples it had to invent.

The pin goes through a filter into the microphone contact of a laptop's headset jack, and the laptop plays it:

```text
uio[6] ── 1 kΩ ──┬── 10 kΩ ──┬──── microphone contact (the plug's sleeve)
                 │           │
               33 nF      1.5 kΩ
                 │           │
GND ─────────────┴───────────┴──── ground (the plug's second ring)
```

The pole is at 5.2 kHz, which takes the 88 kHz carrier down by 25 dB. The divider leaves 0.40 V of a constant 3.3 V,
and between the lowest and the highest sample 0.36 V. This is calculated without the laptop, whose microphone bias
shifts the level and loads the divider. The 1.5 kΩ is what it recognises as a headset microphone. The contacts are
those of a CTIA plug; on an OMTP plug the two are swapped.

## The host link

A mailbox holds two words. [STATUS](12-HOST-PROTOCOL.md) says whether it is full, but not whether one word or none is
in it, and a push into a full one is lost. The Pico therefore reads STATUS, pushes at most one word to each context
that has room, and reads STATUS again. It does so every half millisecond, in an interrupt on its second core, until
the mailboxes are full or 0.2 ms have passed. The rest of that core's time draws part of the game's picture. If a push
is lost all the same, the next STATUS has the host error flag, and the game stops with a message.

At DOOM's full 35 pictures a second the console needs 11,751 words a second: 257 for each picture, with its command,
and 2,756 for the sound. The link runs at its limit, an SPI clock of an eighth of the chip's, 3.125 MHz. Measured
alone, on version 3.1, it carried 35,413 words a second and lost none of 102,400.

## On the bench

Version 4 on the [FPGA bench](../fpga/tangprimer25k/README.md), 31 December 2026. A script started a game, walked and
fired for 65 seconds, three times over, and every two seconds the Pico printed its counts
([record](../fpga/results/2026-12-31-doom/RUNLOG.md)):

| | |
| --- | --- |
| Pictures | 1,129, 1,128 and 1,129 in the three runs, 17.4 a second. The display acknowledged every byte |
| Sound | Connected and heard. Every sample that the chip was due to play, but for 39 of silence, 3.5 ms, while the game started |
| Host link | No word lost, at 7,200 words a second |
| Bus monitor | Nothing to report: the display's bus kept Fast mode's limits |
| Smallest leads | 6 ticks on the bus and 12 on the sound pin, the same as in the simulator, where 2 and 7 are certified |
| Memory | At least 28,252 bytes free of the 54,344 that the game has for a level's data, out of the Pico's 264 KB |

The Pico is the slow part. It takes 15 to 20 ms to prepare a picture and then 39 to send it, which the bus could do in
24. When we played the game by hand on 28 December, with the sound connected and heard, it still served the mailboxes
once a millisecond. A mailbox's two words last 0.18 ms, so the bus stood waiting for most of the time. That run had 12
pictures a second, and in its worst two seconds 5% of the sound was silence. A model of the two mailboxes gave 18
pictures and the whole sound for twice as many visits, which is how the Pico does it now.

Nothing read the capture on the bench. The simulator checks it.

## In the simulator

[`console_load.py`](../sw/tools/console_load.py) builds the same four pages and runs them against models of the
display, of a listener on the sound pin, and of a host that draws, mixes and pushes at the link's real speed. It draws
30 pictures a second, more than the Pico manages, and mixes 1/35 s ahead. In 300 ms:

- all 9 pictures are on the panel, byte for byte;
- all 3,304 samples played are the ones sent, each at its tick, with no silence between them;
- the bus monitor reports nothing, and the edges in the capture are the listener's;
- the smallest leads are 6 ticks on the bus and 12 on the sound pin, above the certified 2 and 7;
- the 3,263 words sent are 10,900 a second, a third of what the link carried when it was measured.

`python tools/console_load.py`, in `sw/`, repeats it in about six minutes. A shorter run is one of the [software
tests](../sw/tests/test_console_load.py). `i2c_burst` and `pwm_audio` are also [library
programs](31-PROTOCOLS.md#how-they-are-tested), with their own tests, lockstep runs on the RTL and sigrok as the judge.

## The Pico's side

rp2040-doom is Graham Sanderson's port of Chocolate Doom to the RP2040. It plays the shareware episode from the Pico's
2 MB of flash, and normally makes VGA and I2S itself. The console is a build target of its own, about 300 changed
lines in 11 files besides our output code. The other targets build as before.

| | Change | Because |
| --- | --- | --- |
| Clock | 250 MHz instead of 270, both an overclock | The Pico makes the chip's clock, 25 MHz, a tenth of it |
| Picture | The code that lays the status bar and the menus over each line is a function that both outputs call | The panel gets the VGA picture. The port composes it line by line and never holds a whole one |
| Sound | Mixed at 11,025 samples a second, four times as loud, no music | It is the chip's rate. The game's mix rarely exceeds a fifth of the 8-bit range. The music needs 49,716 samples a second and memory for its songs |
| Input | Keys and mouse from USB serial | The laptop's window sends each change and a sign of life twice a second. After 1.5 s without one, every key is released |
| Saving | Off | Writing the flash would stop the code that feeds the chip, which runs from it |

One fix is to the game. The first picture was drawn before a player existed and read address 0. That is harmless ROM
on the RP2040 and a crash in the laptop build we test with.

Another is for the RP2040's loader. Its [boot ROM](https://github.com/raspberrypi/pico-bootrom-rp2040/issues/19)
erases flash by a block's position in the UF2 file and not by its address. A file merged from the game and its data
can therefore erase what it has just written, unless it is padded to whole sectors of 4 KB. Ours is.

rp2040-doom is under the GPL and the game's data belongs to id Software, so the Pico's side, our changes included, is
not in this repository, and the console cannot be rebuilt from it alone. The chip's side is complete here.

## Credits

[DOOM](https://github.com/id-Software/DOOM) is by id Software, [Chocolate
Doom](https://github.com/chocolate-doom/chocolate-doom) by Simon Howard and its contributors, and
[rp2040-doom](https://github.com/kilograham/rp2040-doom) by Graham Sanderson, whose renderer, compressed game data and
mixer the console uses as they are. The [pico-sdk](https://github.com/raspberrypi/pico-sdk) and
[pico-extras](https://github.com/raspberrypi/pico-extras) are by Raspberry Pi. The dithering is Bill Atkinson's, from
the first Macintosh.
