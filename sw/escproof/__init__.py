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

from .kernel import SUPPORTED, Rejected, State, check
from .produce import produce

SCHEMA = "escapement.admission-certificate.v1"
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


def _context(image, k):
    if image.ctx_pair[k] or image.ctx_span[k]:
        raise Rejected(f"context {k}: paired or spanning contexts are outside the supported subset")
    page = image.ctx_page[k] if any(image.ctx_page) else 0
    words = list(image.words[256 * page:256 * page + 256])
    # Logical pin j is physical pin j, or 8 + j for a bank-B context (docs/11-SEMANTICS.md section 5).
    base, count = (8, 5) if image.ctx_bank[k] else (0, 8)       # bank B: logical 5..7 have no pin
    owned = sum(1 << j for j in range(count) if base + j < len(image.pin_owned) and
                image.pin_owned[base + j] and image.pin_owner[base + j] == k)
    return words, image.entry_pcs[k], owned


def certify(image, clock_hz: int) -> dict:
    contexts = {}
    for k, enabled in enumerate(image.ctx_enable):
        if enabled:
            words, entry, owned = _context(image, k)
            states = produce(k, words, entry, owned)
            contexts[str(k)] = {str(pc): s.to_json() for pc, s in sorted(states.items())}
    return {"schema": SCHEMA, "binding": binding(image, clock_hz), "property": PROPERTY,
            "trusted": TRUSTED, "supported": sorted(SUPPORTED), "contexts": contexts}


def admit(image, cert, board_clock_hz: int) -> dict:
    """Return a summary, or raise Rejected naming the first reason."""
    if not isinstance(cert, dict):
        raise Rejected("no certificate")
    if cert.get("schema") != SCHEMA:
        raise Rejected("unknown certificate schema")
    want = binding(image, cert.get("binding", {}).get("clock_hz", -1))
    if cert.get("binding") != want:
        raise Rejected("the certificate is bound to a different image or configuration")
    if want["clock_hz"] != board_clock_hz:
        raise Rejected(f"declared clock {want['clock_hz']} Hz, board clock {board_clock_hz} Hz")
    contexts = cert.get("contexts")
    enabled = {str(k) for k, en in enumerate(image.ctx_enable) if en}
    if not isinstance(contexts, dict) or set(contexts) != enabled:
        raise Rejected(f"the certificate covers contexts {sorted(contexts or {})}, the image enables {sorted(enabled)}")
    checked = {}
    for k, states in contexts.items():
        words, entry, owned = _context(image, int(k))
        try:
            invariants = {int(pc): State.from_json(s) for pc, s in states.items()}
        except (AttributeError, ValueError) as error:
            raise Rejected(f"context {k}: malformed states ({error})") from None
        checked[k] = check(int(k), words, entry, owned, invariants)
    return {"image_sha256": want["image_sha256"], "clock_hz": board_clock_hz, "states_checked": checked}


def load_checked(host, image, cert, board_clock_hz: int) -> dict:
    """Admit, then load with read-back of program words and tape. Nothing is written on refusal."""
    summary = admit(image, cert, board_clock_hz)
    summary["words_loaded"] = host.load(image, verify=True)
    summary["confirmed_on_device"] = ["program words (READ_IMEM)", "tape (READ_TAPE)"]
    summary["trusted"] = TRUSTED[:2]
    return summary
