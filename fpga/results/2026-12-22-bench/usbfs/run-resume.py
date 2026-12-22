from pathlib import Path
import json
import subprocess
import threading

root = Path(__file__).resolve().parent
signal = root / "stage" / "report-go"
assert not signal.exists()
cmd = (
    "import sys, gc; gc.collect(); trace_buffer=bytearray(81920); sys.path.insert(0, '/remote'); "
    "import usbfsrefined; gc.collect(); usbfsrefined.run(trace_buffer)"
)
gui_status = []


def watch():
    with (root / "trace-resume-windows.log").open("w", encoding="utf-8", newline="\n") as out:
        p = subprocess.run(["powershell.exe", "-NoProfile", "-STA", "-File", str(root / "report-window.ps1")],
                           stdout=out, stderr=subprocess.STDOUT, timeout=25,
                           creationflags=subprocess.CREATE_NO_WINDOW)
    gui_status.append(p.returncode)


def run():
    watcher = None
    with (root / "trace-resume-physical.log").open("w", encoding="utf-8", newline="\n") as out:
        with subprocess.Popen(
            ["mpremote", "connect", "COM8", "mount", str(root / "stage"), "exec", cmd],
            text=True, encoding="utf-8", errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        ) as p:
            timer = threading.Timer(245, p.kill)
            timer.start()
            try:
                for line in p.stdout:
                    out.write(line)
                    out.flush()
                    if line.strip() == "READY_FOR_REPORT":
                        watcher = threading.Thread(target=watch)
                        watcher.start()
                    print(line.strip()[:240], flush=True)
                exit_code = p.wait()
            finally:
                timer.cancel()
    if watcher:
        watcher.join()
    if signal.exists():
        signal.unlink()
    gui_log = root / "trace-resume-windows.log"
    if gui_log.exists():
        print(gui_log.read_text(encoding="utf-8", errors="replace"))
    assert exit_code == 0 and gui_status == [0], (exit_code, gui_status)
    r = json.loads(next(row[7:] for row in (root / "trace-resume-physical.log").read_text().splitlines()
                        if row.startswith("RESULT ")))
    assert r["tape"][8] == 1 and r["tape"][0x0c] == 2 and r["tape"][0x1c] == 0xd2
    assert not r["status"]["fault"] and not r["status"]["host_err"] and r["tripwires"] == 0
    print("PASS: Windows enumerated the keyboard, received X down/up, and ACKed both endpoint-1 reports.")


if __name__ == "__main__":
    run()
