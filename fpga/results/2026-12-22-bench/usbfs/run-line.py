"""Full-speed keyboard types a line (bench item E, 22 December 2026). After run-resume.py.

    python run-line.py RUN [extra text]

The line is "escapement fs hid " and a six-digit number drawn here for this run (plus any extra
text), then Enter. The Pico W (stage/usbfsline.py over an mpremote mount of stage/) loads
hid-line (prepare-line.py), sets its report limit to the line's report count, attaches the
pull-up, and once line-window.ps1's text box has the focus, pushes the line's boot-keyboard
reports into the mailbox. PASS only if Windows listed the HID keyboard, the box received exactly
the line, Enter ended it, and the FPGA acknowledged every report with no fault, host error or
tripwire. Logs and the Pico's traces go to runs/runRUN/.
"""
import json
import random
import shutil
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[2] / "wt-i2c-contract" / "sw"))
from escmodels import usb  # noqa: E402


def main():
    run = sys.argv[1]
    extra = " ".join(sys.argv[2:])
    out_dir = ROOT / "runs" / f"run{run}"
    out_dir.mkdir(parents=True, exist_ok=False)
    line = "escapement fs hid %06d" % random.SystemRandom().randrange(1_000_000)
    if extra:
        line += " " + extra
    reports = usb.keyboard_reports(line + "\n")
    words = [int.from_bytes(r[i:i + 4], "little") for r in reports for i in (0, 4)]
    (out_dir / "line.json").write_text(json.dumps({"line": line, "reports": len(reports), "words": words}) + "\n",
                                       encoding="utf-8", newline="\n")
    signal = ROOT / "stage" / "report-go"
    stop = ROOT / "stage" / "report-stop"
    assert not signal.exists()
    if stop.exists():
        stop.unlink()
    cmd = ("import sys, gc; gc.collect(); trace_buffer=bytearray(81920); sys.path.insert(0, '/remote'); "
           f"import usbfsline; gc.collect(); usbfsline.run(trace_buffer, {words[0::2]})")
    gui = []

    def watch():
        with (out_dir / "windows.log").open("w", encoding="utf-8", newline="\n") as f:
            p = subprocess.run(["powershell.exe", "-NoProfile", "-STA", "-File", str(ROOT / "line-window.ps1"), line, str(out_dir / "window-trace.txt")],
                               stdout=f, stderr=subprocess.STDOUT, timeout=45,
                               creationflags=subprocess.CREATE_NO_WINDOW)
        gui.append(p.returncode)

    watcher = None
    phys = out_dir / "physical.log"
    with phys.open("w", encoding="utf-8", newline="\n") as f:
        with subprocess.Popen(["mpremote", "connect", "COM8", "mount", str(ROOT / "stage"), "exec", cmd],
                              text=True, encoding="utf-8", errors="replace",
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as p:
            timer = threading.Timer(245, p.kill)
            timer.start()
            try:
                for row in p.stdout:
                    f.write(row)
                    f.flush()
                    if row.strip() == "READY_FOR_REPORT":
                        watcher = threading.Thread(target=watch)
                        watcher.start()
                    print(row.strip()[:240], flush=True)
                code = p.wait()
            finally:
                timer.cancel()
    if watcher:
        watcher.join()
    if signal.exists():
        signal.unlink()
    if stop.exists():
        (out_dir / "report-stop.txt").write_text(stop.read_text(), encoding="utf-8", newline="\n")
        stop.unlink()
    for t in (ROOT / "stage").glob("trace-*.bin"):
        shutil.move(str(t), out_dir / t.name)
    win = (out_dir / "windows.log").read_text(encoding="utf-8", errors="replace") if (out_dir / "windows.log").exists() else ""
    print(win)
    bad = []
    if code != 0:
        bad.append(f"mpremote exit {code}")
    if gui != [0]:
        bad.append(f"window exit {gui}")
    try:
        r = json.loads(next(x[7:] for x in phys.read_text(encoding="utf-8").splitlines() if x.startswith("RESULT ")))
    except StopIteration:
        r = None
        bad.append("no RESULT line")
    if "STOPPED by the window" in phys.read_text(encoding="utf-8"):
        bad.append("the window lost focus and stopped the line")
    pushes = [x.split()[1:] for x in phys.read_text(encoding="utf-8").splitlines() if x.startswith("PUSH ")]
    sent = [int(x[1]) for x in pushes]
    one = words[0::2]                     # one mailbox word per report (run 7 on)
    if sent != one[:len(sent)] or (len(sent) != len(one) and "STOPPED" not in phys.read_text(encoding="utf-8")):
        bad.append(f"the Pico pushed {len(sent)} words, not the line's {len(one)} in order")
    if any(int(x[4]) for x in pushes):
        bad.append("a push set the host error (word dropped)")
    if r:
        if r["limit"] != len(reports) or r["tape"][0x0c] != len(reports):
            bad.append(f"reports acknowledged {r['tape'][0x0c]} of {len(reports)}")
        if r["tape"][8] != 1:
            bad.append("configuration not 1")
        if r["status"]["fault"] or r["status"]["host_err"] or r["tripwires"]:
            bad.append(f"status {r['status']}, tripwires {r['tripwires']}")
    if f"TYPED {line}\n" not in win.replace("\r", "") + "\n" or "ENTER True" not in win:
        bad.append("the window did not receive exactly the line and Enter")
    if "OK     Keyboard HID Keyboard Device HID\\VID_1209&PID_0001" not in win:
        bad.append("Windows did not list the OK HID keyboard")
    held = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                           "Add-Type -TypeDefinition 'using System.Runtime.InteropServices; public static class K "
                           "{ [DllImport(\"user32.dll\")] public static extern short GetAsyncKeyState(int v); }'; "
                           "foreach ($v in 0x5B,0x5C,0xA0,0xA1,0xA2,0xA3,0xA4,0xA5) "
                           "{ if ([K]::GetAsyncKeyState($v) -band 0x8000) { '{0:X2}' -f $v } }"],
                          capture_output=True, text=True, timeout=30).stdout.split()
    (out_dir / "modifiers-after.txt").write_text(" ".join(held) + "\n", encoding="utf-8", newline="\n")
    if held:
        bad.append(f"modifier keys still held after the run (VK {held})")
    verdict = "PASS" if not bad else "FAIL: " + "; ".join(bad)
    (out_dir / "verdict.txt").write_text(f"{line}\n{len(reports)} reports\n{verdict}\n", encoding="utf-8", newline="\n")
    print(f"USB FS line: {verdict}  ({line!r}, {len(reports)} reports)")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
