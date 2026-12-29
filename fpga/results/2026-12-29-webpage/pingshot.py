# ethpair.ping with the stop placed and measured by the Pico's timer, the interrupts off (ethweb.Server.burst), and every stop checked against
# the end of its own reply.     import pingshot; pingshot.ping(60)
import random
import ethbench, ethpair, ethweb


class Shots(ethweb.Server):
    def last_and_stop(self, words, tab, hi):
        at = self.burst(words, tab, random.randrange(self.tab_us, hi) - ethweb.START_US)
        self.at.append(at)
        if self.host.status()["host_err"]:
            raise ethpair.Fail("a push or the stop was refused")

    def arm(self, copy=None):
        self.alone = False
        return super().arm(copy)


def ping(*a, **k):
    ethpair.Pair = Shots
    return ethpair.ping(*a, **k)
