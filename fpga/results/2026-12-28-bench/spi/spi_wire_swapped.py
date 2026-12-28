"""spi_wire.py with the recorder's leads as wired on 28 December: GP2 on MISO, GP3 on SCK. Only the channels' names and the trigger's channel change."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import spi_wire as w
own = w.Analyser.capture
def capture(self, plan, action):
    return own(self, {**plan, "names": plan["names"][::-1], "trig": (1 - plan["trig"][0], *plan["trig"][1:])}, action)
w.Analyser.capture = capture
sys.exit(w.main())
