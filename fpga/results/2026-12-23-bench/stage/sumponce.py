# On the bench Pico: olsstart (two known waves, then the SUMP bridge), but the bridge ends after
# its first finished capture, so the REPL comes back without a reset of the board.
import sump

_step = sump.Bridge.step
sump.Bridge.step = lambda self: _step(self) and not self.log

import olsstart  # noqa: E402,F401
