# getiseeds.sh MHZ SEED...: each image, then the contract's I2C controller at that clock
cd <bench>; export PYTHONUTF8=1; m=$1; shift
for s in "$@"; do mpremote connect COM8 soft-reset </dev/null >/dev/null; bash loadfs.sh seeds/$s.fs | grep -o "load.*" | tr '\n' ' '; echo -n "seed $s: "; timeout 40 python diag/getimax.py $m; done | tee -a diag/getiseeds.txt
