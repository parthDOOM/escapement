"""The program images of the benches not repeated on version 3.4.2, on the simulators of versions 3.4.1 and 3.4.2:
every commit and every pin compared, with a quiet bus and with random pins and host words.

    ESC_NEW=... ESC_OLD=... python oldnew.py          26 images
    ESC_NEW=... ESC_OLD=... python oldnew.py --doom   the DOOM console's image, longer, and swd_idcode again
"""
import hashlib, json, os, random, subprocess, sys
from pathlib import Path
NEW, OLD = Path(os.environ["ESC_NEW"]), Path(os.environ["ESC_OLD"])     # checkouts of a36e185 and b94f1a4
B = NEW/"fpga/results/2026-12-22-bench"
R4 = Path(__file__).parent
def specs():
    out = []
    for p in sorted(B.glob("probe/bundles/*.json"))+sorted(B.glob("measured/bundles/measured-*.json"))+sorted(B.glob("contract-i2c/bundles/measured-*.json"))+sorted(B.glob("connector/plan/measured-*.json")):
        out.append((p.relative_to(B).as_posix(), "cfg", str(p)))
    out += [("oled_pong", "img", str(B/"pong/oled_pong.json")), ("reload mode 0", "img", str(B/"reload/deploy-mode0.json")), ("reload mode 3", "img", str(B/"reload/deploy-mode3.json"))]
    out = [("doom console", "console", ""), ("swd_idcode", "asm", "swd_idcode.asm")] + (out if "--doom" not in sys.argv else [])
    return out
def one(tree, part, of):
    sys.path.insert(0, str(tree/"sw"))
    from escasm import assemble_file
    from escasm.asm import Image
    from esciss.machine import Machine
    n, res = 400_000 if "doom" in (R4/"oldnew.json").read_text()[:20] and part == 0 and of == 2 else 40_000, {}
    for name, kind, src in json.loads((R4/"oldnew.json").read_text())[part::of]:
        if kind == "asm": im = assemble_file(tree/"firmware"/src)
        elif kind == "console":
            sys.path.insert(0, str(tree/"sw/tools")); import console_load
            im = console_load.console_image()[0]
        elif kind == "img":
            raw = json.loads(Path(src).read_text()); im = Image.from_json(raw if isinstance(raw, str) else json.dumps(raw))
        else:
            j = json.loads(Path(src).read_text()); im = Image.from_json(json.dumps(mk(j, j["cfg"])))
        for seed in range(3):
            rng = random.Random(seed*7+1); st = {"v": 0xFF, "t": 0}
            def board(t, o, oe, st=st, rng=rng):
                if seed == 0: return (o | ~oe) & 0xFF
                if t >= st["t"]: st["v"] = rng.getrandbits(8); st["t"] = t + rng.randrange(20, 4000)
                return (o & oe) | (st["v"] & ~oe & 0xFF)
            m = Machine(im, board=board); h = hashlib.sha256(); cmd = None
            if kind == "cfg": cmd = json.loads(Path(src).read_text()).get("command")
            for t in range(0, n, 500):
                for k in range(4):
                    if rng.random() < 0.05:
                        try: m.host_rx_push(k, (cmd if isinstance(cmd, int) and rng.random() < .7 else rng.getrandbits(32)))
                        except Exception: pass
                m.run(500, stop_when_idle=False)
            for c in m.commits: h.update(repr(sorted(c.items())).encode())
            h.update(repr(m.pins).encode())
            if kind == "console": h.update(repr(im.words).encode())
            res[f"{name} #{seed}"] = [h.hexdigest()[:16], len(m.commits), bool(m.ff.valid)]
    print(json.dumps(res))
def mk(j, c):
    en, e, own, who, od = c[:5]; bank, pair = (c + [0]*4)[5:7]; page, span = (c + [0]*4)[7:9]
    bits = lambda v, n: [bool(v >> i & 1) for i in range(n)]
    w = [x if isinstance(x, int) else int(x, 16) for x in j["words"]]; size = 1024 if len(w) > 256 or page else 256
    return dict(words=[f"{x:08x}" for x in w + [0]*(size-len(w))], entry_pcs=[e >> 8*i & 255 for i in range(4)], ctx_enable=bits(en, 4), pin_owned=bits(own, 13),
                pin_owner=[who >> 2*i & 3 for i in range(13)], pin_od=bits(od, 8), ctx_bank=bits(bank, 4), ctx_pair=bits(pair, 4),
                ctx_page=[page >> 2*i & 3 for i in range(4)], ctx_span=bits(span, 4), tape={a: f"{(x if isinstance(x, int) else int(x, 16)):08x}" for a, x in j["tape"].items()})
if __name__ == "__main__":
    if len(sys.argv) > 3: one(OLD if sys.argv[1] == "old" else NEW, int(sys.argv[2]), int(sys.argv[3]))
    else:
        (R4/"oldnew.json").write_text(json.dumps(specs()))
        N = 2 if "--doom" in sys.argv else 5
        ps = {(t, i): subprocess.Popen([sys.executable, __file__, t, str(i), str(N)], stdout=subprocess.PIPE, text=True) for t in ("old", "new") for i in range(N)}
        r = {"old": {}, "new": {}}
        for (t, i), p in ps.items(): r[t].update(json.loads(p.communicate()[0]))
        same = [k for k in r["new"] if r["new"][k] == r["old"][k]]; diff = [k for k in r["new"] if k not in same]
        print(len(same), "runs equal,", len(diff), "differ", diff, "| faults", sum(v[2] for v in r["new"].values()), "| commits", sum(v[1] for v in r["new"].values()))
        print(sorted({k.rsplit(" #", 1)[0] for k in r["new"]}))
