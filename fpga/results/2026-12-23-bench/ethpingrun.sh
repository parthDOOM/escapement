# ping and UDP echo while eth_trx answers: ethpingrun.sh N
L=eth/eth-pingudp-laptop-$1.log
python -u ethrun.py ping eth-ping "seconds=95" </dev/null > /tmp/ping.out 2>&1 &
P=$!
for i in $(seq 1 25); do sleep 1; powershell.exe -NoProfile -Command "(Get-NetAdapter Ethernet).Status; (Get-NetIPAddress -InterfaceAlias Ethernet -AddressFamily IPv4 -EA SilentlyContinue).AddressState" | tr -d '\r' | tr '\n' ' ' | grep -q "Up Preferred" && break; done
{ echo "link up and address ready after about $i checks, $(date '+%Y-%m-%d %H:%M:%S')"; ping -n 10 169.254.0.42 | tr -d '\r'; echo; date '+%H:%M:%S udpecho.py 20'; python <repo>/fpga/tangprimer25k/udpecho.py 20 2>&1 | tr -d '\r'; arp -a 169.254.0.42 | tr -d '\r'; } | tee $L
wait $P
