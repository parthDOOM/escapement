"""Records the CAN wire around each frame of the chip on a busy bus and prints the recordings that hold an error flag (six dominant bits or more).
    python diag/canflag.py KBPS FRAMES [three]       the wires of fpga/esp32, the third node running"""
import sys, os, time, json
from pathlib import Path
E=Path(__file__).resolve().parents[1]/"esp32"; sys.path.insert(0,str(E)); sys.argv,argv=[sys.argv[0]],sys.argv
import run
kbps,n=int(argv[1]),int(argv[2]); three="three" in argv
D=E/"build/logs"; run.log=open(D/"canflag.txt","a",encoding="utf-8",newline="\n"); run.OUT=E/"build/flag"; run.OUT.mkdir(exist_ok=True)
a,b=run.ports(); run.esp=esp=run.Esp(b); run.pico=pico=run.Pico(a); third=run.node()
RATE=12_500_000
pico.run(f"espside.RATE={RATE}; s.rec=espside.Rec()")
pico.run('''
def flagrun(s,n,seed,spb,keep):
    import random,time,gc
    from espside import frame,_flag
    h=s.h; hits=0; zero=0; push=espside.bringup.P.plan_mbx_push
    for i in range(n):
        f=frame(seed,i,2); h.mbx_push(0,f[0]<<16|f[2]); h.mbx_push(0,f[3]); c=push(0,f[4])[0]
        if not i&7: gc.collect()
        s.rec.start(); s.x(c); v=s.pop(0,200); s.rec.end(1)
        if v!=1: zero+=1
        g=_flag(s.rec.buf,s.rec.n,(57*spb)//10)
        if g>=0:
            hits+=1
            if hits<=keep:
                b=s.rec.buf; r=[]; last=-1; k=0; m=1<<21
                for j in range(max(0,g-150*spb),min(s.rec.n,g+170*spb)):
                    p=4*j; w=1 if b[p+2]&0x20 else 0
                    if w==last: k+=1
                    else:
                        if last>=0: r.append(k if last else -k)
                        last=w; k=1
                r.append(k if last else -k); s.say(flag=g,at=i,id=f[0],dlc=f[2],ack=v,runs=r)
        if not i%500: s.say(done=i,hits=hits)
    s.say(flags=hits,zero=zero,of=n)
''')
sa,sb=60+kbps//250,70+kbps//250
pico.run(f"s.open('canlu_{kbps}_wire',False,start=False)"); third(f"open {kbps} {sa} {sb}"); esp.cmd(f"canopen {kbps} share 25 25 {sa} 2"); pico.run("s.h.start()"); esp.cmd(f"cantx {sb} 1000000 0 3 1")
if three: third(f"tx {sb+9} 1000000")
pico.run(f"flagrun(s,{n},{sa},{RATE//(1000*kbps)},30)"); esp.cmd("off"); third("stat","job"); third(f"open {kbps} 0 0"); pico.run("s.close()")
