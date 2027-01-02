"""Admission certificates: a checkable timing proof bound to the exact image it covers.

    cert = certify(image, clock_hz)               # producer: untrusted, may fail
    admit(image, cert, board_clock_hz)            # kernel: accept or raise Rejected
    load_checked(host, image, cert, board_clock_hz)

A certificate binds the image's instruction words, its configuration (contexts, entry
points, pages, pin ownership and drive modes), its initial tape and the clock it was
declared for, through one SHA-256 over a canonical encoding; symbols are left out. For
every enabled context it carries the states that escproof.kernel checks. Admission
recomputes the binding from the image being loaded, compares the declared clock with the
board's, and runs the kernel. A missing, malformed, mismatched or unproved certificate is
refused before any word is written.

What the host can and cannot confirm: `load_checked` writes the image and reads back the
program words (READ_IMEM, while stopped) and the tape (READ_TAPE). The configuration
(WRITE_CFG) has no read command, and the board's clock cannot be measured from the host;
both are trusted, and the certificate names them as such. The checked property is about
ticks; the clock matters to anything stated in seconds (a contract), so a clock that
differs from the declared one is refused.
"""

from __future__ import annotations

import hashlib
import json

from escasm import has_understudy, owns

from .kernel import SUPPORTED, Rejected, State, check
from .produce import produce

SCHEMA = "escapement.admission-certificate.v2"          # v2: a list of states for each PC
PROPERTY = ("every event this context admits has a deadline at least one tick after its commit and "
            "less than 2^31 ahead, later than every pending entry, with a free FIFO entry, and drives "
            "only pins the context owns (docs/11-SEMANTICS.md section 6.2)")
TRUSTED = ["the host writes the configuration named in the binding (WRITE_CFG has no read-back)",
           "the board's core clock is the declared clock (the host cannot measure it)",
           "the ISS decoder (sw/esciss/decode.py) matches the chip's instruction decoding",
           "the instruction-timing rules in escproof.kernel match docs/11-SEMANTICS.md sections 3, 6 and 7"]


def binding(image, clock_hz: int) -> dict:
    config = json.loads(image.to_json())
    config.pop("symbols", None)
    body = json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
    return {"image_sha256": hashlib.sha256(body).hexdigest(), "clock_hz": int(clock_hz),
            "used_words": image.used_words}


def schedule(image, k):
    """(slot, gap) of context k (docs/11-SEMANTICS.md section 3): the slot in a frame of four ticks in which it
    first fetches, and the ticks from a completed commit to the next. A paired context also has the slot of
    context k ^ 2, which is off. An understudy sees the tick and the inputs of the cycle before, so it stands
    where its lead stands (section 9.1)."""
    at = k & 2 if has_understudy(image, k) else k
    if not image.ctx_pair[k]:
        return at, 4
    if image.ctx_enable[k ^ 2]:                     # the chip then runs it unpaired: not what the image asks for
        raise Rejected(f"context {k} is to be paired, and context {k ^ 2}, whose slots it would take, is enabled")
    return min(at, at ^ 2), 2


def _context(image, k):
    if image.ctx_span[k]:
        raise Rejected(f"context {k}: spanning contexts are outside the supported subset")
    page = image.ctx_page[k] if any(image.ctx_page) else 0
    words = list(image.words[256 * page:256 * page + 256])
    # Logical pin j is physical pin j, or 8 + j for a bank-B context (docs/11-SEMANTICS.md section 5).
    base, count = (8, 5) if image.ctx_bank[k] else (0, 8)       # bank B: logical 5..7 have no pin
    owned = sum(1 << j for j in range(count) if base + j < len(image.pin_owned) and
                owns(image, k, base + j))
    return (*schedule(image, k), words, image.entry_pcs[k], owned)


def certify(image, clock_hz: int) -> dict:
    contexts = {}
    for k, enabled in enumerate(image.ctx_enable):
        if enabled:
            states = produce(*_context(image, k))
            contexts[str(k)] = {str(pc): [s.to_json() for s in here] for pc, here in sorted(states.items())}
    return {"schema": SCHEMA, "binding": binding(image, clock_hz), "property": PROPERTY,
            "trusted": TRUSTED, "supported": sorted(SUPPORTED), "contexts": contexts}


def admit(image, cert, board_clock_hz: int) -> dict:
    """Return a summary, or raise Rejected naming the first reason."""
    try:
        image.check()
    except (TypeError, ValueError) as error:
        raise Rejected(str(error)) from None
    if len(image.words) not in (256, 1024) or (any(image.ctx_page) and len(image.words) != 1024):
        raise Rejected(f"an image of {len(image.words)} words does not hold the pages it names")
    if not isinstance(cert, dict) or not isinstance(cert.get("binding"), dict):
        raise Rejected("no certificate")
    if cert.get("schema") != SCHEMA:
        raise Rejected("unknown certificate schema")
    clock = cert["binding"].get("clock_hz")
    want = binding(image, clock if type(clock) is int else -1)
    if cert["binding"] != want:
        raise Rejected("the certificate is bound to a different image or configuration")
    if want["clock_hz"] != board_clock_hz:
        raise Rejected(f"declared clock {want['clock_hz']} Hz, board clock {board_clock_hz} Hz")
    contexts = cert.get("contexts")
    enabled = {str(k) for k, en in enumerate(image.ctx_enable) if en}
    if not isinstance(contexts, dict) or set(contexts) != enabled:
        covered = sorted(contexts) if isinstance(contexts, dict) else "none"
        raise Rejected(f"the certificate covers contexts {covered}, the image enables {sorted(enabled)}")
    checked = {}
    for k, states in contexts.items():
        place = _context(image, int(k))
        try:
            invariants = {int(pc): [State.from_json(s) for s in here] for pc, here in states.items()}
        except (AttributeError, OverflowError, TypeError, ValueError) as error:
            raise Rejected(f"context {k}: malformed states ({error})") from None
        checked[k] = check(*place, invariants)
    return {"image_sha256": want["image_sha256"], "clock_hz": board_clock_hz, "states_checked": checked}


def load_checked(host, image, cert, board_clock_hz: int) -> dict:
    """Admit, then load with read-back of program words and tape. Nothing is written on refusal."""
    summary = admit(image, cert, board_clock_hz)
    summary["words_loaded"] = host.load(image, verify=True)
    summary["confirmed_on_device"] = ["program words (READ_IMEM)", "tape (READ_TAPE)"]
    summary["trusted"] = TRUSTED[:2]
    return summary
