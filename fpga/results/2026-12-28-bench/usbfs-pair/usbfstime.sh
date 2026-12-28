# usbfstime.sh usbfs-pair|usbfs-one N: N recordings of 81,920 bytes at 72 MHz of the bus while the laptop polls the idle keyboard, then turns.py
cd <bench>; rm -rf $1/timing; mkdir -p $1/timing
timeout 100 mpremote connect COM8 mount $1/stage exec "import sys, gc; gc.collect(); trace_buffer=bytearray(81920); sys.path.insert(0, '/remote'); import usbfstime; gc.collect(); usbfstime.run(trace_buffer, [0]*$2)" </dev/null 2>&1 | grep -E "TIMED|Error"
mv $1/stage/trace-idle-*.bin $1/timing/; ls $1/timing | wc -l; python turns.py $1/timing | tail -4
