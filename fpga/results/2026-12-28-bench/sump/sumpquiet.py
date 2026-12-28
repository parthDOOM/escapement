# the SUMP bridge on quiet pins; ends after its first finished capture
import barepico, sump
_step = sump.Bridge.step
sump.Bridge.step = lambda self: _step(self) and not self.log
io = barepico.open_io(sys_hz=125000000)
sump.serve(io=io)
