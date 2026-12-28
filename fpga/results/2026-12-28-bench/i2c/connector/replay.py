"""i2c_connector_replay.py with the recorder's leads as wired on 28 December: GP2 on SCL, GP3 on SDA (its bench profile has them the other way round).
Same arguments. Only the order in which the recorder's two channels are named and the trigger's channel change; the trigger stays on SDA."""
import sys
sys.path[:0] = ["<repo>/fpga/tangprimer25k", "<repo>/sw", "<repo>/sw/rp2350"]
import i2c_connector_replay as r, heldoutjudge as hj
own = hj.Analyser.capture
def capture(self, plan, action):
    assert plan["names"] == ["SDA", "SCL"] and plan["trig"][0] == 0
    return own(self, {**plan, "names": ["SCL", "SDA"], "trig": (1, plan["trig"][1])}, action)
hj.Analyser.capture = capture
r.CHANNELS.clear(); r.CHANNELS.update({"GP2": "SCL", "GP3": "SDA"})
sys.exit(r.main())
