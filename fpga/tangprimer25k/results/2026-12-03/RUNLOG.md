# Bench run, 2026-12-03 (version 3.4)

The order of the day's runs on the Pico W + Tang Primer 25K bench, what each left here, and
what happened between them. Times are IST. The chip bitstream is the version 3.4 chain's
(`chip.fs` sha256 `fb1d4f119f60e974…`, from `27b6e49`, `chip.MANIFEST`).

1. **Deploy** (`deploy.log`). The Pico's 868 KB flash was full with version 3.3's bundles and
   the earlier benches' outputs, all already in `results/2026-11-29/`. Its `bundles/` was
   cleared first (deploy adds files and never removes them, and stage 5 runs every bundle it
   finds), then 109 files were copied and each checked by sha256. To leave room for
   `proof.json`, the earlier `proof.json` (identical to `results/2026-11-29/proof.json`), the
   SUMP bench's two scripts and `learn/` were removed after a copy to the laptop.
2. **Wiring check** (`load-pinid.log`, `pinid.txt`): PASS, all 26 signals on the expected GPIOs.
3. **Chip loaded** (`load-chip.log`).
4. **Bring-up, run 1** (`bringup-1.log`, `proof-1.json`): every stage PASS; stage 5: 73 of 94
   bundles reported as matching (72 by digest; `eth_trx`, which has no prediction, by its first
   fault, a count `bringup.py` now reports apart) and 21 recorded for replay.
   **Replay check** (`replay-1.log`): 21 of 21 match the model.
5. **Bring-up, run 2** (`bringup.log`, `proof-raw.json` as the board wrote it): the same.
   **Replay check** (`replay.log`, `proof.json` with the verdicts): 21 of 21 match the model.
   The first version of `replay_check.py` failed `vga_pong` here: the model's digest met the
   chip's by chance for three ticks at tick 201,997, long before the STOP, and that version
   judged the first stretch. The fixed version judges the stretch inside the STOP's window
   (tick 1,055,605), where every field matches, and reports the other.
6. **`westminster`** (`westminster.log`): PASS, digest `0x6531100e` = model, lead 57 (cert 57).
7. **Refusal bench** (`late.log`): PASS, both programs refused where escert and the model said.
8. **Learning bench** (`learn.log` and `learn/`): PASS; the learned
   receiver read 8 of 8 frames; the transmitter's word `0xa8888` is read by the learned model
   and by rc-switch (`0x111150`, the same 24 bits most significant first).
9. **OLED Pong** (`load-chip-pong.log`, `oled-pong.log`). The SSD1306 was wired to the rows
   of GP19 (SCL, uio[2]) and GP20 (SDA, uio[3]) with VCC on J6 column 1 and GND on J4. The
   first start showed nothing: wires 24 (orange, uio[2]) and 25 (yellow, uio[3]) had come out
   of J6 top row columns 4 and 3 while the OLED was fitted, so the display was on the Pico's
   pins only. With both back in, the chip reloaded and `pong_keys --bare` restarted, the
   owner played it from the laptop's keyboard: "working perfect". `oled-pong.log` is the
   Pico's console (`PONG RUNNING`; the traceback before it is the first session, stopped by
   the restart). No video was taken; the owner's report and this log are the record.
10. **DOOM console** (`load-chip-doom.log`, `doom-console.txt`). The OLED as for Pong, and the
    sound circuit on the GP26 row (uio[6]): 1 kohm, 33 nF to ground, 10 kohm and 1.5 kohm into
    the headset plug's microphone contact. The chip was loaded first; then the Pico, put in
    BOOTSEL by the owner, was given `doom_console_with_wad.uf2` (sha256 `40cb989e74ac9cfa…`),
    came back as COM13, and `doom_input.py --port COM13` took the laptop's keys and mouse and
    logged the Pico's serial output. The owner played for about three minutes. The log's 94
    status lines (one each 2 s) end at 2,488 frames on the panel and 557,287 sound words to the
    chip, 2,791 words a second, with 0 dropped, 0 lost and 0 I2C errors throughout; 9 samples
    clipped; the game's memory zone never below 24,236 of 54,404 bytes free (the same low-water
    marks as the version 3.1 log of 23 November). The laptop session that ran the logger
    restarted at the end of the run, so the logger stopped with the last line here; the game
    itself was not interrupted. No video was taken: the logs are the record.
11. **The Pico restored.** Put in BOOTSEL by the owner, it was given MicroPython 1.24.1
    (`RPI_PICO_W-20241129-v1.24.1.uf2`), came back as COM8 with an empty file system (the DOOM
    image had overwritten it), and `bench.ps1 deploy` copied and verified the 109 bench files
    again, with the `bringup.py` whose stage 5 summary counts a bundle with no prediction apart.
