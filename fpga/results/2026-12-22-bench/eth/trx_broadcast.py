# Bench item F diagnosis (22 December 2026): can eth_trx's transmit path reach the laptop?
# eth_trx (the ping program) received every ARP request and reported 26 replies sent OK, but
# the laptop's port counted no unicast frame and no error. This loads eth_trx exactly as
# ethbench.ping() does, waits 8 s for the link, then has eth_trx send ten of eth_tx's broadcast
# test frames (EtherType 0x88B5, "escapement eth_tx <n>"), one a second; frames it receives
# meanwhile are released at once. The laptop's broadcast counter is read on the laptop side.
import barepico
import ethbench

io = barepico.open_io(sys_hz=ethbench.SYS_HZ)
e = ethbench.EthBench(io, "bundles", print, "eth_trx")
e.setup()
h = e.host
print("trx: link pulses only for 8000 ms")
t0 = io.ticks_us()
while io.ticks_diff(io.ticks_us(), t0) < 8000000:
    v = h.mbx_pop(ethbench.CTX)
    if v is not None and (v >> 24) & 3 == ethbench.TAG_RECEIVED:
        e.push_words([ethbench.CMD_RELEASE])
sent = 0
rx = 0
for n in range(1, 11):
    w = ethbench.frame_words(ethbench.test_frame(n))
    w[0] |= ethbench.CMD_SEND
    e.push_words(w)
    t0 = io.ticks_us()
    status = None
    while io.ticks_diff(io.ticks_us(), t0) < 1000000:
        v = h.mbx_pop(ethbench.CTX)
        if v is None:
            continue
        tag = (v >> 24) & 3
        if tag == ethbench.TAG_RECEIVED:
            rx += 1
            e.push_words([ethbench.CMD_RELEASE])
        elif tag == ethbench.TAG_SENT and status is None:
            status = v
    ok = status is not None and (status >> 3) & 7 == ethbench.JOB_SEND and not status & 7
    sent += ok
    print("trx frame %d: status %s%s" % (n, "none" if status is None else "0x%08x" % status, " (SEND, OK)" if ok else ""))
print("trx: %d of 10 reported sent; %d received frames released; tripwires 0x%03x" % (sent, rx, h.tripwires()))
h.stop()
