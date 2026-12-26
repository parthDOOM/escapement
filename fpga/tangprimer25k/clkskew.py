# nextpnr --post-route script for build.sh chip: the routed clock delay from the clk pin to
# every sink, grouped by cell type and port, written to $CLKSKEW_OUT. build.sh fails the build if
# the spread exceeds its limit (a clock on general routing showed 5.5 ns of skew and real hold
# failures; see README.md).
import collections
import os

net = ctx.nets["chip.clk"]
by = collections.defaultdict(list)
for u in net.users:
    by[u.cell.type + "." + u.port].append((ctx.getDelayNS(ctx.getNetinfoRouteDelay(net, u)), u.cell.name))
with open(os.environ["CLKSKEW_OUT"], "w") as f:
    for k, v in sorted(by.items()):
        v.sort()
        f.write("%s %d %.3f %.3f\n" % (k, len(v), v[0][0], v[-1][0]))

# The half-tick sampler (project.v, pin_h: the falling-edge flip-flops) has half a period to reach the rising-edge ones.
# nextpnr's report has no line for falling to rising, so its longest path is added up here: clock to output, each routed
# net, 0.57 ns (the slowest LUT input) for a LUT on the way, and setup. The path and its LUT count go to $HALF_OUT.
def reach(net, t, luts):
    worst = (t, luts, net.name)
    for u in net.users:
        d = t + ctx.getDelayNS(ctx.getNetinfoRouteDelay(net, u))
        if u.cell.type.startswith("LUT"):
            worst = max(worst, reach(u.cell.ports["F"].net, d + 0.57, luts + 1))
        else:
            assert u.cell.type.startswith("DFF"), (u.cell.type, u.port)
            worst = max(worst, (d + 0.04, luts, u.cell.name))
    return worst


falling = [c for _, c in ctx.cells if c.type.startswith("DFFN")]
paths = [reach(c.ports["Q"].net, 0.23, 0) for c in falling]
with open(os.environ["HALF_OUT"], "w") as f:
    f.write("%d %.3f %d\n" % (len(paths), max(paths)[0], max(p[1] for p in paths)))
