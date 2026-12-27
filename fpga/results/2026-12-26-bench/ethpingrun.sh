# ethpingrun.sh NAME PINGS UDPS: the ping bench on the chip and, once the link is up, ping and UDP echo from the laptop
cd <bench>; export ESC_WSL_DISTRO=kali-linux; N=$1; S=${4:-60}
(python ethrun.py ping $N "seconds=$S" > /tmp/$N.txt 2>&1) & p=$!; sleep 21
{ echo "start $(date '+%F %T')"; ping -n $2 -w 1000 169.254.0.42; [ "$3" = 0 ] || python repo/fpga/tangprimer25k/udpecho.py $3; echo "end $(date '+%F %T')"; } 2>&1 | tr -d '\r' > eth/$N-laptop.log; wait $p
grep -E "Received =|intact" eth/$N-laptop.log; grep -E "^eth: received|laptop change" /tmp/$N.txt | cut -c1-300
