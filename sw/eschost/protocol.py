# Escapement host protocol (docs/12-HOST-PROTOCOL.md) - frame builders/parsers.
# Plain Python, MicroPython-compatible (no typing/dataclasses), so the same code drives
# cocotb tests on a PC and the RP2350 loader on the Tiny Tapeout demo board.
#
# Every command is a "plan": (frame_bytes, parser). A transport performs ONE CS_n-low
# frame and returns the MISO bytes. Host (sync) and AsyncHost (async transports, e.g.
# cocotb) both execute the same plans, so there is one encoding of the protocol.

VERSION = 0xC                 # the version the chip reports (docs/12), which this host speaks
STATUS, WRITE_IMEM, READ_IMEM, WRITE_CFG = 0x00, 0x10, 0x11, 0x12
WRITE_TAPE, READ_TAPE, TAPE_ACK = 0x13, 0x14, 0x15
START, STOP, READ_DBG, MBX_PUSH, MBX_POP = 0x20, 0x21, 0x30, 0x40, 0x41
CTX_STOP, CTX_START = 0x22, 0x23    # live reload of one context
IMEM_PAGE = 0x24                    # the program-store page WRITE/READ_IMEM use
CTX_SWAP = 0x25                     # the other context of a pair with an understudy drives (4.0)
PAIR_VERSION = 0x9                  # the first with pair mode: WRITE_CFG byte 10 bits 7:4
PAGES_VERSION = 0xA                 # the first protocol version with pages
SPAN_VERSION = 0xB                  # the first with span (3.1): WRITE_CFG byte 15
UNDER_VERSION = 0xC                 # the first with understudies (4.0): byte 15 bits 5:4
IRQ_CLEAR, CLEAR_ERR = 0x50, 0x51


