# usbls.sh SECONDS TAG MODULE OPTS MORE: one low-speed USB run with Windows' device events recorded beside it
powershell -NoProfile -ExecutionPolicy Bypass -File usbevents.ps1 $1 "$2" >/dev/null 2>&1 & p=$!
sleep 2
powershell -NoProfile -ExecutionPolicy Bypass -File usbrun.ps1 "$2" "$3" "$5" "$4" </dev/null | grep -E "usbpair:|^USB:|FAIL|PASS|rror"
wait $p; grep "events $2:" log-usb-events.txt | tail -1; tail -1 log-usb-focus.txt
