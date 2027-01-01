"""bundles.py: the chip programs of the ESP32 bench, each certified by escert, as the files the Pico loads (build/bundles/*.json)."""
import hashlib, json, sys
from pathlib import Path
H = Path(__file__).resolve().parent; REPO = H.parents[1]; FW = REPO / "firmware"; TO = H / "build/bundles"
sys.dont_write_bytecode = True; sys.path[:0] = [str(REPO / "sw")]
from escasm import assemble, paged, understudy
from escert import certify
from eschost.live import plan_restore, plan_update, with_understudy

text = lambda n: (FW / f"{n}.asm").read_text(encoding="utf-8")


def swap_in(s, *pairs):
    for a, b, n in pairs:
        assert s.count(a) == n, (a, s.count(a)); s = s.replace(a, b)
    return s


def cfg(i):
    return [i.ctx_enable_mask, i.entry_pcs_packed, i.pin_owned_mask, i.pin_owner_packed, i.pin_od_mask, i.ctx_bank_mask, i.ctx_pair_mask, i.ctx_page_packed, i.ctx_span_mask, i.ctx_under_mask]


OUT = {}


def bundle(name, src, clk=25000, pair=False, **more):
    im = assemble(src, base_dir=FW, name=name + ".asm") if isinstance(src, str) else src; certs = certify(im)
    assert certs and all(c.status == "CHECKED" for c in certs), (name, [str(c) for c in certs])
    last = max(i for i, w in enumerate(im.words) if w) + 1
    d = {"name": name, "clk": clk * 1000, "words": im.words[:last], "tape": {str(a): im.tape[a] for a in im.tape_used}, "cfg": cfg(im), "cert": [[c.ctx, c.status] for c in certs]}
    if pair:
        two = with_understudy(im, 1); certs = certify(two); assert [c.status for c in certs] == ["CHECKED"] * 2, name
        d["cfg_pair"] = cfg(two)
    d.update(more); OUT[name] = im
    s = json.dumps(d); (TO / f"{name}.json").write_text(s, encoding="utf-8", newline="\n")
    print(f"{name:14s} {last:3d} words, {', '.join(c.status for c in certs)}{', with an understudy' if pair else ''}")
    return im


def more_bundles():
    """The second set of steps (espmore.py): the watchers run in context 1, whose words the Pico's fastest loop takes"""
    watch = ".equ i2c_timing.CTX, 1\n.equ i2c_timing.SCL, 2\n.equ i2c_timing.SDA, 3\n.equ i2c_timing.CLK_KHZ, 25000\n"
    fast = "".join(f".equ i2c_timing.{k}_NS, {v}\n" for k, v in (("THIGH", 600), ("TLOW", 1300), ("TSU", 100), ("TPER", 2500)))
    bundle("mon_std", watch + '.include "i2c_timing.asm"\n'); bundle("mon_fast", watch + fast + '.include "i2c_timing.asm"\n')
    bundle("sniff", ".equ spi_sniff.CTX, 1\n.equ spi_sniff.SCK, 4\n.equ spi_sniff.MOSI, 5\n.equ spi_sniff.CS, 7\n" + '.include "spi_sniff.asm"\n')
    bundle("flash", text("spi_flash"), pair=True)
    bundle("eewrite", '.equ i2c_burst.ADDR, 0x50\n.include "i2c_burst.asm"\n', pair=True); bundle("eeread", text("i2c_ctrl"), pair=True)      # an AT24C256
    keys = assemble(text("usb_hid"), base_dir=FW, name="usb_hid.asm"); show = assemble('.equ i2c_burst.CLK_KHZ, 24000\n.equ i2c_burst.CTX, 2\n.equ i2c_burst.STW, 0x50\n.include "i2c_burst.asm"\n', base_dir=FW, name="i2c_burst.asm")
    bundle("usboled", paged({0: understudy(keys), 1: understudy(show)}), 24000); bundle("usboled1", paged({0: keys, 1: show}), 24000)