def _w32(v):
    return bytes(((v >> 24) & 0xFF, (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF))


def _r32(b, i):
    return (b[i] << 24) | (b[i + 1] << 16) | (b[i + 2] << 8) | b[i + 3]


def parse_status(byte):
    return {"running": bool(byte & 0x80), "irq": bool(byte & 0x40),
            "fault": bool(byte & 0x20), "host_err": bool(byte & 0x10),
            "version": byte & 0x0F}


def _st(r):
    return parse_status(r[0])


def check_pair(image, st):
    """A paired image needs a chip that pairs (protocol version 9); an older chip
    ignores the bits, would run it unpaired, and its timing certificate would not hold."""
    if getattr(image, "ctx_pair_mask", 0) and st["version"] < PAIR_VERSION:
        raise OSError("image uses pair mode, chip reports protocol version %d (needs %d)"
                      % (st["version"], PAIR_VERSION))


def is_paged(image):
    """An image of four pages (1,024 words)."""
    return len(image.words) > 256


def check_pages(image, st):
    """A paged image needs a chip with pages (protocol version 10); an older chip has
    one page and would run every context from it."""
    if is_paged(image) and st["version"] < PAGES_VERSION:
        raise OSError("image uses program pages, chip reports protocol version %d (needs %d)"
                      % (st["version"], PAGES_VERSION))


def check_span(image, st):
    """A spanning image needs a chip that spans (protocol version 11, machine 3.1); an
    older chip ignores byte 15, and its context would fault at the end of its own page."""
    if getattr(image, "ctx_span_mask", 0) and st["version"] < SPAN_VERSION:
        raise OSError("image uses span, chip reports protocol version %d (needs %d)"
                      % (st["version"], SPAN_VERSION))


def check_under(image, st):
    """An image with an understudy needs a chip that has them (protocol version 12, machine 4.0); on
    an older chip both contexts would run, and only the lead owns the pins."""
    if getattr(image, "ctx_under_mask", 0) and st["version"] < UNDER_VERSION:
        raise OSError("image has an understudy, chip reports protocol version %d (needs %d)"
                      % (st["version"], UNDER_VERSION))


def parse_pair(word, p):
    """READ_DBG select 28 for pair p (contexts 2p and 2p + 1): the context that drives its pins, the
    ones live, whether their pin levels have differed since the flag was cleared, and whether a swap waits."""
    b = word >> 4 * p & 0xF
    return {"driver": 2 * p + (b & 1), "live": [k for k in (0, 1) if b >> 1 + k & 1], "differ": bool(b & 8),
            "swapping": bool(word >> 8 + p & 1)}


class NotInStep(OSError):
    """A swap was refused before anything was sent: the pair is not as `pair_swap(driver=...)` needs it."""


def swap_n(quiet):
    """CTX_SWAP's n for a window of at least `quiet` ticks: 2^(n + 4), 16 to 524,288."""
    n = 0
    while (16 << n) < quiet:
        n += 1
    if n > 15:
        raise ValueError("a swap waits for at most 524288 quiet ticks")
    return n


def plan_status():
    def parse(r):
        s = parse_status(r[0])
        s["ctx_state"] = r[1]
        s["rx_full"] = r[2] >> 4
        s["tx_empty"] = r[2] & 0xF
        s["irq_pending"] = r[3] & 0xF
        return s
    return bytes((STATUS, 0, 0, 0)), parse


def plan_write_imem(addr, words):
    payload = bytearray((WRITE_IMEM, addr & 0xFF))
    for w in words:
        payload += _w32(w)
    return bytes(payload), _st


def plan_read_imem(addr, count):
    return (bytes((READ_IMEM, addr & 0xFF, 0)) + bytes(4 * count),
            lambda r: [_r32(r, 3 + 4 * i) for i in range(count)])


def plan_write_tape(addr, words):
    payload = bytearray((WRITE_TAPE, addr & 0xFF))
    for w in words:
        payload += _w32(w)
    return bytes(payload), _st


def plan_read_tape(addr, count):
    return (bytes((READ_TAPE, addr & 0xFF, 0)) + bytes(4 * count),
            lambda r: [_r32(r, 3 + 4 * i) for i in range(count)])


def plan_tape_ack(rptr):
    # the capture records before rptr have been read (streaming capture)
    return bytes((TAPE_ACK, rptr & 0xFF)), _st


def stream_chunks(base, lim, rptr, ptr):
    """The unread words of a stream-mode region [base, lim) from rptr up to ptr, as
    (addr, count) runs split where the region wraps (READ_TAPE reads consecutive
    addresses). At most 256 words, so a ptr outside the region cannot loop forever."""
    runs, a, start, n = [], rptr & 0xFF, rptr & 0xFF, 0
    for _ in range(256):
        if a == ptr:
            break
        n += 1
        a = (a + 1) & 0xFF
        if a == lim:
            a = base
        if a == base or a == ptr:
            runs.append((start, n))
            start, n = a, 0
    return runs


def plan_write_cfg(ctx_enable, entry_pcs, pin_owned, pin_owner, pin_od, ctx_bank=0, ctx_pair=0,
                   ctx_page=None, ctx_span=None, ctx_under=0):
    # Always include the 13 configuration bytes through bank B: a version-6 chip ignores bytes after
    # the ninth, and from version 7 on no chip keeps a previous program's bank B settings.
    # Byte 10 bits 7:4 are the pair-mode contexts (ignored below version 9). Byte 14, the contexts'
    # pages, when ctx_page is given: load() gives it to every chip with pages, so none keeps
    # a previous program's pages, and an older chip's frame is unchanged. Byte 15 (3.1), the
    # spanning contexts, when ctx_span is given (after byte 14), the same way from version 11.
    e = entry_pcs
    frame = bytes((WRITE_CFG, ctx_enable & 0xF, e & 0xFF, (e >> 8) & 0xFF, (e >> 16) & 0xFF,
                  (e >> 24) & 0xFF, pin_owned & 0xFF, (pin_owner >> 8) & 0xFF,
                  pin_owner & 0xFF, pin_od & 0xFF,
                  (ctx_bank & 0xF) | (ctx_pair & 0xF) << 4, (pin_owned >> 8) & 0x1F, (pin_owner >> 24) & 0x3,
                  (pin_owner >> 16) & 0xFF))
    if ctx_page is not None:
        frame += bytes((ctx_page & 0xFF,))
        if ctx_span is not None:
            frame += bytes((ctx_span & 0xF | (ctx_under & 3) << 4,))    # (4.0: understudies)
    return frame, _st


def plan_imem_page(page):
    # The page the following WRITE_IMEM and READ_IMEM address (refused while a
    # live word waits, as a new address is)
    return bytes((IMEM_PAGE, page & 3)), _st


def plan_start():
    return bytes((START,)), _st


def plan_stop():
    return bytes((STOP,)), _st


def plan_ctx_stop(mask):
    # Stop these contexts at the end of the mask byte (during a run only)
    return bytes((CTX_STOP, mask & 0xF)), _st


def plan_ctx_start(mask):
    # Restart these contexts at their first slot (each enabled and not RUNNING)
    return bytes((CTX_START, mask & 0xF)), _st


def plan_ctx_swap(p, n, cancel=False):
    # The other context of pair p drives after 2^(n + 4) ticks in which neither completes an instruction
    return bytes((CTX_SWAP, (32 if cancel else 0) | (p & 1) << 4 | (n & 15))), _st


def plan_read_dbg(ctx, sel):
    # select byte {0, sel[4], ctx[1:0], sel[3:0]}
    sb = ((sel & 0x10) << 2) | ((ctx & 3) << 4) | (sel & 0xF)
    return bytes((READ_DBG, sb, 0, 0, 0, 0, 0)), lambda r: _r32(r, 3)


# Debug select 27, the proof tripwires. Bit i is set if invariant i was ever seen
# broken since reset (docs/04, "Proof tripwires"). An older chip reads 0.
TRIPWIRE_SEL = 27
TRIPWIRES = ("P2 never late (a FIFO head past its deadline)",
             "P1 an open-drain pin driven high",
             "P4 a FIFO over 4 entries",
             "P3 an unowned pin driven",
             "P5 a FAULTED context driving its pins",
             "a pin driven while stopped",
             "L1 the line unit outside its owner's pins",
             "an unowned line unit active",
             "S3 a commit on a restart edge",
             "S3 a fetch in a host program-write cycle",
             "an unpaired fetch not v1.6's",
             "B0 the slot counter off the tick")


def plan_tripwires():
    return plan_read_dbg(0, TRIPWIRE_SEL)


def tripwire_names(tw):
    """The invariants a tripwire word reports broken, bit 0 first."""
    return ["bit %d: %s" % (i, n) for i, n in enumerate(TRIPWIRES) if (tw >> i) & 1] + \
        (["bits above 11: 0x%x (not tripwires)" % (tw >> 12)] if tw >> 12 else [])


def plan_mbx_push(ctx, word):
    return bytes((MBX_PUSH, ctx & 3)) + _w32(word), _st


def plan_mbx_pop(ctx):
    return (bytes((MBX_POP, ctx & 3, 0, 0, 0, 0, 0)),
            lambda r: _r32(r, 3) if r[2] & 1 else None)


def plan_irq_clear(mask):
    return bytes((IRQ_CLEAR, mask & 0xF)), _st


def plan_clear_err():
    return bytes((CLEAR_ERR,)), _st


def image_extent(image):
    """Number of words to load: up to the last nonzero word (0 is ILLEGAL fill)."""
    last = 0
    for i, w in enumerate(image.words):
        if w:
            last = i + 1
    return last


PLANS = {
    "status": plan_status, "write_imem": plan_write_imem, "read_imem": plan_read_imem,
    "write_cfg": plan_write_cfg, "start": plan_start, "stop": plan_stop,
    "read_dbg": plan_read_dbg, "mbx_push": plan_mbx_push, "mbx_pop": plan_mbx_pop,
    "irq_clear": plan_irq_clear, "clear_err": plan_clear_err,
    "write_tape": plan_write_tape, "read_tape": plan_read_tape,
    "tape_ack": plan_tape_ack, "ctx_stop": plan_ctx_stop, "ctx_start": plan_ctx_start,
    "ctx_swap": plan_ctx_swap,
    "imem_page": plan_imem_page,
    "tripwires": plan_tripwires,                                  # debug select 27
}


def page_loads(image):
    """[(page or None, first word, words)]: what load() writes. None denotes a single-page
    image: select page 0 if the chip supports pages. A paged image writes each page
    that holds code."""
    if not is_paged(image):
        return [(None, 0, image.words[:image_extent(image)])]
    out = []
    for p in range(4):
        words = image.words[256 * p:256 * (p + 1)]
        n = 0
        for i, w in enumerate(words):
            if w:
                n = i + 1
        if n:
            out.append((p, 256 * p, words[:n]))
    return out


def reload_writes(paged, runs):
    """[(page or None, address in the page, words)] for reload's runs (store addresses
    from eschost.live.plan_reload, where a run never crosses a page). An address past the
    first page needs `paged`: cut to eight bits it would name a word of page 0, which may be
    another running context's program."""
    if not paged and any(a > 0xFF for a, _ in runs):
        raise ValueError("a run past word 255 needs paged=True (the image has pages)")
    return [((a >> 8) if paged else None, a & 0xFF, w) for a, w in runs]


def tape_extent(image):
    """(first, count) covering every word set by .tape, or (0, 0)."""
    used = getattr(image, "tape_used", [])
    if not used:
        return 0, 0
    return min(used), max(used) - min(used) + 1


def _poll_plan(base, lim, rptr, status_word):
    # A ptr outside the region means the capture is not armed in it (yet): nothing new.
    ptr = status_word & 0xFF
    if ((ptr - base) & 0xFF) >= (((lim - base) & 0xFF) or 256):
        return rptr, []
    return ptr, stream_chunks(base, lim, rptr, ptr)


class Host:
    """Synchronous host: xfer(bytes) -> bytes performs one frame."""
    NotInStep = NotInStep

    def __init__(self, xfer):
        self.xfer = xfer

    def __getattr__(self, name):
        plan = PLANS.get(name)
        if plan is None:
            raise AttributeError(name)

        def run(*args):
            frame, parse = plan(*args)
            return parse(self.xfer(frame))
        return run

    def load(self, image, verify=True):
        st = self.stop()
        check_pair(image, st)
        check_pages(image, st)
        check_span(image, st)
        check_under(image, st)
        n = 0
        for page, base, words in page_loads(image):
            if page is not None or st["version"] >= PAGES_VERSION:
                self.imem_page(0 if page is None else page)
            self.write_imem(0, words)
            if verify:
                got = self.read_imem(0, len(words))
                bad = [base + i for i in range(len(words)) if got[i] != words[i]]
                if bad:
                    raise OSError("IMEM verify failed at words %s" % bad[:8])
            n += len(words)
        if is_paged(image):
            self.imem_page(0)
        if getattr(image, "reloaded_over", None):      # eschost.live's note ends with a full load
            image.reloaded_over = ()
        t0, tn = tape_extent(image)
        if tn:
            self.write_tape(t0, image.tape[t0:t0 + tn])
            if verify and self.read_tape(t0, tn) != image.tape[t0:t0 + tn]:
                raise OSError("tape verify failed")
        self.write_cfg(image.ctx_enable_mask, image.entry_pcs_packed, image.pin_owned_mask,
                       image.pin_owner_packed, image.pin_od_mask,
                       getattr(image, "ctx_bank_mask", 0), getattr(image, "ctx_pair_mask", 0),
                       getattr(image, "ctx_page_packed", 0) if st["version"] >= PAGES_VERSION
                       else None,
                       getattr(image, "ctx_span_mask", 0) if st["version"] >= SPAN_VERSION
                       else None, getattr(image, "ctx_under_mask", 0))
        return n

    def reload(self, ctx, runs, paged=False):
        """Live reload of context ctx during a run: CTX_STOP, the program words
        `runs` ([(addr, [words])], from eschost.live.plan_reload, which checks they are
        certified and touch no word a running context can reach), CTX_START. The chip
        writes each word in a cycle with no fetch. READ_IMEM reads only while stopped, so
        the words are not read back here. A refused stop aborts before any writes,
        and a load error leaves the context stopped. CLEAR_ERR returns the status
        before clearing it."""
        st = self.status()
        if not st["running"]:
            raise OSError("reload needs a running chip (load() while stopped)")
        if st["host_err"]:
            raise OSError("reload needs a clear host error flag")
        self.ctx_stop(1 << ctx)
        if self.clear_err()["host_err"]:
            raise OSError("reload of context %d: stop was refused" % ctx)
        if not paged and st["version"] >= PAGES_VERSION:
            self.imem_page(0)
            if self.clear_err()["host_err"]:
                raise OSError("reload of context %d: page select was refused" % ctx)
        for page, addr, words in reload_writes(paged, runs):
            if page is not None:
                self.imem_page(page)
                if self.clear_err()["host_err"]:
                    raise OSError("reload of context %d: page select was refused" % ctx)
            self.write_imem(addr, words)
        if paged:
            self.imem_page(0)
        if self.clear_err()["host_err"]:
            raise OSError("reload of context %d: program load failed" % ctx)
        self.ctx_start(1 << ctx)
        if self.clear_err()["host_err"]:
            raise OSError("reload of context %d: the chip reported a host error" % ctx)

    # A pair with an understudy (4.0, docs/11 9.1). To replace a running program without a gap: plan
    # it (eschost.live.plan_update), `reload` the context that does not drive, let it watch the
    # traffic, `pair_watch` and look for `differ`, then `pair_swap` with the `driver` named. Reload the other one the same way
    # and swap back, and the lead drives again.
    def pair_state(self, p):
        return parse_pair(self.read_dbg(0, 28), p)

    def pair_watch(self, p):
        """Clear the difference flag: from now on it says whether the two copies differ."""
        self.irq_clear(2 << 2 * p)

    def pair_swap(self, p, quiet, tries=1000, driver=None):
        """Hand pair p's pins and tape to the context that does not drive, once neither has completed an
        instruction for `quiet` ticks; both go on running. Take `quiet` longer than the program ever waits
        inside a transfer, and no transfer is split between the two. Returns the context that drives now;
        after `tries` reads without a quiet moment the swap is taken back (OSError).
        For two copies that should do the same, name the `driver` you expect: then the last read before
        CTX_SWAP has to show that one driving, both live, the difference flag clear and no swap waiting, or
        nothing is sent (NotInStep). The chip does not check this itself, so a copy that goes out of step
        after that read still gets the pins: look at the flag again after the swap."""
        st = self.pair_state(p)
        if driver is not None and st != {"driver": driver, "live": [0, 1], "differ": False, "swapping": False}:
            raise NotInStep("pair %d is not in step behind context %d: %r" % (p, driver, st))
        if len(st["live"]) != 2:
            raise OSError("pair %d has no second context running" % p)
        self.ctx_swap(p, swap_n(quiet))
        for _ in range(tries):
            now = self.pair_state(p)
            if not now["swapping"]:
                break
        else:
            self.ctx_swap(p, 0, True)
            now = self.pair_state(p)
            if now["driver"] == st["driver"]:
                raise OSError("pair %d was never quiet for %d ticks" % (p, quiet))
        if now["driver"] == st["driver"]:
            raise OSError("pair %d did not swap: a context ended, or a host error" % p)
        return now["driver"]

    def pair_switch(self, p):
        """Hand pair p's pins to the context that does not drive at once, by stopping the one that does
        (`pair_swap` waits for a quiet moment instead). Returns the context that drives now."""
        st = self.pair_state(p)
        if len(st["live"]) != 2:
            raise OSError("pair %d has no second context running" % p)
        self.ctx_stop(1 << st["driver"])
        now = self.pair_state(p)
        if now["driver"] == st["driver"]:
            raise OSError("pair %d did not switch" % p)
        return now["driver"]

    def stream_poll(self, base, lim, rptr, retries=3):
        """One round of streaming capture: read the capture status, every record
        from rptr up to ptr, then acknowledge them. Returns (words, new rptr, status).
        A word the chip could not fetch in time sets host error; the round then re-reads
        (CLEAR_ERR returns the status byte before clearing it)."""
        st = self.read_dbg(0, 17)
        ptr, runs = _poll_plan(base, lim, rptr, st)
        for _ in range(retries + 1):
            words = []
            for a, n in runs:
                words += self.read_tape(a, n)
            if not self.clear_err()["host_err"]:
                break
        else:
            raise OSError("tape reads kept failing: the tape port is never free")
        if runs:
            self.tape_ack(ptr)
        return words, ptr, st


class AsyncHost:
    """Asynchronous host: `await xfer(bytes)` -> bytes (cocotb drivers)."""

    def __init__(self, xfer):
        self.xfer = xfer

    def __getattr__(self, name):
        plan = PLANS.get(name)
        if plan is None:
            raise AttributeError(name)

        async def run(*args):
            frame, parse = plan(*args)
            return parse(await self.xfer(frame))
        return run

    async def load(self, image, verify=True):
        st = await self.stop()
        check_pair(image, st)
        check_pages(image, st)
        check_span(image, st)
        check_under(image, st)
        n = 0
        for page, base, words in page_loads(image):
            if page is not None or st["version"] >= PAGES_VERSION:
                await self.imem_page(0 if page is None else page)
            await self.write_imem(0, words)
            if verify:
                got = await self.read_imem(0, len(words))
                bad = [base + i for i in range(len(words)) if got[i] != words[i]]
                if bad:
                    raise OSError("IMEM verify failed at words %s" % bad[:8])
            n += len(words)
        if is_paged(image):
            await self.imem_page(0)
        t0, tn = tape_extent(image)
        if tn:
            await self.write_tape(t0, image.tape[t0:t0 + tn])
            if verify and await self.read_tape(t0, tn) != image.tape[t0:t0 + tn]:
                raise OSError("tape verify failed")
        await self.write_cfg(image.ctx_enable_mask, image.entry_pcs_packed,
                             image.pin_owned_mask, image.pin_owner_packed, image.pin_od_mask,
                             getattr(image, "ctx_bank_mask", 0),
                             getattr(image, "ctx_pair_mask", 0),
                             getattr(image, "ctx_page_packed", 0)
                             if st["version"] >= PAGES_VERSION else None,
                             getattr(image, "ctx_span_mask", 0)
                             if st["version"] >= SPAN_VERSION else None,
                             getattr(image, "ctx_under_mask", 0))
        return n

    async def reload(self, ctx, runs, paged=False):
        """As Host.reload."""
        st = await self.status()
        if not st["running"]:
            raise OSError("reload needs a running chip (load() while stopped)")
        if st["host_err"]:
            raise OSError("reload needs a clear host error flag")
        await self.ctx_stop(1 << ctx)
        if (await self.clear_err())["host_err"]:
            raise OSError("reload of context %d: stop was refused" % ctx)
        if not paged and st["version"] >= PAGES_VERSION:
            await self.imem_page(0)
            if (await self.clear_err())["host_err"]:
                raise OSError("reload of context %d: page select was refused" % ctx)
        for page, addr, words in reload_writes(paged, runs):
            if page is not None:
                await self.imem_page(page)
                if (await self.clear_err())["host_err"]:
                    raise OSError("reload of context %d: page select was refused" % ctx)
            await self.write_imem(addr, words)
        if paged:
            await self.imem_page(0)
        if (await self.clear_err())["host_err"]:
            raise OSError("reload of context %d: program load failed" % ctx)
        await self.ctx_start(1 << ctx)
        if (await self.clear_err())["host_err"]:
            raise OSError("reload of context %d: the chip reported a host error" % ctx)

    async def stream_poll(self, base, lim, rptr, retries=3):
        """As Host.stream_poll."""
        st = await self.read_dbg(0, 17)
        ptr, runs = _poll_plan(base, lim, rptr, st)
        for _ in range(retries + 1):
            words = []
            for a, n in runs:
                words += await self.read_tape(a, n)
            if not (await self.clear_err())["host_err"]:
                break
        else:
            raise OSError("tape reads kept failing: the tape port is never free")
        if runs:
            await self.tape_ack(ptr)
        return words, ptr, st
