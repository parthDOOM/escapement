import gc, bringup; gc.collect()
import ethbench; gc.collect()
got = ethbench.listen(seconds=32, out=lambda s: None)
for h, d in got: print("F", h >> 31, h & 0x3fff, "".join("%02x" % b for b in d[:64]))
