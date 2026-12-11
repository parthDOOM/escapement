"""Build a certified I²C controller from the address probe's timing bounds."""

from pathlib import Path

from escasm import assemble
from escert import certify
from escmodels.i2c import LIMITS_NS

from .i2c import phase_ticks

FIRMWARE = Path(__file__).resolve().parents[2] / "firmware"
LIMIT_COMMAND = 0x42405A03
LIMIT_CASES = {"late-data": (35, 0, 13), "stretch": (5028, 5050, 0), "timeout": (5080, 5120, 0)}


def timing(window: dict, margin: int = 2, fast_mode: bool = False) -> dict[str, int]:
    """Select tick parameters at the probe clock, using the shortest accepted
    trial where the probe found a bound. Fast-mode keeps Table 11 minima too.
    """
    hz = window["f_chip"]
    if type(hz) is not int or hz <= 0 or hz % 1000:
        raise ValueError("probe clock must be a positive whole number of kHz")
    if type(margin) is not int or margin < 0:
        raise ValueError("timing margin must be a nonnegative number of ticks")
    measured = {}
    for mode in ("low", "high", "setup", "hold"):
        value = window[mode]
        first = phase_ticks(mode, 0)
        if value is None:
            value = first
        if type(value) is not int or value < first:
            raise ValueError(f"{mode} must be at least {first} probe ticks")
        measured[mode] = value + margin

    def ticks(ns):
        return (ns * hz + 999_999_999) // 1_000_000_000

    limits = LIMITS_NS["fast"] if fast_mode else dict.fromkeys(LIMITS_NS["fast"], 0)
    high = max(13, measured["high"], ticks(limits["tHIGH"]))
    hold = max(12, measured["hold"])
    setup = max(measured["setup"], ticks(limits["tVD"]))
    period = ticks(limits["period"])
    low = max(20, measured["low"], hold + setup, ticks(limits["tLOW"]), period - high - 7)
    return {
        "CLK_KHZ": hz // 1000, "I2C_KHZ": 0, "T_LOW_M": low,
        "T_HI_M": high, "T_DAT_M": hold, "T_PER_M": period,
    }


def source(window: dict, margin: int = 2, fast_mode: bool = False) -> str:
    params = timing(window, margin, fast_mode)
    return "".join(f".equ i2c_ctrl.{key}, {value}\n" for key, value in params.items()) + (
        '.include "i2c_ctrl.asm"\n'
    )


def checked_image(assembly: str):
    """Assemble a controller, optionally with a target in a second context."""
    image = assemble(assembly, base_dir=FIRMWARE, name="measured_i2c.asm")
    certificates = certify(image)
    if not certificates or any(c.status != "CHECKED" for c in certificates):
        raise ValueError(f"timing certificate failed: {certificates}")
    return image, certificates


def limit_source(window: dict, delay: int, release: int, rise_advance: int = 0) -> str:
    """The measured Fast-mode controller and the 50 MHz bench target."""
    if window["f_chip"] != 50_000_000:
        raise ValueError("the limit target requires a 50 MHz probe window")
    return (source(window, fast_mode=True)
            + f".equ i2c_limit_target.DELAY, {delay}\n"
            + f".equ i2c_limit_target.RELEASE, {release}\n"
            + f".equ i2c_limit_target.RISE_ADVANCE, {rise_advance}\n"
            + '.include "../fpga/tangprimer25k/i2c_limit_target.asm"\n')
