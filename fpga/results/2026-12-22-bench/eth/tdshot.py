# Bench item F diagnosis (22 December 2026), the Pico W's side: one test frame on command,
# from eth_tx (the reference: its frames reach the laptop) or eth_trx (the ping program: its
# frames, reported sent OK, never counted by the laptop), while the analyser records TD+/TD-.
# Run after: import gc; import bringup; gc.collect(); import ethbench; gc.collect()
import barepico
import ethbench

E = None


def _drain_released(h, e, us):
    """Wait `us`, releasing any frame eth_trx receives so its receiver keeps arming."""
    io = e.io
    t0 = io.ticks_us()
    got = None
    while io.ticks_diff(io.ticks_us(), t0) < us:
        v = h.mbx_pop(ethbench.CTX)
        if v is None:
            continue
        tag = (v >> 24) & 3
        if tag == ethbench.TAG_RECEIVED:
            e.push_words([ethbench.CMD_RELEASE])
        elif tag == ethbench.TAG_SENT and got is None:
            got = v
            if us > 1000000:
                continue
            break
    return got


def setup(kind):
    """Load `kind` (eth_tx or eth_trx) at 40 MHz as ethbench does, then 8 s of link pulses."""
    global E
    io = barepico.open_io(sys_hz=ethbench.SYS_HZ)
    E = ethbench.EthBench(io, "bundles", print, kind)
    E.setup()
    if kind == "eth_trx":
        _drain_released(E.host, E, 8000000)
    else:
        io.sleep_ms(8000)
    return kind


def shot(n):
    """Send test frame n; returns [status word or None, kind]."""
    f = ethbench.test_frame(n)
    if E.bundle == "eth_tx":
        v, _ = E.send(f)
        return [v, "eth_tx"]
    w = ethbench.frame_words(f)
    w[0] |= ethbench.CMD_SEND
    E.push_words(w)
    return [_drain_released(E.host, E, 1000000), "eth_trx"]


def stop():
    E.host.stop()
    return E.host.tripwires()