if __name__ == "__main__":
    TO.mkdir(parents=True, exist_ok=True)
    for p in TO.glob("*.json"): p.unlink()
    # I2C: the library's 24C02, and the same with every answer a tick later (the new build of test_understudy.py)
    ee = text("i2c_eeprom")
    late = swap_in(ee, (".equ LAT, 8", ".equ LAT, 9", 1))
    a, b = (assemble(s, base_dir=FW) for s in (ee, late))
    A, B = with_understudy(a, 1), with_understudy(b, 1)
    runs = {}                                                      # what the checked update writes, in either page and either way
    for ctx in (0, 1):
        for old, new, to in ((A, B, "b"), (B, A, "a")):
            runs[f"{ctx}{to}"] = [[at & 255, ws] for at, ws in plan_update(old, new, ctx)]
    bundle("ee", ee, pair=True, runs={**runs, "page": plan_restore(A, 0)})
    once = swap_in(ee, ("    STT   r0, r3, 0             ; the same store again: a stop of a pair's driving copy can take\n", "", 1))      # version 4.0's: one store for each byte
    bundle("eeonce", once, pair=True, runs={"page": plan_restore(with_understudy(assemble(once, base_dir=FW), 1), 0)})
    # the repair (scripts/repair.py): the program as released in 3.4.2 beside the corrected one, and what the host writes into its page
    sys.path.insert(0, str(REPO / "scripts")); import repair
    faulty, trap = assemble(repair.OLD), assemble(repair.TRAPPED); at = [with_understudy(x, 1, a) for x in (faulty, trap, a)]
    assert all(c.status == "CHECKED" for i in at for c in certify(i))
    bundle("eeold", faulty); bundle("eefix", at[0], runs={**{k: plan_update(x, y, 0) for k, x, y in (("trap", at[0], at[1]), ("fix", at[1], at[2]), ("new", at[0], at[2]))}, "old": plan_restore(at[0], 0), "page": plan_restore(at[2], 0)})
    # two pairs of UART transmitters, and every page of the store changed under them (scripts/four_pages.py), there and back again
    import four_pages as four; four.PINS = {0: 0, 2: 1}
    way = [("aaaa", None), ("abaa", 1), ("bbaa", 0), ("bbab", 3), ("bbbb", 2), ("babb", 1), ("aabb", 0), ("aaba", 3), ("aaaa", 2)]; im = {v: four.image(v) for v, _ in way}
    bundle("four", im["aaaa"], steps=[[ctx, [[at & 255, ws] for at, ws in plan_update(im[was], im[now], ctx)]] for (was, _), (now, ctx) in zip(way, way[1:])], b=im["bbbb"].words)
    # the counter of scripts/once.py, and one that does a repeated command again
    import once; bundle("tally", once.image(), pair=True); bundle("tallybad", once.image(once.PLANTED["a repeated command counts again"]), pair=True)
    # UART
    for clk, rates in ((25000, (9600, 19200, 38400, 57600, 115200, 230400, 460800)), (50000, (9600, 115200, 460800, 921600))):
        for baud in rates:
            k = f"_{baud}_{clk // 1000}"
            rx = f".equ uart_rx.CLK_KHZ, {clk}\n.equ uart_rx.BAUD, {baud}\n"
            # (uart_tx_gen is written for 115,200 baud: another rate is that rate at another clock)
            bundle("lib" + k, rx + f".equ uart_tx_gen.CLK_KHZ, {round(clk * 115200 / baud)}\n" + '.include "uart_tx_gen.asm"\n.include "uart_rx.asm"\n', clk, baud=baud)
            tail = text("uart_rx").split(".entry CTX, main", 1)[1]
            echo = (text("uart_rx").split(".entry CTX, main", 1)[0].replace(".default CLK_KHZ, 25000", f".default CLK_KHZ, {clk}").replace(".default BAUD, 115200", f".default BAUD, {baud}") + ".entry CTX, main"
                    + swap_in(tail, ("    PUSH  r0\n", "    ADDI  r0, 0x200\n    STT   r0, r4, 0\n    ADDI  r4, 1\n", 2), ("    MOVI  r3, 0x0100", "    MOVI  r4, 0\n    MOVI  r3, 0x0100", 1)))
            bundle("echo" + k, f".equ echo_tx.CLK_KHZ, {clk}\n.equ echo_tx.BAUD, {baud}\n.include \"{(H / 'echo_tx.asm').as_posix()}\"\n" + echo, clk, baud=baud)
    # infrared: sender on pin 0, receiver on pin 1
    bundle("nec", '.include "nec_tx.asm"\n.include "nec_rx.asm"\n')
    # CAN: `wire` is one open-drain line that is TXD and RXD at once, `xcvr` a transceiver on uio[4] (TXD) and uio[5] (RXD)
    can = text("can_tx"); lu = text("can_tx_lu"); rx = text("can_rx")
    for way, r, od in (("wire", 4, ".od 4\n"), ("xcvr", 5, "")):
        pins = lambda s, t, u: swap_in(s, (f".default {t}, 0\n", f".default {t}, 4\n", 1), (f".default {u}, 1\n", f".default {u}, {r}\n", 1)) + od
        bundle(f"can_{way}", pins(can, "TX_PIN", "RX_PIN"), pair=True, kbps=250)
        for kbps in (250, 500, 1000):
            bundle(f"canlu_{kbps}_{way}", pins(lu, "TX", "RX").replace(".default KBPS, 1000", f".default KBPS, {kbps}"), pair=True, kbps=kbps)
            bundle(f"canrx_{kbps}_{way}", swap_in(rx, (".default RX, 1 ", f".default RX, {r} ", 0), (".default RX, 1\n", f".default RX, {r}\n", 1), (".default KBPS, 250\n", f".default KBPS, {kbps}\n", 1)), kbps=kbps)
        bundle(f"canbad_{way}", swap_in(pins(can, "TX_PIN", "RX_PIN"), ("MOVI  r2, 0x4599", "MOVI  r2, 0x4598", 0), ("0x4599  ", "0x4589  ", 1)), kbps=250)
        bundle(f"canfast_{way}", swap_in(pins(can, "TX_PIN", "RX_PIN"), (".default BAUD, 250000", ".default BAUD, 262500", 1)), kbps=250)
    more_bundles()
    (TO / "SHA256").write_text("".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in sorted((TO).glob("*.json"))), encoding="utf-8", newline="\n")
    print(len(OUT), "programs, all CHECKED")
