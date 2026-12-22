"""ISS: the late-data target's data lag (SCL fall -> SDA change by the target) for the hand-written
and the generated controller, on the two ideal open-drain bridges (replay_measured_i2c.simulate_pair)."""
import json, sys
from pathlib import Path
REPO = Path(__file__).resolve().parents[1].parent / "wt-i2c-contract"
sys.path[:0] = [str(REPO / "sw"), str(REPO / "fpga" / "tangprimer25k")]
from escasm import assemble
from escprobe import controller, emulate
from esccontract import i2c, load
from replay_measured_i2c import PROFILE, simulate_pair
import probe_bundles

profile = json.loads(PROFILE.read_text())
window = emulate.window_from_console(probe_bundles.EMU_CONSOLE)
d, r, a = controller.LIMIT_CASES["late-data"]
gen = i2c.compile_contract(load(REPO / "contracts/i2c-measured-50mhz.yaml")).source
tail = (f"\n.equ i2c_limit_target.DELAY, {d}\n.equ i2c_limit_target.RELEASE, {r}\n"
        f".equ i2c_limit_target.RISE_ADVANCE, {a}\n.include \"../fpga/tangprimer25k/i2c_limit_target.asm\"\n")
for name, src in (("hand-written", controller.limit_source(window, d, r, a)), ("generated", gen + tail)):
    img = assemble(src, base_dir=controller.FIRMWARE, name="pair.asm")
    _, res = simulate_pair(img, profile, controller.LIMIT_COMMAND)
    tr = res["transitions_tick_resolved_uio_drive_enable"]
    lags = []
    last_fall = None
    prev = None
    for tick, level, drive in tr:
        if prev is not None:
            scl_fell = (prev[1] >> 2) & 1 and not (level >> 2) & 1
            if scl_fell:
                last_fall = tick
            tdrive_changed = ((prev[2] ^ drive) >> 7) & 1      # the target's SDA drive (uio[7])
            if tdrive_changed and last_fall is not None and not scl_fell:
                lags.append(tick - last_fall)
        prev = (tick, level, drive)
    print(f"{name}: target SDA drive changes after an SCL fall: max {max(lags)} ticks ({20 * max(lags)} ns), "
          f"min {min(lags)} ticks, over {len(lags)} changes")
