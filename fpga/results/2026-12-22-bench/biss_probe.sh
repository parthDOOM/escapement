# biss_c on the chip, Pico W only (no analyser capture): the chip's replies, 3 times
mpremote connect COM8 exec "import os, sys, gc
os.chdir('/esc_heldout1222')
sys.path[:0] = ['/esc_heldout1222', '/']
import barepico, heldoutbench
io = barepico.open_io(sys_hz=heldoutbench.SYS_HZ)
b = heldoutbench.HeldoutBench(io, out=lambda t: None)
for i in range(3):
    b.setup('biss_c')
    print('biss_c replies', [hex(r) for r in b.request([1], 2, 1000)], 'finish', b.finish())
"
