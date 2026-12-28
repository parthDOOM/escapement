"""sumpstop.py: PulseView's Stop on the bridge. The SUMP commands are those of sigrok's ols driver; the trigger asks channels 4 to 7 for 0, and the pull-ups hold them at 1, so it never comes."""
import subprocess, time, serial
subprocess.run(["mpremote", "connect", "COM8", "soft-reset"], stdin=subprocess.DEVNULL, capture_output=True)
subprocess.run(["mpremote", "connect", "COM8", "exec", "--no-follow", "import sumpquiet"], stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
time.sleep(4); s = serial.Serial("COM8", 115200, timeout=2)
L = lambda c, v: s.write(bytes([c]) + v.to_bytes(4, "little"))
def ask():
    s.reset_input_buffer(); s.write(bytes(5) + b"\x02"); return s.read(4)
print("ID before:", ask())
L(0x80, 99); L(0x84, 499); L(0x83, 499); L(0x82, 0x38); L(0xC0, 0xF0); L(0xC1, 0x00); s.write(b"\x01")     # 1 MHz, 2,000 samples, one channel group, trigger uio[7:4] = 0
time.sleep(5); print("bytes while it waits, 5 s:", s.in_waiting)
t = time.time(); s.write(b"\x00"); time.sleep(1); print("bytes after Stop:", s.in_waiting); s.close(); time.sleep(1)
print("the board's log:", subprocess.run(["mpremote", "connect", "COM8", "exec", "print(open('sump.log').read())"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20).stdout.strip())
