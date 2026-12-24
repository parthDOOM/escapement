# one low-speed USB run, logged: usbls.sh ["more text"]
n=1; while [ -e usb/usb-ls-$n.log ]; do n=$((n+1)); done
L=usb/usb-ls-$n.log; export ESC_WSL_DISTRO=kali-linux
echo "start $(date '+%Y-%m-%d %H:%M:%S')" > $L
if [ -n "$1" ]; then set -- usb "$1"; else set -- usb; fi
timeout 100 powershell.exe -NoProfile -ExecutionPolicy Bypass -File <repo>/fpga/tangprimer25k/bench.ps1 "$@" -Port COM8 </dev/null 2>&1 | tr -d '\r' >> $L
echo "end $(date '+%Y-%m-%d %H:%M:%S')" >> $L; echo "== $L"
