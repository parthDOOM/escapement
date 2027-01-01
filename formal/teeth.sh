#!/usr/bin/env bash
# The proofs' teeth (docs/04-VERIFICATION.md): each tooth plants a known bug in a copy of
# src/ and runs the proof that must catch it. A tooth bites when its edit applied exactly once
# and the proof FAILS; a proof that passes with the bug in place shows nothing.
#
#   bash formal/teeth.sh [NAME ...]       (default: every tooth; needs sby, as make formal)
#
#   l2-late      v1.6 L2: the boundary flag registered a cycle late          esc_line.sby bmc
#   l2-cell      v1.6 L2: the pin value from the current cell, not the next  esc_line.sby bmc
#   l2-prefix    v1.6 L2: the first bit from the prefix's other end          esc_line.sby bmc
#   t1-reload    T1: a cell's timer restarts at 2, so every cell is a tick short   esc_line.sby bmc
#   t1-alpha     T1: a packet's first boundary starts with alpha 128, not 0      esc_line.sby bmc
#   t2-stuff     T2: with any, the stuff bit repeats the run's bit             esc_line.sby bmc
#   t2-crc       T2: the CRC sent from its other end                          esc_line.sby bmc
#   t3-sample    T3: the bit timer samples at B + S + 1                       esc_line.sby bmc
#   t3-nrzi      T3: NRZI decoding inverted                                   esc_line.sby bmc
#   t3-wrap      T3: the cell decoder's strobe test back in 12 bits (the 2026-11-29 fix undone)  esc_line.sby bmc
#   t4-stuff     T4: a receive's stuffing run starts at 1, so the first stuff bit is expected a bit early  esc_line.sby bmc
#   t4-hunt      T4: the sync hunt needs two 1s in a row for every strobe, not only the cell decoder  esc_line.sby bmc
#   t5-addr      T5: a received word written one tape word too far                  esc_line.sby bmc
#   t6-crc       T6: the receive CRC with polynomial bit 31 flipped                 esc_line.sby bmc
#   t6-cause     T6: SE0 and NOSYNC swapped in the end-of-packet cause             esc_line.sby bmc
#   t6-kill      3.4.1 T5: a fault or stop clears the status count                 esc_line.sby bmc
#   t6-off       3.4.1 T6: LINE OFF sets the status cause to VIOL                  esc_line.sby bmc
#   t9-kill      3.4.1 T8/T9: a fault or stop clears crc                          esc_line.sby bmc
#   l4-cancel    L4: an OFF in PEND forgets that the SEND's LINE entry is still queued  esc_line.sby bmc
#   e4-ret       E4: a SAMPLE that retires counts as a LINE entry                  esc_ctx.sby kind
#   s5-pins, s5-line, s5-mon  S5: a context restart leaves the context's pins driven, its line
#                unit configured, its bus monitor owned                        split_bmc.py faulted, restart
#   i-send-cxl   a SEND does not wait for a cancelled SEND's entry                 esc_core.sby isa
#   i-hand-luv, i-hand-mon, i-hand-lu  7.7, 7.8: a wrong operand, or the wrong operation, handed to
#                the line unit or the monitor                                  esc_core.sby isa_hand
#   i-tpast      7.3: WAITT, WAITP and GETL forget that the timer has passed        esc_core.sby isa
#   i-tkeep      7.3: a GETL's tick, or a small step from a tick long past, not kept passed  esc_core.sby isa
#   t7-read      T7: a CONFIG reads W2 a cycle early (c+7, not c+8)               esc_line.sby bmc
#   t8-idle      T8: a CONFIG's completion drives the claimed pins with oe = 1, ignoring idle_drive  esc_line.sby bmc
#   t9-wire      T9: the CRC job's wire-flag result taken from the CRC before its last bit  esc_line.sby bmc
#   f-glitch     3.4.1 T3: the four-tick receiver's crossover filter off             esc_line.sby bmc
#   f-period     3.4.1 T3: the four-tick receiver's bits last the cell period (2), not 4  esc_line.sby bmc
#   f-idlep      3.4.1 T3: its idle test counts cell periods, not receive periods     esc_line.sby bmc
#   f-hist0      3.4.1 T3: its pin history does not start from the pins at the RECV  esc_line.sby bmc
#   f-se0end     3.4.1 T6: the end of SE0 read through the filter, a tick late        esc_line.sby bmc
#   f-eopj       3.4.1 T6: no VIOL when SE0 does not return to J                     esc_line.sby bmc
#   t5-wait     T5/T6: the v3.4 fix undone: a receive ending before a word's write goes idle  esc_line.sby kind (scored on the induction failure, below)
#   t2-count    3.4.1 T2: the monitor's count wraps at 512 instead of stopping at 511  esc_line.sby kind (scored on the induction failure, below)
#   cfg-sel      v2 sel_def: the one-hot owner register stuck at context 0    esc_line.sby bmc
#   cfg-early    v2 cfg_pre: the CONFIG fault terms sampled at step 0 only    esc_line.sby bmc
#   ni-stop      v1.7 NI: any context's CTX_STOP holds every context's commit  esc_ni_ind.sby base
#   bmc-s3       v1.7 S3: both 2026-11-10 restart bugs put back                    split_bmc.py, depth 8
#   c6-grant     v2 C6: a live write takes the store port at once (G1)       esc_top.sby prove
#   c6-page      v2 C6: IMEM_PAGE moves the page under a waiting word (P1)   esc_host.sby prove
#   c6-wait      v2 C6: imem_free only ever in slot 0 (the 4-cycle wait)     split_bmc.py, depth 12
#   h-status .. h-wait  X1..X11, the host interface against its spec model, one tooth
#                per command class: the status byte's bits 6 and 5 swapped; an unknown command
#                leaves host error clear; a tape word arriving in its send cycle counted as
#                fetched; READ_DBG's sel[4] dropped (X1); START taken while running (X2);
#                CTX_START restarting a RUNNING context (X3); IRQ_CLEAR from the mask's high
#                nibble (X4); MBX_POP popping an empty mailbox (X5); TAPE_ACK's rptr inverted
#                (X6); a stopped WRITE_IMEM stepping 2 words; IMEM_PAGE inverted (X7); no tape
#                write while stopped (X8); ctx_enable from WRITE_CFG's high nibble (X9); a
#                granted live word left waiting (X10); H1's fix undone at the address byte
#                (h-refuse) and at a refused word (h-refuse2) (X7)  esc_host_check.sby x1 .. x10
#   h-rst        3.4.1 X9: ctx_enable 1 after reset, not 0                   esc_host_check.sby x9
#   m-keep       v3 M3: MON's keep bit ignored (a clear rewrites a rule)      esc_mon.sby kind
#   m-count      v3 M1: the interval counter starts at 0 (the off-by-one)    esc_mon.sby kind
#   m-dq         v3 M7: the rule latches' shared write word drops a bit      esc_mon.sby kind
#   c5-level     C5: a record's levels from prev, not the record's tick        esc_cap.sby bmc
#   c7-epoch     C7: the epoch marker at tick mod 2^24 == 1                   esc_cap.sby bmc
#   c8-busy      C8: the drain ignores a busy port                            esc_cap.sby bmc
#   c9-ovt       C9: ovf_tick a tick late                                     esc_cap.sby bmc
#   c10-hold     C10: the stream hold tests ptr + 1, not the successor        esc_cap.sby bmc
#   c10-ack      C10: the host's acknowledge wins over an arming CAPT          esc_cap.sby bmc
#   c11-supp     C11: a CAPT does not suppress generation at its edge         esc_cap.sby bmc
#   c12-stop     C12: no drain after stop                                     esc_cap.sby bmc
#   c13-host     C13: the core's busy input to the unit misses the host write  split_bmc.py capio, depth 16
#   m8-pin13 .. m13-read  v3.3 M8-M13, the monitor against its spec model: pin 13 has a rise
#                every cycle, early at cnt <= MIN, late at MAX + 1, no disarm on a late
#                violation, nv not counting late violations, the record's interval from
#                rule 0, a clear losing to a violation at its edge, GETM's valid and late
#                bits swapped  esc_mon.sby kind (m12-clear: bmc, since it needs a record and
#                a second violation at a clear's edge, deeper than kind's base case)
#   m13-body     3.4.1 M13: a clear reloads the record's late, rule and interval  esc_mon.sby bmc
#   m13-tick     M13: a record taken at a clear's edge, which moves GETM 2's tick (3.4
#                review)  esc_mon.sby bmc (a record, a clear, then a clear meeting a violation)
#   m-own-read   v3: GETM 0/1 read the monitor for any context                esc_ni_ind.sby kind (scored on the induction failure, below)
#   m-own-mon    v3: a MON of another context than the monitor's owner completes  split_bmc.py, depth 12
#   ni-units     3.4 (D-81): the unit NI proof without its claim assumption    esc_ni_units.sby tooth (scored on the induction failure, as m-own-read)
#   r1-bankb     R1: bank B's logical pins mapped one physical pin up        split_bmc.py, depth 12
#   r2-send      R2: SEND admitted from a context that does not own the line unit  split_bmc.py, depth 24
#   ff-stop      3.4.1 FF: D-83 undone in the first-fault record (a CONFIG whose owner is stopped records)  split_bmc.py ffrec, depth 24
#   ff-low       3.4.1 FF: the higher-numbered context's fault recorded when two meet  split_bmc.py ffrec, depth 24
#   p-guard      D-73: a context parked while a live write may be in flight  esc_core.sby park_bmc
#   e-stage      D-74: the held X select loaded from the wrong stage (p2v)   esc_core.sby ahead
#   mh-stop      M: the monitor evaluates at the stop edge (.run(run))       esc_core.sby monh
#   mh-late      M: the record's tick loaded a cycle late                     esc_core.sby monh_bmc
#   mh-hold      M: the record's tick reloaded at every violation             esc_core.sby monh_bmc
#   mh-start     3.4.1 M15: the record's tick reloaded at a start              esc_core.sby monh_bmc
#   mh-clr       3.4.1 M15: the record's tick reloaded at a MON clear          esc_core.sby monh_bmc
#   c-cm .. c-fi D-75: a gated context bank's enable misses a term            esc_ctx.sby kind
#   c-hq         4.0: the head's copy is not reloaded at a retirement         esc_ctx.sby kind
#   c-st         4.0: a slot's state bank misses the host's mailbox pop          esc_ctx.sby kind
#   g-now .. g-hsmp  4.0: a gated bank of the core (counter, pins, digest's copy, understudy, commit
#                record, half-tick samples) misses a term or opens on a wrong one  esc_gate.sby kind
#   pn-late .. pn-view  4.0: the pin registers against sec. 5 and 9.1: the lead's pins a tick early, the
#                driver changing to a context that is not live, levels left out of the difference flag, a
#                claimed pin driven, a pin moving after the stop, an understudy's inputs of this cycle
#                esc_pins.sby bmc
#   y-lead, y-mute  4.0 Y10: which STT of a pair with an understudy is written   esc_core.sby tape
#   y-busy, y-win  4.0 Y11: a swap in the middle of an event                      esc_core.sby tape
#   h-swap       4.0 X11: CTX_SWAP taken for a pair without an understudy        esc_host_check.sby x11
#   un-now .. un-pads  4.0: an understudy that does not keep step, or pads that show it   esc_under.sby kind2
#   nu-drive, nu-end   4.0: the lead's DRIVE or its end reaches the understudy's pins   esc_under_ni.sby kind
#   nr-drive, nr-end   4.0: the understudy's DRIVE or its end reaches the lead's pins   esc_under_rev.sby lu
#   un-uend      4.0: a store that the lead makes at the edge at which the understudy, driving, ends is not written
#                esc_under.sby kind2
#   tx-pol .. tx-w4    4.0 T1, T2, T8, L2: a transmit on a peer's clock          esc_line.sby kind
#   l-fs         4.0 T8: rxs = 3 taken with other settings than full speed's       esc_line.sby kind
#   e-dir, e-geti  3.4.1 E1: a SAMPLE's bit order swapped, GETI not clearing ish  esc_ctx.sby kind
#   d-x, d-f     D-76: a pipeline bank loads on the wrong stage's valid bit   esc_core.sby ahead
#   y-prio       Y3: the port's address mux puts an LDT/STT before the line unit   esc_core.sby tape_bmc
#   y-drop       Y3/Y4: a drain does not wait for an LDT/STT (its record is lost)   esc_core.sby tape_bmc
#   y-late       Y8: the host takes a fetched word in its grant cycle, a cycle early  esc_host.sby tape
#   y-hdrain     Y3/Y4: a drain does not wait for a host write (the write is lost)  esc_core.sby tape_bmc
#   y-cmd        3.4.1 Y5: tape_busy low for a SEND or LINE that reads nothing   esc_core.sby tape_bmc
#   y-edge       3.4.1 Y5: tape_busy low at a start or stop edge with an access due  esc_core.sby tape_bmc
#   i-add-c .. i-ret-pc  ISA: one wrong result per spike instruction (ADD's C, SHR's C one
#                bit off, DJNZ's lc saturating, JZ on C, CALL's lr, RET to lr+1)  esc_core.sby isa
#   i-sub-c .. i-rsv      ISA tier 1: SUB's borrow, CMP leaving Z, MOVHI's low half, AND, the
#                immediates sign-extended, SHL's C, LDSH's source, JNC, LDLC, IRQ's code, an
#                unlisted opcode legal, and a reserved R bit ignored  esc_core.sby isa
#   i-ff-tick   ISA: a first-fault timestamp off by one  esc_core.sby isa_ff_tick_bmc
#   i-rdtime .. i-grid  ISA tier 2: RDTIME's tick, SETT's source, ADDT sign-extended, WAITT not
#                done at tmr, HALT ignoring each of its two conditions, HALT's PC, the paired
#                HALT's 2-tick retry  esc_core.sby isa
#   i-full .. i-minlead  ISA tier 3: the full test off by one, a mask of 1 refused as empty, a
#                claimed pin driven, ORDER skipped for a single entry, PAST's subcode, EMITX's C
#                and shift, EMITR's byte, a DRIVE's oe bit 0, a dropped SEND's Z, wait_full and
#                min_lead  esc_core.sby isa
#   dg-poly .. dg-rd16  D: the execution digest against sec. 10.1 (formal/esc_digest_check.v): a
#                wrong polynomial tap, a fold at the stop edge, a field dropped (the LDT value,
#                the outcome), oe and out swapped, pc[8] dropped (span), bank B folded raw
#                (released = 0x1F), only uio compared for an output change (16 flops), the
#                previous outputs kept over a start, every edge folded, select 16 off by an
#                edge  esc_core.sby dg_bmc (a failure from reset, depth 12)
#   dg-rst       3.4.1 DG3: dg 0 after reset, not 0xFFFFFFFF                esc_core.sby dg_bmc
# Prints one line per tooth; exit status 1 if any tooth did not bite.
#
# TEETH_SHARD=K/N (with no names): every N-th tooth, from the K-th, in the order this file
# lists them (the plain teeth, then the ISA and digest ones, then the scripted ones below).
# CI runs the teeth as six shards side by side (.github/workflows/formal.yaml).
set -u
cd "$(dirname "$0")/.."
REPO=$PWD
W=$(mktemp -d "${TMPDIR:-/tmp}/escteeth.XXXXXX")
[ -n "${TEETH_KEEP:-}" ] && echo "work dir: $W (kept)" || trap 'rm -rf "$W"' EXIT
fail=0

# tooth NAME FILE SED PLANTED_REGEX SBY TASK TIMEOUT_S
tooth() {
  local name=$1 file=$2 expr=$3 pat=$4 sby=$5 task=$6 to=$7 d="$W/$1"
  if [ -n "$SEL" ] && ! [[ " $SEL " == *" $name "* ]]; then return; fi
  mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  local before after
  before=$(grep -c -- "$pat" "$d/src/$file")
  sed -i "$expr" "$d/src/$file"
  after=$(grep -c -- "$pat" "$d/src/$file")
  if [ $((after - before)) -ne 1 ]; then
    printf "NO-BITE %-10s the edit applied %d times (expected once): %s\n" "$name" $((after - before)) "$expr"
    fail=1; return
  fi
  local s; s=$(date +%s)
  (cd "$d/formal" && timeout "$to" sby -f "$sby" "$task") > "$d/sby.log" 2>&1
  local done; done=$(grep -E 'DONE \(' "$d/sby.log" | tail -1 | sed 's/.*DONE/DONE/')
  # the step and the assertion that failed: a tooth must fail on an assertion, not on an error
  local step why
  step=$(grep -oE 'Checking assertions in step [0-9]+|failed in frame [0-9]+|Output [0-9]+ of miter .* was asserted in frame [0-9]+' "$d/sby.log" | tail -1 | grep -oE '[0-9]+$')
  # (a FAIL is the base case's or the bounded check's counterexample: in a prove task a failed
  # induction step logs its own assertion, often first, which is not the one the bug broke)
  why=$(grep -v '\.induction: ' "$d/sby.log" | grep -oE 'Assert failed in [^ ]+ [^ ]+' | head -1)
  if [[ "$done" == "DONE (FAIL"* && -n "$why$step" ]]; then
    why="step ${step:-?}, ${why:-a failed assertion}"
    printf "BITES   %-10s %s in %ss: %s\n" "$name" "$done" $(( $(date +%s) - s )) "$why"
  else
    printf "NO-BITE %-10s %s in %ss (the proof did not fail on the planted bug)\n" "$name" "${done:-no verdict}" $(( $(date +%s) - s ))
    tail -5 "$d/sby.log"; fail=1
  fi
}
SEL="${*:-}"
all_teeth() {             # every tooth in this file, by name
  grep -oE '^(tooth|y10_tooth|ind_tooth|isa_tooth|dg_tooth|ff_tooth|s5_tooth) +[a-z0-9-]+' "$REPO/formal/teeth.sh" | awk '{print $2}'
  grep -oE '\*" [a-z0-9-]+ "\*' "$REPO/formal/teeth.sh" | tr -d '*" '
}
for t in $SEL; do         # a name that is no tooth would run nothing and "bite"
  all_teeth | grep -qxe "$t" || { echo "teeth.sh: no tooth named $t" >&2; exit 2; }
done
if [ -z "$SEL" ] && [ -n "${TEETH_SHARD:-}" ]; then
  k=${TEETH_SHARD%/*} n=${TEETH_SHARD#*/}
  SEL=$(all_teeth | awk -v k="$k" -v n="$n" '(NR - 1) % n == k - 1' | tr '\n' ' ')
  echo "shard $TEETH_SHARD: $(echo $SEL | wc -w) teeth"
  [ -n "${SEL// /}" ] || { echo "teeth.sh: shard $TEETH_SHARD holds no tooth" >&2; exit 2; }
fi

tooth l2-late   esc_line.v 's/dq_go <= tb_n;/dq_go <= tb_hit;/' 'dq_go <= tb_hit;' esc_line.sby bmc 3600
tooth l2-cell   esc_line.v "s/levels(sk, lv, cel + 3'd1, c_p0/levels(sk, lv, cel, c_p0/" 'levels(sk, lv, cel, c_p0' esc_line.sby bmc 3600
tooth l2-prefix esc_line.v '/pbx_v *=/s/(c_lsb ? c_pre\[0\] : c_pre\[7\])$/(c_lsb ? c_pre[7] : c_pre[0])/' 'c_pre\[7\] : c_pre\[0\])$' esc_line.sby bmc 3600
tooth t1-reload esc_line.v "/if (tx_cb) begin/,+1 s/el <= 12'd1; xtick <= 1'b0; acc <= acc_nx;/el <= 12'd2; xtick <= 1'b0; acc <= acc_nx;/" "el <= 12'd2; xtick <= 1'b0; acc <= acc_nx;" esc_line.sby bmc 3600
tooth t1-alpha  esc_line.v "s/acc <= tx_start ? acc_go : acc_nx;/acc <= tx_start ? acc_go + 9'd128 : acc_nx;/" "acc_go + 9'd128" esc_line.sby bmc 3600
tooth t2-stuff  esc_line.v "s/wire sb  = c_any \& ~rb;/wire sb  = c_any \& rb;/" "wire sb  = c_any & rb;" esc_line.sby bmc 3600
tooth t2-crc    esc_line.v "s/wire        b_crc  = crcx\[~pos\[4:0\]\];/wire        b_crc  = crcx[pos[4:0]];/" "b_crc  = crcx\[pos\[4:0\]\];" esc_line.sby bmc 3600
tooth t3-sample esc_line.v "s/: (~(rs | rx_bnd) \& (el == c_S)));/: (~(rs | rx_bnd) \& (el == c_S + 12'd1)));/" "(el == c_S + 12'd1)));" esc_line.sby bmc 3600
tooth t3-nrzi   esc_line.v "s/c_nrzi ? (rx_x == lv) : rx_x;/c_nrzi ? (rx_x != lv) : rx_x;/" "c_nrzi ? (rx_x != lv) : rx_x;" esc_line.sby bmc 3600
tooth t3-wrap   esc_line.v "s/wire \[12:0\] t_edge = {1'b0, el} + ((e1 | ~c_both) ? 13'd1 : 13'd2);/wire [12:0] t_edge = {1'b0, el + ((e1 | ~c_both) ? 12'd1 : 12'd2)};/" "t_edge = {1'b0, el + ((e1" esc_line.sby bmc 3600
tooth t4-stuff  esc_line.v "s/rn <= 4'd0; rb <= 1'b0; hunt <= c_skip;/rn <= 4'd1; rb <= 1'b0; hunt <= c_skip;/" "rn <= 4'd1; rb <= 1'b0; hunt <= c_skip;" esc_line.sby bmc 3600
tooth t4-hunt   esc_line.v "s/hunt \&\& db \&\& (!cel_rx || pb)) hunt <= 1'b0;/hunt \&\& db \&\& pb) hunt <= 1'b0;/" "hunt && db && pb) hunt" esc_line.sby bmc 3600
tooth t5-addr   esc_line.v "s/wa_q <= rx_wi9\[7:0\]; end/wa_q <= rx_wi9[7:0] + 8'd1; end/" "wa_q <= rx_wi9\[7:0\] + 8'd1; end" esc_line.sby bmc 3600
tooth t6-crc    esc_line.v "s/crc <= crc_nx(crc, db, c_poly);/crc <= crc_nx(crc, db, c_poly ^ 32'h80000000);/" "crc_nx(crc, db, c_poly ^ 32'h80000000)" esc_line.sby bmc 3600
tooth t6-cause  esc_line.v "s/eop_cause = (hunt \& ~dec) ? SE0 : hunt ? NOSYNC/eop_cause = (hunt \& ~dec) ? NOSYNC : hunt ? SE0/" "(hunt & ~dec) ? NOSYNC : hunt ? SE0" esc_line.sby bmc 3600
# T5/T6 (3.4.1): a job ended by a fault or stop (kill) or by OFF keeps its status (s.6.6)
tooth t6-kill   esc_line.v "s/      mode <= IDLE; req <= 1'b0; reqn <= 1'b0; fin <= 1'b0; conf <= 1'b0; ld <= 1'b0;/      mode <= IDLE; req <= 1'b0; reqn <= 1'b0; fin <= 1'b0; conf <= 1'b0; ld <= 1'b0; count <= 14'd0;/" "ld <= 1'b0; count <= 14'd0;" esc_line.sby bmc 3600
tooth t9-kill   esc_line.v "s/      mode <= IDLE; req <= 1'b0; reqn <= 1'b0; fin <= 1'b0; conf <= 1'b0; ld <= 1'b0;/      mode <= IDLE; req <= 1'b0; reqn <= 1'b0; fin <= 1'b0; conf <= 1'b0; ld <= 1'b0; crc <= 32'd0;/" "ld <= 1'b0; crc <= 32'd0;" esc_line.sby bmc 3600
tooth t6-off    esc_line.v "s/        mode <= IDLE; conf <= 1'b0; req <= 1'b0; fin <= 1'b0; eopw <= 1'b0;/        mode <= IDLE; conf <= 1'b0; req <= 1'b0; fin <= 1'b0; eopw <= 1'b0; cause <= VIOL;/" "eopw <= 1'b0; cause <= VIOL;" esc_line.sby bmc 3600
tooth l4-cancel esc_line.v "s/else if (op_off \& (mode == PEND))  cxl <= 1'b1;/else if (op_off \& (mode == PEND))  cxl <= 1'b0;/" "(mode == PEND))  cxl <= 1'b0;" esc_line.sby bmc 3600
tooth e4-ret    esc_ctx.v "s/assign     o_line_ret = ret_ok \& (h_kind == K_LINE);/assign     o_line_ret = ret_ok \& (h_kind != K_DRIVE);/" "o_line_ret = ret_ok & (h_kind != K_DRIVE)" esc_ctx.sby kind 3600
tooth t7-read   esc_line.v "s/wire        cfg_rd   = cfg_on \& ((el == 12'd3) | (el == 12'd7)/wire        cfg_rd   = cfg_on \& ((el == 12'd3) | (el == 12'd6)/" "(el == 12'd3) | (el == 12'd6)" esc_line.sby bmc 3600
tooth t8-idle   esc_line.v "s/\& n_cl; drv_oe = buf_q\[18\];/\& n_cl; drv_oe = 1'b1;/" "n_cl; drv_oe = 1'b1;" esc_line.sby bmc 3600
tooth t9-wire   esc_line.v "s/crc_xw   = crc_on ? crc_b\[31:16\] : crc_start/crc_xw   = crc_on ? crc[31:16] : crc_start/" "crc_on ? crc\[31:16\] : crc_start" esc_line.sby bmc 3600
# 3.4.1: the four-tick NRZI receiver (USB full speed, rxs = 3, docs/11 sec. 6.6)
tooth f-glitch  esc_line.v "s/wire        pair_glitch = ~^pair_prev/wire        pair_glitch = 1'b0 \& ~^pair_prev/" "pair_glitch = 1'b0 & ~^pair_prev" esc_line.sby bmc 3600
tooth f-period  esc_line.v "s/wire        rx_bnd  = fast_rx ? (el == 12'd4) : tb_hit;/wire        rx_bnd  = tb_hit;/" "rx_bnd  = tb_hit;" esc_line.sby bmc 3600
tooth f-idlep   esc_line.v "s/if (el == rx_P) begin el <= 12'd1;/if (el == c_P) begin el <= 12'd1;/" "if (el == c_P) begin el <= 12'd1;" esc_line.sby bmc 3600
tooth f-hist0   esc_line.v "s/pair_old <= op_recv ? pair_raw : pair_prev;/pair_old <= pair_prev;/" "pair_old <= pair_prev;" esc_line.sby bmc 3600
tooth f-se0end  esc_line.v "s/wire        e_eop  = (rx_go \& eopw \& (~se0 |/wire        e_eop  = (rx_go \& eopw \& (~rx_se0 |/" "eopw & (~rx_se0 |" esc_line.sby bmc 3600
tooth f-eopj    esc_line.v "s/wire        bad_eop = fast_rx \& (~x | view\[c_n\]);/wire        bad_eop = 1'b0;/" "bad_eop = 1'b0;" esc_line.sby bmc 3600
tooth cfg-sel   esc_line.v "s/sel <= 4'd1 << op_ctx;/sel <= 4'd1;/" "sel <= 4'd1; end" esc_line.sby bmc 3600
tooth cfg-early esc_line.v "s/    else if (!lu_hold) {own_bad_q, v_norm_q, v_ext_q, v_fs_q, w3x_q} <=/    else if (!lu_hold \&\& el == 12'd0) {own_bad_q, v_norm_q, v_ext_q, v_fs_q, w3x_q} <=/" "!lu_hold && el == 12'd0) {own_bad_q" esc_line.sby bmc 3600
tooth ni-stop   esc_core.v 's/& ~ctx_stop\[cctx\];/\& ~(|ctx_stop);/' '& ~(|ctx_stop);' esc_ni_ind.sby base 10800
tooth c6-grant  project.v 's/assign     imem_wgnt = imem_wpend & (core_imem_free | ~running);/assign     imem_wgnt = imem_wpend;/' 'imem_wgnt = imem_wpend;' esc_top.sby prove 600
tooth c6-page   escapement_host.v "s/C_IMEM_PAGE: if (idx == 5'd1 \&\& wslot) mem_page <= rx_byte\[1:0\];/C_IMEM_PAGE: if (idx == 5'd1) mem_page <= rx_byte[1:0];/" "C_IMEM_PAGE: if (idx == 5'd1) mem_page <= rx_byte" esc_host.sby prove 1800
# X1..X11 (formal/esc_host_check.sby): one tooth per command class; each runs the task
# that keeps only its own X property (x1 .. x11), so a bite is that property failing.
tooth h-status  escapement_host.v "s/wire \[7:0\] status = {running, |irq_pending, fault_valid, host_err, VERSION};/wire [7:0] status = {running, fault_valid, |irq_pending, host_err, VERSION};/" "{running, fault_valid, |irq_pending" esc_host_check.sby x1 1800
tooth h-swap    escapement_host.v 's/running \&\& ctx_under\[rx_byte\[4\]\] \&\& ctx_enable/running \&\& ctx_enable/' 'running && ctx_enable\[{rx_byte\[4\]' esc_host_check.sby x11 1800
tooth h-err     escapement_host.v "s/default: begin host_err <= 1'b1; cmd <= C_IGNORE; end/default: begin cmd <= C_IGNORE; end/" "default: begin cmd <= C_IGNORE; end" esc_host_check.sby x1 1800
tooth h-read    escapement_host.v "s/wire       stale = (cmd == C_READ_TAPE) \& (tape_req | gnt_d);/wire       stale = (cmd == C_READ_TAPE) \& tape_req;/" "stale = (cmd == C_READ_TAPE) & tape_req;" esc_host_check.sby x1 1800
tooth h-dbg     escapement_host.v "s/dbg_sel <= {rx_byte\[6\], rx_byte\[3:0\]};/dbg_sel <= {1'b0, rx_byte[3:0]};/" "dbg_sel <= {1'b0, rx_byte" esc_host_check.sby x1 1800
tooth h-start   escapement_host.v "s/C_START: if (running) host_err <= 1'b1; else start <= 1'b1;/C_START: start <= 1'b1;/" "C_START: start <= 1'b1;" esc_host_check.sby x2 1800
tooth h-cstart  escapement_host.v "s/if (running \&\& (rx_byte\[3:0\] \& (~ctx_enable | ctx_run)) == 4'd0)/if (running \&\& (rx_byte[3:0] \& ~ctx_enable) == 4'd0)/" "(rx_byte\[3:0\] & ~ctx_enable) == 4'd0)" esc_host_check.sby x3 1800
tooth h-irq     escapement_host.v "s/C_IRQ_CLEAR: if (idx == 5'd1) irq_clear <= rx_byte\[3:0\];/C_IRQ_CLEAR: if (idx == 5'd1) irq_clear <= rx_byte[7:4];/" "irq_clear <= rx_byte\[7:4\];" esc_host_check.sby x4 1800
tooth h-mbx     escapement_host.v "s/if (idx == 5'd1 \&\& !mbx_tx_empty\[rx_byte\[1:0\]\]) mbx_tx_pop/if (idx == 5'd1) mbx_tx_pop/" "if (idx == 5'd1) mbx_tx_pop" esc_host_check.sby x5 1800
tooth h-ack     escapement_host.v "s/C_TAPE_ACK, C_CTX_SWAP: if (idx == 5'd1) tape_ack_v <= rx_byte;/C_TAPE_ACK, C_CTX_SWAP: if (idx == 5'd1) tape_ack_v <= ~rx_byte;/" "tape_ack_v <= ~rx_byte;" esc_host_check.sby x6 1800
tooth h-wimem   escapement_host.v "s/if (mem_we) mem_addr <= mem_addr + 8'd1;/if (mem_we) mem_addr <= mem_addr + 8'd2;/" "if (mem_we) mem_addr <= mem_addr + 8'd2;" esc_host_check.sby x7 1800
tooth h-page    escapement_host.v "s/C_IMEM_PAGE: if (idx == 5'd1 \&\& wslot) mem_page <= rx_byte\[1:0\];/C_IMEM_PAGE: if (idx == 5'd1 \&\& wslot) mem_page <= ~rx_byte[1:0];/" "mem_page <= ~rx_byte" esc_host_check.sby x7 1800
tooth h-wtape   escapement_host.v "s/if (!running) mem_we <= 1'b1;/if (!running \&\& cmd != C_WRITE_TAPE) mem_we <= 1'b1;/" "if (!running && cmd != C_WRITE_TAPE) mem_we" esc_host_check.sby x8 1800
tooth h-cfg     escapement_host.v "s/5'd1: ctx_enable       <= rx_byte\[3:0\];/5'd1: ctx_enable       <= rx_byte[7:4];/" "ctx_enable       <= rx_byte\[7:4\];" esc_host_check.sby x9 1800
# 3.4.1 (review): "All configuration bytes and host error are 0 after reset"; the model had read
# bytes 1-9 as having no reset value, and this passed
tooth h-rst     escapement_host.v "s/ctx_enable <= 4'd0; entry_pcs <= 32'd0; pin_owned <= 13'd0;/ctx_enable <= 4'd1; entry_pcs <= 32'd0; pin_owned <= 13'd0;/" "ctx_enable <= 4'd1; entry_pcs <= 32'd0;" esc_host_check.sby x9 1800
tooth h-wait    escapement_host.v "s/if (imem_wgnt) begin imem_wpend <= 1'b0;/if (imem_wgnt) begin imem_wpend <= imem_wpend;/" "imem_wpend <= imem_wpend;" esc_host_check.sby x10 1800
tooth h-refuse  escapement_host.v "s/else begin host_err <= 1'b1; cmd <= C_IGNORE; end$/else host_err <= 1'b1;/" "else host_err <= 1'b1;$" esc_host_check.sby x7 1800
tooth h-refuse2 escapement_host.v "s/else begin host_err <= 1'b1; cmd <= C_IGNORE; end   \/\/ the tape during a run; a word/else host_err <= 1'b1;   \/\/ the tape during a run; a word/" "else host_err <= 1'b1;   // the tape during a run" esc_host_check.sby x7 1800
tooth m-keep    esc_mon.v 's/wr    = ~start \& mon_we \& ~mon_a\[16\];/wr    = ~start \& mon_we;/' 'wr    = ~start & mon_we;' esc_mon.sby kind 600
# m-dq: the latch banks' shared write word drops a bit (only M7, esc_lreg's contract, sees it: the logic
# proofs model each bank as the enable flip-flop it replaces)
tooth m-dq      esc_mon.v "s/\.d(cfg_d), \.q(cfg_q)/.d({cfg_d[CW-1:1], 1'b0}), .q(cfg_q)/" "cfg_d\[CW-1:1\], 1'b0" esc_mon.sby kind 600
tooth m-count   esc_mon.v "s/cnt_d = {{(W-1){1'b0}}, 1'b1}; end/cnt_d = {W{1'b0}}; end/" 'cnt_d = {W{1.b0}}; end' esc_mon.sby kind 600
# C5-C13: the capture unit against its spec model (esc_cap.sby: C5, C7-C12; C6 is live reload's)
tooth c5-level  esc_cap.v 's/wire \[31:0\] rec     = {sync, now\[23:0\]};/wire [31:0] rec     = {prev, now[23:0]};/' 'rec     = {prev, now' esc_cap.sby bmc 600
tooth c7-epoch  esc_cap.v "s/epoch    = (now\[23:0\] == 24'd0);/epoch    = (now[23:0] == 24'd1);/" "(now\[23:0\] == 24'd1)" esc_cap.sby bmc 600
tooth c8-busy   esc_cap.v "s/(n != 2'd0) \& ~busy \& ~start/(n != 2'd0) \& ~start/" "(n != 2'd0) & ~start" esc_cap.sby bmc 600
tooth c9-ovt    esc_cap.v "s/? 32'd0 : now), .q(ovf_tick)/? 32'd0 : now + 32'd1), .q(ovf_tick)/" "now + 32'd1), .q(ovf_tick)" esc_cap.sby bmc 600
tooth c10-hold  esc_cap.v "s/held     = stream \& (ptr_nxt == rptr)/held     = stream \& (ptr_inc == rptr)/" "stream & (ptr_inc == rptr)" esc_cap.sby bmc 600
tooth c10-ack   esc_cap.v "s/.d(start ? 8'd0 : arm ? capt_v\[7:0\] : ack_v), .q(rptr)/.d(start ? 8'd0 : ack ? ack_v : capt_v[7:0]), .q(rptr)/" "ack ? ack_v : capt_v\[7:0\]" esc_cap.sby bmc 600
tooth c11-supp  esc_cap.v "s/~set_full \& ~capt_we \&/~set_full \&/" "~stop & ~set_full &$" esc_cap.sby bmc 600
tooth c12-stop  esc_cap.v "s/~stop \& ~held;/~stop \& ~held \& run;/" "~held & run;" esc_cap.sby bmc 600
# M8-M13 (v3.3): each a bug that M1-M7 do not see; the spec model (esc_mon_ref.v) must
tooth m8-pin13  esc_mon.v "s/rise = {3'd0, psync/rise = {3'd1, psync/" "rise = {3'd1, psync" esc_mon.sby kind 600
tooth m9-early  esc_mon.v 's/(cnt\[g\] < mn)/(cnt[g] <= mn)/' '(cnt\[g\] <= mn)' esc_mon.sby kind 600
tooth m9-late   esc_mon.v "s/(cnt\[g\] == mx)/(cnt[g] == mx + 1'b1)/" "(cnt\[g\] == mx + 1'b1)" esc_mon.sby kind 600
tooth m10-disarm esc_mon.v 's/else if (armed\[g\] \& (t_ev | late\[g\])) armed_d/else if (armed[g] \& t_ev) armed_d/' 'if (armed\[g\] & t_ev) armed_d' esc_mon.sby kind 600
tooth m11-late  esc_mon.v 's/if ((early\[g\] | late\[g\]) \&\& nv\[g\]/if (early[g] \&\& nv[g]/' 'if (early\[g\] && nv\[g\]' esc_mon.sby kind 600
tooth m12-ivl   esc_mon.v 's/v_rule, cnt\[v_rule\] \&/v_rule, cnt[0] \&/' 'v_rule, cnt\[0\] &' esc_mon.sby kind 600
# a from-edge and a to-edge on one tick (4.0): not seen, taken for one pin's too, or recorded with the old count
tooth m9-zero   esc_mon.v "s/\& (zero\[g\] | (armed\[g\]/\& (1'b0 | (armed[g]/" "(1'b0 | (armed\[g\]" esc_mon.sby kind 600
tooth m9-onepin esc_mon.v "s/f_ev \& (from != to)/f_ev/" "zero\[g\]  = f_ev;" esc_mon.sby kind 600
tooth m12-zero  esc_mon.v "s/ \& {W{~(early\[v_rule\] \& zero\[v_rule\])}}//" "v_rule, cnt\[v_rule\]}" esc_mon.sby kind 600
tooth m12-clear esc_mon.v 's/if (start || clr) rec_v <= 1.b0;/if (start || (clr \&\& !any_v)) rec_v <= 1'"'"'b0;/' 'clr && !any_v)) rec_v' esc_mon.sby bmc 1800
tooth m13-read  esc_mon.v 's/assign rec = {rec_v, rec_late,/assign rec = {rec_late, rec_v,/' 'assign rec = {rec_late, rec_v,' esc_mon.sby kind 600
tooth m13-tick  esc_mon.v 's/assign rec_load = ~(start | clr) \& any_v/assign rec_load = ~start \& any_v/' 'assign rec_load = ~start & any_v' esc_mon.sby bmc 1800
# 3.4.1 (review): GETM 1's late, rule and interval are the last record's after a clear (sec. 6.7
# Reads); before, M13 compared them only while the record was valid, and this passed
tooth m13-body  esc_mon.v 's/g_rec (\.clk(clk), \.rst_n(rst_n), \.en(rec_load),/g_rec (.clk(clk), .rst_n(rst_n), .en(rec_load | clr),/' 'en(rec_load | clr),' esc_mon.sby bmc 1800
tooth p-guard   esc_core.v 's/cm_wait & cm_sel\[gk\] & ~(wr_hit\[gk\] | wq0\[gk\] | wq1\[gk\]);/cm_wait \& cm_sel[gk] \& ~(wr_hit[gk] | wq0[gk]);/' 'cm_sel\[gk\] & ~(wr_hit\[gk\] | wq0\[gk\]);' esc_core.sby park_bmc 3600
tooth e-stage   esc_core.v 's/if (p1v) nq_e <= own(sq + 2.d2, pair_on);/if (p2v) nq_e <= own(sq + 2'"'"'d2, pair_on);/' 'if (p2v) nq_e <= own' esc_core.sby ahead 3600
# M: the two lines where the core hands the bus monitor its run and keeps the record's tick
tooth mh-stop   esc_core.v 's/\.run(run \& ~stop_q), \.psync(psync),/.run(run), .psync(psync),/' '\.run(run), \.psync(psync),' esc_core.sby monh 3600
tooth mh-late   esc_core.v 's/^  esc_greg #(32) g_mtk (.clk(clk), .rst_n(rst_n), .en(mon_rec_load), .d(now), .q(mon_tick));/  reg mh_rl; always @(posedge clk) mh_rl <= mon_rec_load; esc_greg #(32) g_mtk (.clk(clk), .rst_n(rst_n), .en(mh_rl), .d(now), .q(mon_tick));/' '\.en(mh_rl), \.d(now)' esc_core.sby monh_bmc 3600
tooth mh-hold   esc_core.v 's/\.en(mon_rec_load), \.d(now), \.q(mon_tick)/.en(mon_rec_load | mon_irq), .d(now), .q(mon_tick)/' 'en(mon_rec_load | mon_irq)' esc_core.sby monh_bmc 3600
# 3.4.1 (review): "start and clear do not change it" (sec. 6.7 Reads) for the core's own tick
# register; before, monh checked it only while the record stayed valid, and both passed
tooth mh-start  esc_core.v 's/\.en(mon_rec_load), \.d(now), \.q(mon_tick)/.en(mon_rec_load | start), .d(now), .q(mon_tick)/' 'en(mon_rec_load | start)' esc_core.sby monh_bmc 3600
tooth mh-clr    esc_core.v 's/\.en(mon_rec_load), \.d(now), \.q(mon_tick)/.en(mon_rec_load | (cm_ok \& d_op[I_MON] \& opb[31])), .d(now), .q(mon_tick)/' 'en(mon_rec_load | (cm_ok & d_op\[I_MON\] & opb\[31\]))' esc_core.sby monh_bmc 3600
# D-75: each gated bank of esc_ctx loses one term of its enable; the shadow proof must fail
tooth c-cm      esc_ctx.v 's/wire en_cm = start_i | cm_ok;/wire en_cm = cm_ok;/' 'wire en_cm = cm_ok;' esc_ctx.sby kind 600
tooth c-wf      esc_ctx.v 's/wire en_wf = start_i | cm_waitfull;/wire en_wf = cm_waitfull;/' 'wire en_wf = cm_waitfull;' esc_ctx.sby kind 600
# D-76: a pipeline bank loads on the wrong stage's valid bit; ahead_s2a-c must fail
tooth d-x       esc_core.v 's/cg_p3 (\.clk(clk), \.en(p2v), /cg_p3 (.clk(clk), .en(p1v), /' 'cg_p3 (.clk(clk), .en(p1v)' esc_core.sby ahead 3600
tooth d-f       esc_core.v 's/cg_p1 (\.clk(clk), \.en(f_valid)/cg_p1 (.clk(clk), .en(p1v)/' 'cg_p1 (.clk(clk), .en(p1v)' esc_core.sby ahead 3600
tooth c-fi      esc_ctx.v 's/| (o_cnt != 3.d0) | push;/| (o_cnt != 3'"'"'d0);/' "| (o_cnt != 3'd0);" esc_ctx.sby kind 600
tooth c-hq      esc_ctx.v 's/(~kill \& (push | due))/(~kill \& push)/' '(~kill & push)' esc_ctx.sby kind 600
# 4.0 (docs/15): each newly gated bank loses one term of its enable, or loads on a wrong one
tooth c-st      esc_ctx.v 's/wire en_st = start_i | stop_i | fault | h_irq_clear | rx_pushed | tx_popped/wire en_st = start_i | stop_i | fault | h_irq_clear | rx_pushed/' 'fault | h_irq_clear | rx_pushed$' esc_ctx.sby kind 600
tooth g-now     esc_core.v 's/\.en(start | (run \& ~stop \& (\&now\[3:0\])))/.en(start | (run \& ~stop \& (now[3:0] == 4'"'"'d14)))/' "(now\[3:0\] == 4'd14)" esc_gate.sby kind 600
tooth g-pin     esc_pins.v 's/(run \& ((|c_drv) | (|dead_k) |/(run \& ((|c_drv) |/' '(run & ((|c_drv) | (|rs_k)' esc_gate.sby kind 600
# 4.0: the pin registers and the driver's rules against the model of sec. 5 and 9.1 (formal/esc_pins_env.v)
tooth pn-late esc_pins.v 's/((val_n \& ~shared) | (un_val \& by_u) | (k_val \& ~by_u))/((val_n \& ~shared) | (un_val \& by_u) | (val_n \& shared \& ~by_u))/' 'val_n & shared & ~by_u' esc_pins.sby bmc 600
tooth pn-drv    esc_pins.v 's/(l\[d\] | ~l\[~d\] ? d : ~d)/(l[d] ? d : ~d)/' '(l\[d\] ? d' esc_pins.sby bmc 600
tooth pn-swap   esc_pins.v 's/wire       d = drv\[p\] ^ sw_go\[p\];/wire       d = drv[p];/' 'd = drv\[p\];' esc_pins.sby bmc 600
tooth pn-both   esc_pins.v 's/und\[p\] \& ~rs_both\[p\] \&/und[p] \&/' 'drv_n\[p\] = und\[p\] & (l' esc_pins.sby bmc 600
tooth pn-dif esc_pins.v 's/((k_oe ^ un_oe) | (k_oe \& un_oe \& (k_val ^ un_val)))/(k_oe ^ un_oe)/' 'unlike = (k_oe ^ un_oe) &' esc_pins.sby bmc 600
tooth pn-claim esc_pins.v 's/~(lu_sel\[k\] ? lu_claimed | (is_u\[k\] ? lu_claim_u : 8.d0) : 8.d0)/8'"'"'hFF/' "& 8'hFF" esc_pins.sby bmc 600
tooth pn-stop   esc_pins.v 's/stop | (run \& ((|c_drv)/stop | (((|c_drv)/' 'stop | (((|c_drv)' esc_pins.sby bmc 600
tooth pn-view   esc_pins.v 's/is_u\[k\] ? s3 : psync)/psync)/' 'to_logical(ctx_bank\[k\], psync)' esc_pins.sby bmc 600
tooth g-dgp     esc_core.v 's/\.en(start | (run \& ~stop \& dg_mv))/.en(start | (run \& dg_mv))/' 'start | (run & dg_mv)' esc_gate.sby kind 600
tooth g-und     esc_pins.v 's/) g_und (\.clk(clk), \.rst_n(rst_n), \.en(start | (|und))/) g_und (.clk(clk), .rst_n(rst_n), .en(start | und[0])/' 'en(start | und\[0\])' esc_gate.sby kind 600
tooth g-obs     esc_core.v 's/) g_obs (\.clk(clk), \.rst_n(rst_n), \.en(commit_valid)/) g_obs (.clk(clk), .rst_n(rst_n), .en(cm_ok)/' 'en(cm_ok), .d({cctx' esc_gate.sby kind 600
tooth g-hsmp    esc_pins.v 's/) g_hsmp (\.clk(clk), \.rst_n(rst_n), \.en(lu_owned)/) g_hsmp (.clk(clk), .rst_n(rst_n), .en(lu_busy)/' 'en(lu_busy), .d({pin_h' esc_gate.sby kind 600
# E1 (3.4.1, review): a SAMPLE's retirement and GETI against the model of sec. 6.3 (esc_ctx.v
# under ESC_CTX_ENV). Each passed esc_ctx.sby kind before E1 (2026-12-13).
tooth e-dir     esc_ctx.v 's/h_pl\[15\] ? {ish_base\[30:0\], s_bit}    \/\/ MSB-first/~h_pl[15] ? {ish_base[30:0], s_bit}    \/\/ MSB-first/' '~h_pl\[15\] ? {ish_base\[30:0\], s_bit}' esc_ctx.sby kind 600
tooth e-geti    esc_ctx.v 's/wire \[31:0\] ish_base  = (cm_ok \& w_geti) ? 32.d0 : o_ish;/wire [31:0] ish_base  = o_ish;/' 'wire \[31:0\] ish_base  = o_ish;' esc_ctx.sby kind 600
# Y1-Y9: the tape memory path (esc_core.sby tape_bmc, formal/esc_tape_ref.v; esc_host.sby tape)
tooth y-prio esc_core.v 's/assign tape_addr  = lu_port ? lu_paddr :/assign tape_addr  = tp_busy ? (opb[7:0] + f_imm16[7:0]) : lu_port ? lu_paddr :/' 'tape_addr  = tp_busy ?' esc_core.sby tape_bmc 3600
tooth y-drop    esc_core.v 's/\.busy(tp_busy | lu_tb | tape_host_we)/.busy(lu_tb | tape_host_we)/' '.busy(lu_tb | tape_host_we)' esc_core.sby tape_bmc 3600
tooth y-late    escapement_host.v 's/esc_greg #(32) g_tdata (.clk(clk), .rst_n(rst_n), .en(gnt_d)/esc_greg #(32) g_tdata (.clk(clk), .rst_n(rst_n), .en(tape_gnt)/' '.en(tape_gnt), .d(mem_rdata)' esc_host.sby tape 1800
tooth y-hdrain  esc_core.v 's/\.busy(tp_busy | lu_tb | tape_host_we)/.busy(tp_busy | lu_tb)/' '.busy(tp_busy | lu_tb)' esc_core.sby tape_bmc 3600
# Y5 (3.4.1): tape_busy low for a SEND or LINE that reads nothing, and at a start or stop edge
# with a line unit access due (s.10); the model before 3.4.1 allowed both
tooth y-cmd     esc_core.v 's/assign tape_busy  = tp_busy | lu_tb | cap_drain;/assign tape_busy  = tp_busy | lu_port | lu_rd_c | cap_drain;/' 'tape_busy  = tp_busy | lu_port | lu_rd_c | cap_drain;' esc_core.sby tape_bmc 3600
tooth y-edge    esc_core.v 's/assign tape_busy  = tp_busy | lu_tb | cap_drain;/assign tape_busy  = tp_busy | lu_acc | lu_cmc | cap_drain;/' 'tape_busy  = tp_busy | lu_acc | lu_cmc | cap_drain;' esc_core.sby tape_bmc 3600

# s5-pins, s5-line, s5-mon, s5-capt: S5, what a context restart leaves: each drops the restart from
# one of the four releases. The pins' claim is in the core's `faulted` group (it rests on H4 there:
# another context's queued DRIVE touches only that context's pins), the other three in `restart`.
# Scored on the bounded run of the group from reset (split_bmc.py): the proofs' engines take a
# quarter of an hour or more to find a failure that starts with a program load.
s5_tooth() {
  if [ -n "$SEL" ] && ! [[ " $SEL " == *" $1 "* ]]; then return; fi
  local d="$W/$1" n s; mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  sed -i "$2" "$d/src/${6:-esc_core.v}"; n=$(grep -c -- "$3" "$d/src/${6:-esc_core.v}")
  if [ "$n" != 1 ]; then echo "NO-BITE $1 the edit applied $n times (expected once)"; fail=1; return; fi
  s=$(date +%s)
  (cd "$d/formal" && timeout 3600 python3 split_bmc.py --jobs 1 --depth "$5" "$4") > "$d/split.log" 2>&1
  if grep -qE "^FAIL " "$d/split.log"; then
    printf "BITES   %-10s the %s group FAILS in %ss\n" "$1" "$4" $(( $(date +%s) - s ))
  else
    printf "NO-BITE %-10s the %s group did not fail\n" "$1" "$4"; cat "$d/split.log"; fail=1
  fi
}
s5_tooth s5-pins 's/{13{dead_k\[k\] | rs_k\[k\] | /{13{dead_k[k] | /' '{13{dead_k\[k\] | (lu_pair' faulted 14 esc_pins.v
s5_tooth s5-ops 's/assign ops     = ev_use ? ev_ops : (ops_c \& {5{c_use}});/assign ops     = ev_use ? ev_ops : ops_c;/' 'ev_use ? ev_ops : ops_c;' lineio 10 esc_line.v
s5_tooth s5-cut 's/wire cfg_cut      = lu_pair \& lu_cfgf \& lu_mine;/wire cfg_cut      = lu_pair \& lu_cfgf;/' 'cfg_cut      = lu_pair & lu_cfgf;' cut_lead 20
s5_tooth s5-line 's/lu_rst = start | ((|(rs_k \& lu_sel)) \& ~lu_on);/lu_rst = start;/' 'lu_rst = start;' restart 24
s5_tooth s5-mon  's/mon_rst = start | (|(rs_k \& mon_sel));/mon_rst = start;                      /' 'mon_rst = start;' restart 14
s5_tooth s5-capt 's/cap_rst = start | (|(rs_k \& cap_sel));/cap_rst = start;                      /' 'cap_rst = start;' restart 14

# bmc-s3: the bounded check's own tooth (split_bmc.py at depth 8): two v1.7 S3 bugs like those of
# 2026-11-10 (d_tmr loaded with 0 at a restart; CTX_START taken for a disabled or running context)
# must fail in the D-40 tmr group of esc_ctx and the restart-edge group of esc_core.
if [ -z "$SEL" ] || [[ " $SEL " == *" bmc-s3 "* ]]; then
  d="$W/bmc-s3"; mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  sed -i "s/d_tmr = st ? start_tmr : w_tmr;/d_tmr = st ? 32'd0 : w_tmr;/" "$d/src/esc_ctx.v"
  sed -i 's/wire \[3:0\]  rs_want = rs_pend | (ctx_start & ctx_enable & ~c_runv);/wire [3:0]  rs_want = rs_pend | ctx_start;/' "$d/src/esc_core.v"
  n1=$(grep -c "d_tmr = st ? 32'd0 : w_tmr;" "$d/src/esc_ctx.v"); n2=$(grep -c 'rs_want = rs_pend | ctx_start;' "$d/src/esc_core.v")
  l1=$(grep -n 'if ($past(en_tmr))  *assert' "$d/src/esc_ctx.v" | cut -d: -f1)
  l2=$(grep -n 'assert (!rs_any || !commit_valid)' "$d/src/esc_core.v" | cut -d: -f1)
  if [ "$n1$n2" != 11 ] || [ -z "$l1" ] || [ -z "$l2" ]; then
    echo "NO-BITE bmc-s3     the edits applied $n1 and $n2 times (expected once each)"; fail=1
  else
    s=$(date +%s)
    (cd "$d/formal" && timeout 3600 python3 split_bmc.py --depth 8 "esc_ctx_$l1" "esc_core_$l2") > "$d/split.log" 2>&1
    f1=$(grep -cE "^FAIL .*FAILED esc_ctx.v:$l1\." "$d/split.log"); f2=$(grep -cE "^FAIL .*FAILED esc_core.v:$l2\." "$d/split.log")
    if [ "$f1$f2" = 11 ]; then
      printf "BITES   %-10s both groups FAIL in %ss: %s\n" bmc-s3 $(( $(date +%s) - s )) \
        "$(grep -E '^FAIL' "$d/split.log" | sed -E 's/ +/ /g; s/^FAIL [0-9]+ s //' | cut -c1-60 | tr '\n' ';')"
    else
      printf "NO-BITE %-10s esc_ctx.v:%s failed %s, esc_core.v:%s failed %s (each must be 1)\n" bmc-s3 "$l1" "$f1" "$l2" "$f2"
      cat "$d/split.log"; fail=1
    fi
  fi
fi

# c6-wait: the core's 4-cycle wait for a live write (split_bmc.py at depth 12): with a free
# slot only ever in slot 0, an idle context 1, 2 or 3 never frees its slot, and the count passes 4.
if [ -z "$SEL" ] || [[ " $SEL " == *" c6-wait "* ]]; then
  d="$W/c6-wait"; mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  sed -i 's/free_q <= run & ~start & ~stop & (c_state\[2\*fq_n +: 2\] != ST_RUN) & ~rs_k\[fq_n\];/free_q <= run \& ~start \& ~stop \& (c_state[2*fq_n +: 2] != ST_RUN) \& ~rs_k[fq_n] \& (fq_n == 2'"'"'d0);/' "$d/src/esc_core.v"
  n=$(grep -c "~rs_k\[fq_n\] & (fq_n == 2'd0);" "$d/src/esc_core.v")
  l=$(grep -n 'assert (f_nofree' "$d/src/esc_core.v" | cut -d: -f1)
  if [ "$n" != 1 ] || [ -z "$l" ]; then
    echo "NO-BITE c6-wait    the edit applied $n times (expected once), assertion line '$l'"; fail=1
  else
    s=$(date +%s)
    (cd "$d/formal" && timeout 3600 python3 split_bmc.py --depth 12 "esc_core_$l") > "$d/split.log" 2>&1
    if grep -qE "^FAIL .*FAILED esc_core.v:$l\." "$d/split.log"; then
      printf "BITES   %-10s FAIL in %ss: %s\n" c6-wait $(( $(date +%s) - s )) \
        "$(grep -E '^FAIL' "$d/split.log" | sed -E 's/ +/ /g; s/^FAIL [0-9]+ s //' | cut -c1-60)"
    else
      printf "NO-BITE %-10s esc_core.v:%s did not fail\n" c6-wait "$l"; cat "$d/split.log"; fail=1
    fi
  fi
fi

# c13-host: C13, the drain happens exactly when sec. 6.5 says the port is free (the core's
# capio group, bounded from reset by split_bmc.py at depth 16): with the host's write left out of the
# unit's busy input, a staged record drains in a cycle the host writes the tape.
# Measured 2026-11-29: fails at step 11 in 15 s (PDR had not found it after 10 minutes).
if [ -z "$SEL" ] || [[ " $SEL " == *" c13-host "* ]]; then
  d="$W/c13-host"; mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  sed -i 's/\.busy(tp_busy | lu_tb | tape_host_we)/.busy(tp_busy | lu_tb)/' "$d/src/esc_core.v"
  n=$(grep -c '\.busy(tp_busy | lu_tb),' "$d/src/esc_core.v")
  if [ "$n" != 1 ]; then
    echo "NO-BITE c13-host   the edit applied $n times (expected once)"; fail=1
  else
    s=$(date +%s)
    (cd "$d/formal" && timeout 3600 python3 split_bmc.py --depth 16 capio) > "$d/split.log" 2>&1
    if grep -qE "^FAIL .*group capio" "$d/split.log"; then
      printf "BITES   %-10s FAIL in %ss: %s\n" c13-host $(( $(date +%s) - s )) \
        "$(grep -E '^FAIL' "$d/split.log" | sed -E 's/ +/ /g; s/^FAIL [0-9]+ s //' | cut -c1-60)"
    else
      printf "NO-BITE %-10s the capio group did not fail\n" c13-host; cat "$d/split.log"; fail=1
    fi
  fi
fi

# r1-bankb: R1, a retiring DRIVE sets its pins at its own edge (split_bmc.py at depth 12):
# with bank B's logical pins mapped one physical pin up, a bank B DRIVE sets the wrong pin.
# Measured 2026-11-29: fails at step 7 in 5 s.
if [ -z "$SEL" ] || [[ " $SEL " == *" r1-bankb "* ]]; then
  d="$W/r1-bankb"; mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  sed -i "s/to_phys = bank ? {v\[4:0\], 8'd0} : {5'd0, v};/to_phys = bank ? {v[5:1], 8'd0} : {5'd0, v};/" "$d/src/esc_pins.v"
  n=$(grep -c "{v\[5:1\], 8'd0}" "$d/src/esc_pins.v")
  l=$(grep -n '// R1$' "$d/src/esc_core.v" | cut -d: -f1)
  if [ "$n" != 1 ] || [ -z "$l" ]; then
    echo "NO-BITE r1-bankb   the edit applied $n times (expected once), assertion line '$l'"; fail=1
  else
    s=$(date +%s)
    (cd "$d/formal" && timeout 3600 python3 split_bmc.py --depth 12 "esc_core_$l") > "$d/split.log" 2>&1
    if grep -qE "^FAIL .*FAILED esc_core.v:$l\." "$d/split.log"; then
      printf "BITES   %-10s FAIL in %ss: %s\n" r1-bankb $(( $(date +%s) - s )) \
        "$(grep -E '^FAIL' "$d/split.log" | sed -E 's/ +/ /g; s/^FAIL [0-9]+ s //' | cut -c1-60)"
    else
      printf "NO-BITE %-10s esc_core.v:%s did not fail\n" r1-bankb "$l"; cat "$d/split.log"; fail=1
    fi
  fi
fi

# r2-send: R2, a LINE entry retires only from the line unit's owner (split_bmc.py at depth
# 24): with SEND's ownership check gone, another context queues a LINE entry that retires.
# Measured 2026-11-29: fails at step 19 in 270 s.
if [ -z "$SEL" ] || [[ " $SEL " == *" r2-send "* ]]; then
  d="$W/r2-send"; mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  sed -i 's/end else if (lv_claim == 8.d0 || !lu_mine) begin   \/\/ unconfigured or no tx_pins/end else if (lv_claim == 8'"'"'d0) begin   \/\/ unconfigured or no tx_pins/' "$d/src/esc_core.v"
  n=$(grep -c "else if (lv_claim == 8'd0) begin   // unconfigured" "$d/src/esc_core.v")
  l=$(grep -n '// R2$' "$d/src/esc_core.v" | cut -d: -f1)
  if [ "$n" != 1 ] || [ -z "$l" ]; then
    echo "NO-BITE r2-send    the edit applied $n times (expected once), assertion line '$l'"; fail=1
  else
    s=$(date +%s)
    (cd "$d/formal" && timeout 3600 python3 split_bmc.py --depth 24 "esc_core_$l") > "$d/split.log" 2>&1
    if grep -qE "^FAIL .*FAILED esc_core.v:$l\." "$d/split.log"; then
      printf "BITES   %-10s FAIL in %ss: %s\n" r2-send $(( $(date +%s) - s )) \
        "$(grep -E '^FAIL' "$d/split.log" | sed -E 's/ +/ /g; s/^FAIL [0-9]+ s //' | cut -c1-60)"
    else
      printf "NO-BITE %-10s esc_core.v:%s did not fail\n" r2-send "$l"; cat "$d/split.log"; fail=1
    fi
  fi
fi

# ff-stop, ff-low: FF, the first-fault record (the core's ffrec group, bounded from reset by
# split_bmc.py at depth 24; PDR found neither in 3000 s). ff-stop undoes D-83 in the record
# only: a CONFIG fault of a context the host stops at that edge is recorded. ff-low reverses
# the rule for a CONFIG fault and an instruction fault at the same edge: the higher-numbered
# context's is recorded. Measured 2026-12-13: both fail at step 17, in 36 s and 45 s.
ff_tooth() {   # name sed-expr pattern
  if [ -n "$SEL" ] && [[ " $SEL " != *" $1 "* ]]; then return; fi
  local d="$W/$1"; mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  sed -i "$2" "$d/src/esc_core.v"
  local n; n=$(grep -cF -- "$3" "$d/src/esc_core.v")
  if [ "$n" != 1 ]; then
    printf "NO-BITE %-10s the edit applied %s times (expected once)\n" "$1" "$n"; fail=1; return
  fi
  local s; s=$(date +%s)
  (cd "$d/formal" && timeout 3600 python3 split_bmc.py --depth 24 ffrec) > "$d/split.log" 2>&1
  if grep -qE "^FAIL .*group ffrec" "$d/split.log"; then
    printf "BITES   %-10s FAIL in %ss: %s\n" "$1" $(( $(date +%s) - s )) \
      "$(grep -E '^FAIL' "$d/split.log" | head -1 | sed -E 's/ +/ /g; s/^FAIL [0-9]+ s //' | cut -c1-60)"
  else
    printf "NO-BITE %-10s the ffrec group did not fail\n" "$1"; cat "$d/split.log"; fail=1
  fi
}
ff_tooth ff-stop 's/{4{lu_cfgf}} & lu_sel & ~cs_k & /{4{lu_cfgf}} \& lu_sel \& /' '{4{lu_cfgf}} & lu_sel & (live'
ff_tooth ff-low 's/(lu_cfgk & (lu_ffc < cctx));/(lu_cfgk \& (lu_ffc > cctx));/' '(lu_cfgk & (lu_ffc > cctx))'

# m-own-mon: monitor ownership (split_bmc.py at depth 12): with the MON owner check gone, a
# second context's MON completes, and the monown assertion on the MON commit fails.
if [ -z "$SEL" ] || [[ " $SEL " == *" m-own-mon "* ]]; then
  d="$W/m-own-mon"; mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  sed -i "s/if ((|mon_sel) \&\& !mon_sel\[cctx\]) begin/if (1'b0) begin/" "$d/src/esc_core.v"
  n=$(grep -c "if (1'b0) begin" "$d/src/esc_core.v")
  l=$(grep -n 'if (cm_ok && d_op\[I_MON\]) assert (mon_sel' "$d/src/esc_core.v" | cut -d: -f1)
  if [ "$n" != 1 ] || [ -z "$l" ]; then
    echo "NO-BITE m-own-mon  the edit applied $n times (expected once), assertion line '$l'"; fail=1
  else
    s=$(date +%s)
    (cd "$d/formal" && timeout 3600 python3 split_bmc.py --depth 12 monown) > "$d/split.log" 2>&1
    if grep -qE "^FAIL .*FAILED esc_core.v:$l\." "$d/split.log"; then
      printf "BITES   %-10s FAIL in %ss: %s\n" m-own-mon $(( $(date +%s) - s )) \
        "$(grep -E '^FAIL' "$d/split.log" | sed -E 's/ +/ /g; s/^FAIL [0-9]+ s //' | cut -c1-60)"
    else
      printf "NO-BITE %-10s esc_core.v:%s did not fail\n" m-own-mon "$l"; cat "$d/split.log"; fail=1
    fi
  fi
fi

# m-own-read: a context that does not own the monitor reads it (GETM 0/1 without the mon_sel check).
# It stands for the NI induction (esc_ni_ind.sby kind). A bounded check from reset does not reach it:
# the base task (depth 10) passed on this mutant (2026-11-14), since the monitor must first hold an owner's
# data. And sby's prove mode never ends FAIL on an induction failure alone (the basecase holds; an
# induction FAIL only withholds PASS, sby_engine_smtbmc.py): at best UNKNOWN, and yosys-smtbmc 0.69
# then ends ERROR, writing the witness of the induction trace (it asks for registers that are Bool in the model as
# (_ extract 0 0), which yices rejects). So it bites when the solver's own lines say: the basecase
# passed, temporal induction failed on an NI assertion, and the proof did not pass. The unmutated
# design passes the same task (make formal-v2).
if [ -z "$SEL" ] || [[ " $SEL " == *" m-own-read "* ]]; then
  d="$W/m-own-read"; mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  pat="(f_imm16\[15:1\] == 15'd0) ? lu_getm"
  before=$(grep -c -- "$pat" "$d/src/esc_core.v")
  sed -i "s/(f_imm16\[15:1\] == 15'd0 \&\& mon_sel\[cctx\])/(f_imm16[15:1] == 15'd0)/" "$d/src/esc_core.v"
  after=$(grep -c -- "$pat" "$d/src/esc_core.v")
  if [ $((after - before)) -ne 1 ]; then
    printf "NO-BITE %-10s the edit applied %d times (expected once)\n" m-own-read $((after - before)); fail=1
  else
    s=$(date +%s)
    (cd "$d/formal" && timeout 7200 sby -f esc_ni_ind.sby kind) > "$d/sby.log" 2>&1
    done=$(grep -E 'DONE \(' "$d/sby.log" | tail -1 | sed 's/.*DONE/DONE/')
    why=$(grep -oE 'Assert failed in esc_ni_env: [a-z_0-9]+' "$d/sby.log" | head -1)
    if grep -q 'returned pass for basecase' "$d/sby.log" && grep -q 'Temporal induction failed' "$d/sby.log" \
       && [ -n "$why" ] && [[ "$done" != "DONE (PASS"* ]]; then
      printf "BITES   %-10s %s in %ss: basecase passed, induction failed, %s\n" m-own-read "$done" \
        $(( $(date +%s) - s )) "${why#Assert failed in }"
    else
      printf "NO-BITE %-10s %s in %ss (the proof did not fail on the planted bug)\n" m-own-read \
        "${done:-no verdict}" $(( $(date +%s) - s ))
      tail -5 "$d/sby.log"; fail=1
    fi
  fi
fi

# t5-wait: the v3.4 fix (D-80) undone for its first case: a receive that ends while a completed
# word still waits for the owner's commit cycle goes idle at its end and never writes the word.
# The bounded check from reset (depth 40) cannot reach it: a word needs 32 stored bits, about 55
# cycles from reset with the fastest strobe. So it is scored, as m-own-read is, on the induction
# of esc_line.sby kind: the basecase passed, temporal induction failed on an assertion, and the
# proof did not pass. The unmutated design passes the same task.
if [ -z "$SEL" ] || [[ " $SEL " == *" t5-wait "* ]]; then
  d="$W/t5-wait"; mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  pat="if (rx_lastw) begin req <= 1'b1; fin <= 1'b1;"
  before=$(grep -c -- "$pat" "$d/src/esc_line.v")
  sed -i "s/if (rx_lastw | rx_wt) begin req <= 1'b1; fin <= 1'b1;/if (rx_lastw) begin req <= 1'b1; fin <= 1'b1;/" "$d/src/esc_line.v"
  after=$(grep -c -- "$pat" "$d/src/esc_line.v")
  if [ $((after - before)) -ne 1 ]; then
    printf "NO-BITE %-10s the edit applied %d times (expected once)\n" t5-wait $((after - before)); fail=1
  else
    s=$(date +%s)
    (cd "$d/formal" && timeout 7200 sby -f esc_line.sby kind) > "$d/sby.log" 2>&1
    done=$(grep -E 'DONE \(' "$d/sby.log" | tail -1 | sed 's/.*DONE/DONE/')
    why=$(grep -oE 'Assert failed in [^ ]+ [^ ]+' "$d/sby.log" | head -1)
    if grep -q 'returned pass for basecase' "$d/sby.log" && grep -q 'Temporal induction failed' "$d/sby.log" \
       && [ -n "$why" ] && [[ "$done" != "DONE (PASS"* ]]; then
      printf "BITES   %-10s %s in %ss: basecase passed, induction failed, %s\n" t5-wait "$done" \
        $(( $(date +%s) - s )) "${why#Assert failed in }"
    else
      printf "NO-BITE %-10s %s in %ss (the proof did not fail on the planted bug)\n" t5-wait \
        "${done:-no verdict}" $(( $(date +%s) - s ))
      tail -5 "$d/sby.log"; fail=1
    fi
  fi
fi

# t2-count: the 3.4.1 fix (D-85) undone: the monitor's 9-bit count wraps instead of stopping at
# 511, so a mismatch at line bit 512 or later reports k mod 512. A packet needs 512 monitored
# bits of at least 8 ticks each to reach it, far past the bounded check's depth, so it is
# scored as t5-wait is, on the induction of esc_line.sby kind.
if [ -z "$SEL" ] || [[ " $SEL " == *" t2-count "* ]]; then
  d="$W/t2-count"; mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  pat="else kc <= kc + 9'd1;"
  before=$(grep -c -- "$pat" "$d/src/esc_line.v")
  sed -i "s/else if (kc != 9'h1FF) kc <= kc + 9'd1;/else kc <= kc + 9'd1;/" "$d/src/esc_line.v"
  after=$(grep -c -- "$pat" "$d/src/esc_line.v")
  if [ $((after - before)) -ne 1 ]; then
    printf "NO-BITE %-10s the edit applied %d times (expected once)\n" t2-count $((after - before)); fail=1
  else
    s=$(date +%s)
    (cd "$d/formal" && timeout 7200 sby -f esc_line.sby kind) > "$d/sby.log" 2>&1
    done=$(grep -E 'DONE \(' "$d/sby.log" | tail -1 | sed 's/.*DONE/DONE/')
    why=$(grep -oE 'Assert failed in [^ ]+ [^ ]+' "$d/sby.log" | head -1)
    if grep -q 'returned pass for basecase' "$d/sby.log" && grep -q 'Temporal induction failed' "$d/sby.log" \
       && [ -n "$why" ] && [[ "$done" != "DONE (PASS"* ]]; then
      printf "BITES   %-10s %s in %ss: basecase passed, induction failed, %s\n" t2-count "$done" \
        $(( $(date +%s) - s )) "${why#Assert failed in }"
    else
      printf "NO-BITE %-10s %s in %ss (the proof did not fail on the planted bug)\n" t2-count \
        "${done:-no verdict}" $(( $(date +%s) - s ))
      tail -5 "$d/sby.log"; fail=1
    fi
  fi
fi

# ni-units: the non-interference proof for a unit its context uses alone (3.4, D-81) without its
# assumption that no other context can claim the unit (esc_ni_units.sby tooth, -DESC_NI_UNITS_TOOTH).
# No source is edited: the proof's own environment drops the assumption, so a second context may
# claim the line unit or the monitor in one copy, and the copies' unit states differ. Scored as
# m-own-read is: the basecase passed, temporal induction failed on an NI assertion, and the proof
# did not pass. The kind task with the assumption passes (make formal-v2).
if [ -z "$SEL" ] || [[ " $SEL " == *" ni-units "* ]]; then
  d="$W/ni-units"; mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  s=$(date +%s)
  (cd "$d/formal" && timeout 7200 sby -f esc_ni_units.sby tooth) > "$d/sby.log" 2>&1
  done=$(grep -E 'DONE \(' "$d/sby.log" | tail -1 | sed 's/.*DONE/DONE/')
  why=$(grep -oE 'Assert failed in esc_ni_env: [a-z_0-9]+' "$d/sby.log" | head -1)
  if grep -q 'returned pass for basecase' "$d/sby.log" && grep -q 'Temporal induction failed' "$d/sby.log" \
     && [ -n "$why" ] && [[ "$done" != "DONE (PASS"* ]]; then
    printf "BITES   %-10s %s in %ss: basecase passed, induction failed, %s\n" ni-units "$done" \
      $(( $(date +%s) - s )) "${why#Assert failed in }"
  else
    printf "NO-BITE %-10s %s in %ss (the proof did not fail without its assumption)\n" ni-units \
      "${done:-no verdict}" $(( $(date +%s) - s ))
    tail -5 "$d/sby.log"; fail=1
  fi
fi

# y-lead, y-mute: which STT of a pair with an understudy is written (Y10, sec. 9.1). y-lead: the driver's
# stop does not count as its end, so the understudy's store at that edge is lost; y-mute: both contexts write. The first
# such edge is past tape_bmc's depth, so they are scored as the ISA teeth are, on the induction.
# y-busy, y-win: a swap that does not see the pair's instructions, or takes a window already begun (Y11).
# y10_tooth NAME SED PLANTED_REGEX [WANT, default Y10_once]
y10_tooth() {
  local name=$1 expr=$2 pat=$3 want=${4:-Y10_once} d="$W/$1"
  if [ -n "$SEL" ] && ! [[ " $SEL " == *" $name "* ]]; then return; fi
  mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  local before after
  before=$(grep -c -- "$pat" "$d/src/esc_core.v"); sed -i "$expr" "$d/src/esc_core.v"
  after=$(grep -c -- "$pat" "$d/src/esc_core.v")
  if [ $((after - before)) -ne 1 ]; then
    printf "NO-BITE %-10s the edit applied %d times (expected once): %s\n" "$name" $((after - before)) "$expr"
    fail=1; return
  fi
  local s; s=$(date +%s)
  (cd "$d/formal" && timeout 3600 sby -f esc_core.sby tape) > "$d/sby.log" 2>&1
  local done; done=$(grep -E 'DONE \(' "$d/sby.log" | tail -1 | sed 's/.*DONE/DONE/')
  if [[ "$done" != "DONE (PASS"* ]] && grep -q "failed assertion esc_core\.$want" "$d/sby.log"; then
    printf "BITES   %-10s %s in %ss: induction fails on $want\n" "$name" "$done" $(( $(date +%s) - s ))
  else
    printf "NO-BITE %-10s %s in %ss ($want did not fail)\n" "$name" "${done:-no verdict}" $(( $(date +%s) - s ))
    tail -5 "$d/sby.log"; fail=1
  fi
}
y10_tooth y-lead "s/ends_k = cs_k | c_late;/ends_k = c_late;/" 'ends_k = c_late;'
y10_tooth y-mute "s/stt_mute = und\[cctx\[1\]\] & (drv/stt_mute = 1'b0 \& (drv/" "stt_mute = 1'b0"
y10_tooth y-busy "s/wire act = cm_ok & (cctx\[1\] == gk\[0\]) &/wire act = cm_ok \& (cctx == {gk[0], 1'b0}) \&/" "cctx == {gk\[0\], 1'b0}" Y11_
y10_tooth y-win  "s/sw_b_n\[gk\]          = ctx_swap\[gk\] | (/sw_b_n[gk]          = (/" 'sw_b_n\[gk\]          = (' Y11_

# The understudy's two proofs and the line unit's peer clock (4.0). A bug shows only once a context runs or a
# packet is under way, past the base case, so these are scored on the induction, as the ISA teeth are.
# un-*: the understudy reads this tick or this cycle's inputs, takes a host word with its lead, owns only its
# own pins, or the pads take the lead's new levels (esc_under.sby kind2). nu-*: a DRIVE or the end of the lead
# reaches the understudy's copy of the pins (esc_under_ni.sby kind). tx-*: a transmit on a peer's clock (T1, T2,
# T8, L2). l-fs: rxs = 3 taken with other settings than full-speed USB's (T8).
# (un-now is caught where the tick's connection is proved: esc_under.sby assumes each context's own invariants.)
# ind_tooth NAME FILE SED PLANTED_REGEX SBY TASK WANT
ind_tooth() {
  local name=$1 file=$2 expr=$3 pat=$4 sby=$5 task=$6 want=$7 d="$W/$1"
  if [ -n "$SEL" ] && ! [[ " $SEL " == *" $name "* ]]; then return; fi
  mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  local before after
  before=$(grep -c -- "$pat" "$d/src/$file"); sed -i "$expr" "$d/src/$file"
  after=$(grep -c -- "$pat" "$d/src/$file")
  if [ $((after - before)) -ne 1 ]; then
    printf "NO-BITE %-10s the edit applied %d times (expected once): %s\n" "$name" $((after - before)) "$expr"
    fail=1; return
  fi
  local s; s=$(date +%s)
  (cd "$d/formal" && timeout 3600 sby -f "$sby" "$task") > "$d/sby.log" 2>&1
  local done; done=$(grep -E 'DONE \(' "$d/sby.log" | tail -1 | sed 's/.*DONE/DONE/')
  local got; got=$(grep -oE 'failed assertion .* at ' "$d/sby.log" | sed 's/failed assertion //; s/ at $//' | sort -u)
  # (sby may call an induction that failed with a trace ERROR: the basecase must have passed, or have failed itself)
  if [[ -n "$done" && "$done" != "DONE (PASS"* ]] && printf '%s\n' "$got" | grep -qE "$want" \
     && grep -qE 'returned (pass|FAIL) for basecase' "$d/sby.log"; then
    printf "BITES   %-10s %s in %ss: fails on %s\n" "$name" "$done" $(( $(date +%s) - s )) "$(echo $got | cut -c1-120)"
  else
    printf "NO-BITE %-10s %s in %ss (failed: %s; wanted %s)\n" "$name" "${done:-no verdict}" \
      $(( $(date +%s) - s )) "$(echo ${got:-none})" "$want"
    tail -5 "$d/sby.log"; fail=1
  fi
}
ind_tooth un-now    esc_core.v "s/(is_u\[gk\] ? now : now_n)/(now_n)/" "\.now_n  *(now_n)" esc_core.sby ahead 'ahead_b0n'
ind_tooth un-lead   esc_core.v "s/n_tmr - (is_u\[nq_e\] ? now : now_n);/n_tmr - now_n;/" "n_tmr - now_n;" esc_under.sby kind2 'esc_under_env\.u'
ind_tooth un-rdtime esc_core.v "s/w_rd_data = is_u\[cctx\] ? now_m : now; end/w_rd_data = now; end/" "w_rd_data = now; end" esc_under.sby kind2 'esc_under_env\.u'
ind_tooth un-sync   esc_pins.v "s/is_u\[k\] ? s3 : psync/psync/" "to_logical(ctx_bank\[k\], psync)" esc_under.sby kind2 'esc_under_env\.u'
ind_tooth un-push   esc_core.v "s/{un ? hd_push\[gk\] : mbx_rx_push/{un ? push : mbx_rx_push/" "{un ? push : mbx_rx_push" esc_under.sby kind2 'esc_under_env\.u'
ind_tooth un-own    esc_pins.v "s/((pin_owner\[2\*p\] == k\[0\]) | und\[k\[1\]\])/(pin_owner[2*p] == k[0])/" "& (pin_owner\[2\*p\] == k\[0\])" esc_under.sby kind2 'esc_under_env\.u'
ind_tooth un-pads   esc_pins.v "s/(un_val & by_u) | (k_val & ~by_u)/(un_val \& by_u) | (val_n \& shared \& ~by_u)/" "(val_n & shared & ~by_u)" esc_under.sby kind2 'esc_under_env\.u'
ind_tooth nu-drive  esc_pins.v "s/\.drive(c_drv & is_u)/.drive(c_drv)/" "\.drive(c_drv)" esc_under_ni.sby kind 'esc_ni_env'
ind_tooth nr-drive  esc_pins.v "s/\.drive(c_drv & ~is_u)/.drive(c_drv)/" "\.drive(c_drv)" esc_under_rev.sby lu 'esc_ni_env'
ind_tooth nr-end    esc_pins.v "s/\.release_m(offs(off, ~is_u)/.release_m(offs(off, 4'hF)/" "offs(off, 4'hF)" esc_under_rev.sby lu 'esc_ni_env'
ind_tooth un-uend   esc_core.v "s/ends_k = cs_k | c_late;/ends_k = c_late;/" 'ends_k = c_late;' esc_under.sby kind2 'un_uend'
ind_tooth nu-end esc_pins.v "s/\.release_m(offs(off, is_u) | ur)/.release_m(offs(off, 4'hF) | ur)/" "offs(off, 4'hF)" esc_under_ni.sby kind 'esc_ni_env'
ind_tooth tx-pol    esc_line.v "s/c_txs & (c_rxpol ? (nt/c_txs \& (!c_rxpol ? (nt/" "(!c_rxpol ? (nt" esc_line.sby kind 'esc_line'
ind_tooth tx-both   esc_line.v "s/(c_rxpol ? (nt & ~view\[c_n\]) : (~nt & view\[c_n\]))/(nt ^ view[c_n])/" "(nt ^ view\[c_n\])" esc_line.sby kind 'esc_line'
ind_tooth tx-pin    esc_line.v "s/(~nt & view\[c_n\]))/(~nt \& view[c_r]))/" "(~nt & view\[c_r\]))" esc_line.sby kind 'esc_line'
ind_tooth tx-timer  esc_line.v "s/(c_txs & (mode == TX)) ? txk$/(c_txs \& (mode == TX)) ? (txk | (el == c_P))/" "(txk | (el == c_P))" esc_line.sby kind 'esc_line'
ind_tooth tx-abort  esc_line.v "s/(c_cells == 3'd0) & ~c_txs;/(c_cells == 3'd0);/" "mon <= c_abort & ~c_diff & (c_cells == 3'd0);" esc_line.sby kind 'esc_line'
ind_tooth tx-frac   esc_line.v "s/acc\[8\] & ~c_txs;/acc[8];/" "(el == c_P) & acc\[8\];" esc_line.sby kind 'esc_line'
ind_tooth tx-diff   esc_line.v "s/c_ext & w4\[26\] & ~c_diff;/c_ext \& w4[26];/" "c_ext & w4\[26\];" esc_line.sby kind 'esc_line'
ind_tooth tx-early  esc_line.v "s/anyop ? tb_hit : c_txs ? tk_n : ~tb_hit/anyop ? tb_hit : ~tb_hit/" "anyop ? tb_hit : ~tb_hit" esc_line.sby kind 'esc_line'
ind_tooth tx-lost   esc_line.v "s/(anyop & txk) | tk_n; end/tk_n \& el[0]; end/" "txk <= tk_n & el\[0\]; end" esc_line.sby kind 'esc_line'
ind_tooth tx-w4     esc_line.v "s/\.d(rdata\[26:0\])/.d({1'b0, rdata[25:0]})/" "{1'b0, rdata\[25:0\]}" esc_line.sby kind 'esc_line'
ind_tooth l-fs      esc_line.v "s/~(n_valid_p & (~n_fs | v_fs_q))/~(n_valid_p)/" "& ~(n_valid_p);" esc_line.sby kind 'esc_line'

# The ISA checker's teeth (esc_core.sby isa): each plants a wrong result for one instruction in the
# execute stage. The induction's base case (4 steps) ends before the first commit, so, as for
# m-own-read, a tooth bites when the proof does not pass and induction fails on an assertion
# whose label matches WANT, an extended regular expression for the field the bug breaks (with
# or without the instruction in the label: isa_<instr>_<field> or isa_<field>). The unmutated
# design passes the same task. A wrong branch may show first as a fault rather than a wrong PC
# (at the last address, a branch that wrongly falls through faults PC_RANGE), so the branch
# teeth accept the outcome and state as well.
# isa_tooth NAME SED PLANTED_REGEX WANT [TASK, default isa] [FILE, default esc_core.v]
isa_tooth() {
  local name=$1 expr=$2 pat=$3 want=$4 task=${5:-isa} f=${6:-esc_core.v} d="$W/$1"
  if [ -n "$SEL" ] && ! [[ " $SEL " == *" $name "* ]]; then return; fi
  mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  local before after
  before=$(grep -c -- "$pat" "$d/src/$f")
  sed -i "$expr" "$d/src/$f"
  after=$(grep -c -- "$pat" "$d/src/$f")
  if [ $((after - before)) -ne 1 ]; then
    printf "NO-BITE %-10s the edit applied %d times (expected once): %s\n" "$name" $((after - before)) "$expr"
    fail=1; return
  fi
  local s; s=$(date +%s)
  (cd "$d/formal" && timeout 3600 sby -f esc_core.sby "$task") > "$d/sby.log" 2>&1
  local done; done=$(grep -E 'DONE \(' "$d/sby.log" | tail -1 | sed 's/.*DONE/DONE/')
  local got; got=$(grep -oE 'failed assertion esc_core\.u_isa\.isa_[a-z0-9_]+' "$d/sby.log" | sed 's/.*u_isa\.//' | sort -u)
  if [[ "$done" != "DONE (PASS"* ]] && printf '%s\n' "$got" | grep -qxE "$want"; then
    printf "BITES   %-10s %s in %ss: induction fails on %s\n" "$name" "$done" $(( $(date +%s) - s )) "$(echo $got)"
  else
    printf "NO-BITE %-10s %s in %ss (failed: %s; wanted %s)\n" "$name" "${done:-no verdict}" \
      $(( $(date +%s) - s )) "$(echo ${got:-none})" "$want"
    tail -5 "$d/sby.log"; fail=1
  fi
}
# the spike: ADD, SHR, DJNZ, JZ, CALL, RET
isa_tooth i-add-c   "s/w_c = sum\[32\];/w_c = 1'b0;/" "w_c = 1'b0;" 'isa_(add_)?c'
isa_tooth i-shr-c   "s/w_c_we  = 1'b1; w_c = shl_t\[32\];/w_c_we  = 1'b1; w_c = is_shr ? shl_t[31] : shl_t[32];/" 'is_shr ? shl_t\[31\] : shl_t\[32\]' 'isa_(shr_)?c'
isa_tooth i-djnz-lc "s/wire \[15:0\] lc_dec  = cs_lc - 16'd1;/wire [15:0] lc_dec  = (cs_lc == 16'd0) ? 16'd0 : cs_lc - 16'd1;/" "(cs_lc == 16'd0) ? 16'd0" 'isa_(djnz_)?(lc|pc|out|state)'
isa_tooth i-jz-cond "s/d_op\[I_JZ\]:  if (cs_z)  begin/d_op[I_JZ]:  if (cs_c)  begin/" 'I_JZ\]:  if (cs_c)' 'isa_(jz_)?(pc|out|state)'
isa_tooth i-call-lr "s/w_pc = f_tgt; w_lr_we = 1'b1; w_lr = pc_inc;/w_pc = f_tgt; w_lr_we = 1'b1; w_lr = cs_pc;/" 'w_lr = cs_pc;' 'isa_(call_)?lr'
isa_tooth i-ret-pc  "s/          w_pc = cs_lr;/          w_pc = cs_lr + 9'd1;/" "w_pc = cs_lr + 9'd1;" 'isa_(ret_)?(pc|out|state)'
# tier 1: the rest of 7.1 and 7.2, ILLEGAL and the first-fault record
isa_tooth i-sub-c   "/d_op\[I_SUB\]: begin/,/end/s/w_c = ~sum\[32\];/w_c = sum[32];/" 'w_c = sum\[32\];' 'isa_(sub_)?c'
# (CMP's Z from the written data would be no bug: w_rd_data defaults to the adder's sum)
isa_tooth i-cmp-z   "s/z_src  = 3'd2;/z_src  = 3'd0;/" "z_src  = 3'd0;" 'isa_(cmp_)?z'
isa_tooth i-movhi   "s/w_rd_data = {f_imm16, opa\[15:0\]};/w_rd_data = {f_imm16, 16'd0};/" "w_rd_data = {f_imm16, 16'd0};" 'isa_(movhi_)?(rd|r[0-5]|z)'
isa_tooth i-and     "s/w_rd_data = opa & opb;/w_rd_data = opa \& ~opb;/" 'w_rd_data = opa & ~opb;' 'isa_(and_)?(rd|r[0-5]|z)'
isa_tooth i-imm     "s/alu_b   = is_immb ? {16'd0, f_imm16} : opb;/alu_b   = is_immb ? {{16{f_imm16[15]}}, f_imm16} : opb;/" '{{16{f_imm16\[15\]}}, f_imm16}' 'isa_(addi_|cmpi_)?(rd|r[0-5]|c|z)'
isa_tooth i-shl-c   "s/w_c_we  = 1'b1; w_c = shl_t\[32\];/w_c_we  = 1'b1; w_c = is_shr ? shl_t[32] : shl_t[31];/" 'is_shr ? shl_t\[32\] : shl_t\[31\]' 'isa_(shl_)?c'
isa_tooth i-ldsh    "s/d_op\[I_LDSH\]: begin w_sh_we = 1'b1; w_sh = opb; end/d_op[I_LDSH]: begin w_sh_we = 1'b1; w_sh = opa; end/" 'w_sh = opa; end' 'isa_(ldsh_)?sh'
isa_tooth i-jnc     "s/d_op\[I_JNC\]: if (!cs_c)/d_op[I_JNC]: if (cs_c)/" 'd_op\[I_JNC\]: if (cs_c)' 'isa_(jnc_)?(pc|out|state)'
isa_tooth i-ldlc    "s/d_op\[I_LDLC\]: begin w_lc_we = 1'b1; w_lc = f_imm16; end/d_op[I_LDLC]: begin w_lc_we = 1'b1; w_lc = {f_imm16[15:1], 1'b0}; end/" 'w_lc = {f_imm16\[15:1\], 1.b0}' 'isa_(ldlc_)?lc'
isa_tooth i-irq     "s/\.w_irq_code  (insn\[7:0\])/.w_irq_code  (insn[8:1])/" '\.w_irq_code  (insn\[8:1\])' 'isa_[a-z0-9_]*irq[a-z0-9_]*'
isa_tooth i-unlisted "s/illegal_of = ~(|onehot(w\[31:24\]))/illegal_of = (~(|onehot(w[31:24])) \& (w[31:24] != 8'h05))/" "w\[31:24\] != 8'h05" 'isa_[a-z0-9_]*(out|state|ff[a-z0-9_]*)'
isa_tooth i-rsv "s/RSV_R = 24'h03FFFF,/RSV_R = 24'h03FFFE,/" "RSV_R = 24'h03FFFE," 'isa_[a-z0-9_]*(out|state|ff[a-z0-9_]*)'
tooth i-ff-tick esc_core.v "s/ff_cm   ? {f_cause, f_sub, cctx, cs_pc, now} :/ff_cm   ? {f_cause, f_sub, cctx, cs_pc, now + 32'd1} :/" 'cs_pc, now + 32.d1}' esc_core.sby isa_ff_tick_bmc 300

# tier 2: time, HALT, WAIT and the retry grid. reached() itself is registered and pinned by
# the ahead lemma B2, which the isa task assumes, so a bug there would contradict an
# assumption rather than show; the teeth sit at the commit, after it.
isa_tooth i-rdtime  "s/d_op\[I_RDTIME\]: begin w_rd_we = 1'b1; w_rd_data = is_u\[cctx\] ? now_m : now; end/d_op[I_RDTIME]: begin w_rd_we = 1'b1; w_rd_data = now + 32'd1; end/" 'w_rd_data = now + 32.d1; end' 'isa_(rdtime_)?(rd|r[0-5])'
isa_tooth i-sett    "s/d_op\[I_SETT\]:   begin w_tmr_we = 1'b1; w_tmr = opb; end/d_op[I_SETT]:   begin w_tmr_we = 1'b1; w_tmr = opa; end/" 'w_tmr = opa; end' 'isa_(sett_)?tmr'
isa_tooth i-addt    "s/t_add  = d_op\[I_ADDT\] ? {8'd0, f_imm24} :/t_add  = d_op[I_ADDT] ? {{8{f_imm24[23]}}, f_imm24} :/" '{{8{f_imm24\[23\]}}, f_imm24}' 'isa_(addt_)?tmr'
isa_tooth i-waitt   "s/d_op\[I_WAITT\]:  if (!t_rch) outcome = OC_W;/d_op[I_WAITT]:  if (!t_rch || cs_tmr == now) outcome = OC_W;/" 'if (!t_rch || cs_tmr == now)' 'isa_(waitt_)?(out|pc|state)'
# i-halt-q: HALT halts with events still queued. The isa task cannot see it, by design: it
# assumes the design's proved invariants, and this bug breaks one, H3 (esc_ctx.v: a context
# that is not RUNNING has an empty FIFO), so it is scored where H3 is proved, the faulted
# group, bounded from reset (split_bmc.py at depth 12). A bug that breaks an assumed invariant
# must bite that invariant's own proof; the isa pass then covers everything else.
if [ -z "$SEL" ] || [[ " $SEL " == *" i-halt-q "* ]]; then
  d="$W/i-halt-q"; mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  sed -i "s/if (cs_cnta == 3'd0 \&\& !(lu_mine \&\& lv_eng)) w_halt = 1'b1;/if (!(lu_mine \&\& lv_eng)) w_halt = 1'b1;/" "$d/src/esc_core.v"
  n=$(grep -c 'if (!(lu_mine && lv_eng)) w_halt' "$d/src/esc_core.v")
  l=$(grep -n 'if (o_state != ST_RUN) assert (o_cnt == 3.d0);' "$d/src/esc_ctx.v" | cut -d: -f1)
  if [ "$n" != 1 ] || [ -z "$l" ]; then
    echo "NO-BITE i-halt-q   the edit applied $n times (expected once), H3 line '$l'"; fail=1
  else
    s=$(date +%s)
    (cd "$d/formal" && timeout 3600 python3 split_bmc.py --depth 12 faulted) > "$d/split.log" 2>&1
    if grep -qE "^FAIL .*FAILED esc_ctx.v:$l\." "$d/split.log"; then
      printf "BITES   %-10s FAIL in %ss: H3 fails (%s)\n" i-halt-q $(( $(date +%s) - s )) \
        "$(grep -E '^FAIL' "$d/split.log" | sed -E 's/ +/ /g; s/^FAIL [0-9]+ s //' | cut -c1-60)"
    else
      printf "NO-BITE %-10s esc_ctx.v:%s (H3) did not fail\n" i-halt-q "$l"; cat "$d/split.log"; fail=1
    fi
  fi
fi
isa_tooth i-halt-lu "s/if (cs_cnta == 3'd0 \&\& !(lu_mine \&\& lv_eng)) w_halt = 1'b1;/if (cs_cnta == 3'd0) w_halt = 1'b1;/" "if (cs_cnta == 3'd0) w_halt" 'isa_(halt_)?(out|state|pc)'
isa_tooth i-halt-pc "s/          w_pc = cs_pc;/          w_pc = pc_inc;/" '          w_pc = pc_inc;' 'isa_(halt_)?pc'
# the grid: a paired context's next fetch after HALT is PC+1 instead of the HALT, so a waiting
# paired HALT is retried at c+4, not c+2
isa_tooth i-grid    "s/wire        x_stay  = d_op_n\[I_HALT\];/wire        x_stay  = 1'b0;/" "x_stay  = 1'b0;" 'isa_retry_(at|gap|cnt)[0-3]' isa_grid

# tier 3: the event instructions, admission (6.2), the FIFO across the edge and telemetry (7.4).
# The admission tests ahd_now and ahd_tail are registered and pinned by the ahead
# lemmas, which the isa task assumes, so these teeth sit where the commit uses them.
isa_tooth i-full    "/d_op\[I_EMIT\], d_op\[I_EMITR\]/,/end else if/s/if (cs_cnta == 3'd4) begin/if (cs_cnta >= 3'd3) begin/" "if (cs_cnta >= 3'd3) begin" 'isa_(out|state|pc|q_cnt|q[0-3]|ff_[a-z]+|tel_[a-z_]+)'
isa_tooth i-mask    "s/ev_kind == K_DRIVE \&\& f_mask == 8'd0/ev_kind == K_DRIVE \&\& f_mask[7:1] == 7'd0/" "f_mask\[7:1\] == 7'd0" 'isa_(out|state|pc|q_cnt|q[0-3]|ff_[a-z]+|tel_[a-z_]+)'
isa_tooth i-claimed "s/(f_mask \& ~(owned_c \& ~claimed_c))/(f_mask \& ~owned_c)/" '(f_mask & ~owned_c)' 'isa_(out|state|pc|q_cnt|q[0-3]|ff_[a-z]+|tel_[a-z_]+)'
isa_tooth i-order   "/d_op\[I_EMIT\], d_op\[I_EMITR\]/,/w_push = 1'b1;/s/end else if (cs_cnta != 3'd0 \&\& !ahd_tail) begin/end else if (cs_cnta > 3'd1 \&\& !ahd_tail) begin/" "cs_cnta > 3'd1 && !ahd_tail" 'isa_(out|state|pc|q_cnt|q[0-3]|ff_[a-z]+|tel_[a-z_]+)'
isa_tooth i-psub    "s/f_sub = AS_PAST;/f_sub = AS_ORDER;/" "f_sub = AS_ORDER;" 'isa_ff_sub'
isa_tooth i-emitx-c "s/w_c     = x_bit;/w_c     = ~x_bit;/" "w_c     = ~x_bit;" 'isa_c'
isa_tooth i-emitx-sh "s/w_sh    = f_dir ? {cs_sh\[30:0\], 1'b0} : {1'b0, cs_sh\[31:1\]};/w_sh    = f_dir ? {cs_sh[30:0], 1'b1} : {1'b0, cs_sh[31:1]};/" "{cs_sh\[30:0\], 1'b1}" 'isa_sh'
isa_tooth i-emitr   "s/d_op\[I_EMITR\] ? opb\[7:0\] :/d_op[I_EMITR] ? opb[15:8] :/" 'd_op\[I_EMITR\] ? opb\[15:8\] :' 'isa_q[0-3]'
isa_tooth i-entry   "s/{ev_kind, cs_tmr, f_mask, ev_val, insn\[7:0\]}/{ev_kind, cs_tmr, f_mask, ev_val, insn[7:1], 1'b0}/" "insn\[7:1\], 1'b0}" 'isa_q[0-3]'
isa_tooth i-send-z  "/d_op\[I_SEND\]: begin/,/w_push = 1'b1;/s/z_src = 3'd4; w_z = 1'b0;/z_src = 3'd4; w_z = 1'b1;/" "w_z = 1'b1;" 'isa_z'
isa_tooth i-wfull   "s/else if (cm_waitfull \&\& o_wait_full != 16'hFFFF) o_wait_full <= o_wait_full + 16'd1;/else if (cm_waitfull) o_wait_full <= o_wait_full + 16'd1;/" "else if (cm_waitfull) o_wait_full" 'isa_tel_wait_full' isa esc_ctx.v
isa_tooth i-minlead "s/if (w_lead16 < o_min_lead) o_min_lead <= w_lead16;/if (w_lead16 < o_min_lead) o_min_lead <= w_lead16 + 16'd1;/" "o_min_lead <= w_lead16 + 16'd1;" 'isa_tel_min_lead' isa esc_ctx.v

# tier 4: input (7.3), mailboxes (7.5), tape and capture (7.6), line unit (7.7), monitor (7.8):
# each instruction's effect on the context and its hand-off to the unit it uses
isa_tooth i-getp     "s/w_rd_data = {24'd0, sync}; z_src/w_rd_data = {24'd0, sync[7:1], 1'b0}; z_src/" "sync\[7:1\], 1'b0}" 'isa_(rd|r[0-5]|z)'
isa_tooth i-waitp    "s/if (p_match)      begin z_src = 3'd4; w_z = 1'b1; end/if (p_match)      begin z_src = 3'd4; w_z = 1'b0; end/" "if (p_match)      begin z_src = 3'd4; w_z = 1'b0;" 'isa_z'
isa_tooth i-geti     "s/if (cs_hsmp) outcome = OC_W;/if (1'b0) outcome = OC_W;/" "if (1'b0) outcome = OC_W;" 'isa_(out|state|pc|rd|r[0-5]|z|ish)'
isa_tooth i-pop-wait "s/if (cs_rxe) outcome = OC_W;/if (1'b0) outcome = OC_W;/" "if (1'b0) outcome = OC_W;" 'isa_(out|state|pc|rd|r[0-5]|z|mbx_[a-z0-9_]+)'
isa_tooth i-pop-keep "s/w_rd_data = cs_rxh; w_rx_pop = 1'b1;/w_rd_data = cs_rxh; w_rx_pop = 1'b0;/" "w_rd_data = cs_rxh; w_rx_pop = 1'b0;" 'isa_mbx_[a-z0-9_]+'
isa_tooth i-push     "s/if (cs_txf) outcome = OC_W;/if (1'b0) outcome = OC_W;/" "if (1'b0) outcome = OC_W;" 'isa_(out|state|pc|mbx_[a-z0-9_]+)'
isa_tooth i-rxready  "s/w_z = cs_rxe; end/w_z = ~cs_rxe; end/" "w_z = ~cs_rxe;" 'isa_z'
isa_tooth i-txready  "s/w_z = cs_txf; end/w_z = ~cs_txf; end/" "w_z = ~cs_txf;" 'isa_z'
isa_tooth i-tape-a   "s/tp_busy ? (opb\[7:0\] + f_imm16\[7:0\])/tp_busy ? (opb[7:0] + f_imm16[7:0] + 8'd1)/" "f_imm16\[7:0\] + 8'd1)" 'isa_tape_[a-z]+'
isa_tooth i-stt-d    "s/tp_busy ? opa : cap_head;/tp_busy ? opb : cap_head;/" "tp_busy ? opb : cap_head;" 'isa_tape_[a-z]+'
isa_tooth i-tape-w "s/d_op\[I_LDT\], d_op\[I_STT\]: if (lv_port) outcome = OC_W;/d_op[I_LDT], d_op[I_STT]: if (1'b0) outcome = OC_W;/" "d_op\[I_STT\]: if (1'b0)" 'isa_(out|state|pc|rd|r[0-5]|tape_[a-z]+)'
isa_tooth i-capt     "s/\.capt_v(opb)/.capt_v(opa)/" "\.capt_v(opa)" 'isa_capt_[a-z0-9_]+'
isa_tooth i-getc     "s/w_rd_data = cap_status; z_src = 3'd1;/w_rd_data = cap_status; z_src = 3'd0;/" "cap_status; z_src = 3'd0;" 'isa_z'
isa_tooth i-line-ill "s/if (l_op > 4'd3) begin/if (l_op > 4'd4) begin/" "if (l_op > 4'd4) begin" 'isa_(out|state|pc|ff_[a-z]+)'
isa_tooth i-line-own "s/(l_op == 4'd3) ? (lu_owned \&\& !lu_mine)/(l_op == 4'd3) ? 1'b0/" "(l_op == 4'd3) ? 1'b0" 'isa_(out|state|pc|ff_[a-z]+|lu_owne[rd])'
isa_tooth i-send-cxl "s/end else if (lv_eng || lv_cxl) begin/end else if (lv_eng) begin/" "end else if (lv_eng) begin" 'isa_(out|state|pc|q_cnt|z)'
isa_tooth i-tpast    "s/wire        t_rch   = rch_tmr | t_past; /wire        t_rch   = rch_tmr;          /" "t_rch   = rch_tmr;" 'isa_(out|state|pc|z|tpast)'
isa_tooth i-tkeep    "s/(w_tmr_we \& cm_ok) ? t_keep : t_rch;/(w_tmr_we \& cm_ok) ? 1'b0 : t_rch;/" "(w_tmr_we & cm_ok) ? 1'b0 : t_rch;" 'isa_tpast'
isa_tooth i-line-w "s/end else if (l_op != 4'd0 \&\& lv_eng) begin/end else if (l_op > 4'd1 \&\& lv_eng) begin/" "l_op > 4'd1 && lv_eng" 'isa_(out|state|pc)'
isa_tooth i-getl-z "s/z_src = 3'd4; w_z = ~lv_busy;/z_src = 3'd4; w_z = lv_busy;/" "w_z = lv_busy;" 'isa_z'
isa_tooth i-getl-t   "s/w_tmr_we = 1'b1; w_tmr = lu_e; end/w_tmr_we = 1'b1; w_tmr = lu_e + 32'd1; end/" "w_tmr = lu_e + 32'd1" 'isa_tmr'
isa_tooth i-getm-own "s/(f_imm16\[15:1\] == 15'd0 \&\& mon_sel\[cctx\]) ? lu_getm/(f_imm16[15:1] == 15'd0) ? lu_getm/" "(f_imm16\[15:1\] == 15'd0) ? lu_getm" 'isa_(rd|r[0-5]|z)'
isa_tooth i-getm-lu "s/f_imm16 == 16'd4) \&\& lu_mine)/f_imm16 == 16'd4) \&\& lu_owned)/" "f_imm16 == 16'd4) && lu_owned)" 'isa_(rd|r[0-5]|z)'
isa_tooth i-mon-own  "s/mon_sel <= 4'd1 << cctx;/mon_sel <= 4'd1;/" "mon_sel <= 4'd1;" 'isa_(mon_owner|out|state|pc|ff_[a-z]+)'

# and one for each instruction the teeth above leave without one of its own, so every one
# of the 53 has a planted bug its proof must catch
isa_tooth i-mov      "s/d_op\[I_MOV\]:   begin w_rd_we = 1'b1; w_rd_data = opb;/d_op[I_MOV]:   begin w_rd_we = 1'b1; w_rd_data = opa;/" "d_op\[I_MOV\]:   begin w_rd_we = 1'b1; w_rd_data = opa;" 'isa_(rd|r[0-5]|z)'
isa_tooth i-movi     "s/w_rd_data = {16'd0, f_imm16};/w_rd_data = {f_imm16, 16'd0};/" "w_rd_data = {f_imm16, 16'd0};" 'isa_(rd|r[0-5]|z)'
isa_tooth i-or       "s/w_rd_data = opa | opb; z_src/w_rd_data = opa ^ opb; z_src/" "d_op\[I_OR\]:  begin w_rd_we = 1'b1; w_rd_data = opa ^ opb;" 'isa_(rd|r[0-5]|z)'
isa_tooth i-xor      "s/d_op\[I_XOR\]: begin w_rd_we = 1'b1; w_rd_data = opa ^ opb;/d_op[I_XOR]: begin w_rd_we = 1'b1; w_rd_data = opa | opb;/" "d_op\[I_XOR\]: begin w_rd_we = 1'b1; w_rd_data = opa | opb;" 'isa_(rd|r[0-5]|z)'
isa_tooth i-tsti     "s/d_op\[I_TSTI\]: z_src = 3'd3;/d_op[I_TSTI]: z_src = 3'd2;/" "d_op\[I_TSTI\]: z_src = 3'd2;" 'isa_z'
isa_tooth i-stsh     "s/d_op\[I_STSH\]: begin w_rd_we = 1'b1; w_rd_data = cs_sh; end/d_op[I_STSH]: begin w_rd_we = 1'b1; w_rd_data = ~cs_sh; end/" "w_rd_data = ~cs_sh; end" 'isa_(rd|r[0-5])'
isa_tooth i-nop      "s/d_op\[I_NOP\]: ;/d_op[I_NOP]: begin z_src = 3'd4; w_z = 1'b1; end/" "d_op\[I_NOP\]: begin z_src = 3'd4; w_z = 1'b1; end" 'isa_z'
# what a commit hands the line unit and the monitor: with the first two planted, every task passed
# until the isa_hand_* assertions (23 December 2026)
isa_tooth i-hand-luv "s/assign opv     = ev_sel ? ev_v : opv_c;/assign opv     = ev_sel ? ev_v : {opv_c[29:1], ~opv_c[0]};/" "{opv_c\[29:1\], ~opv_c\[0\]}" 'isa_hand_luv' isa_hand esc_line.v
isa_tooth i-hand-mon "s/mon_opa = opa, mon_opb = opb;/mon_opa = opb, mon_opb = opa;/" "mon_opa = opb, mon_opb = opa;" 'isa_hand_monv' isa_hand
isa_tooth i-hand-lu  "s/lu_cm \& (l_op == 4'd2), lu_cm \& (l_op == 4'd1),/lu_cm \& (l_op == 4'd1), lu_cm \& (l_op == 4'd2),/" "lu_cm & (l_op == 4'd1), lu_cm & (l_op == 4'd2)," 'isa_hand_lu' isa_hand
isa_tooth i-jmp      "s/d_op\[I_JMP\]: begin seq = 1'b0; w_pc = f_tgt; end/d_op[I_JMP]: begin seq = 1'b0; w_pc = f_tgt + 9'd1; end/" "w_pc = f_tgt + 9'd1; end" 'isa_(pc|out|state)'
isa_tooth i-jnz      "s/d_op\[I_JNZ\]: if (!cs_z) begin/d_op[I_JNZ]: if (cs_z) begin/" "d_op\[I_JNZ\]: if (cs_z) begin" 'isa_(pc|out|state)'
isa_tooth i-jc       "s/d_op\[I_JC\]:  if (cs_c)  begin/d_op[I_JC]:  if (cs_z)  begin/" "d_op\[I_JC\]:  if (cs_z)  begin" 'isa_(pc|out|state)'
isa_tooth i-addtr    "s/{8'd0, f_imm24} : opb;/{8'd0, f_imm24} : opa;/" "{8'd0, f_imm24} : opa;" 'isa_tmr'
isa_tooth i-sample   "s/end else if (ev_kind == K_DRIVE \&\& f_mask == 8'd0) begin/end else if (f_mask == 8'd0) begin/" "end else if (f_mask == 8'd0) begin" 'isa_(out|state|pc|q_cnt|q[0-3]|ff_[a-z]+|tel_[a-z_]+)'

# D: the digest teeth, scored on the bounded run from reset (dg_bmc, depth 12): each bites when
# that run FAILS, a real trace from reset, on a dg_* assertion matching WANT. The unmutated design
# passes dg_bmc and the unbounded dg. (An induction failure alone is not scored: its start state
# need not be reachable.) Every tooth fails by step 9, each in under a minute.
# dg_tooth NAME SED PLANTED_REGEX WANT
dg_tooth() {
  local name=$1 expr=$2 pat=$3 want=$4 d="$W/$1"
  if [ -n "$SEL" ] && ! [[ " $SEL " == *" $name "* ]]; then return; fi
  mkdir -p "$d"; cp -r "$REPO/src" "$REPO/formal" "$d/"
  local before after
  before=$(grep -c -- "$pat" "$d/src/esc_core.v")
  sed -i "$expr" "$d/src/esc_core.v"
  after=$(grep -c -- "$pat" "$d/src/esc_core.v")
  if [ $((after - before)) -ne 1 ]; then
    printf "NO-BITE %-10s the edit applied %d times (expected once): %s\n" "$name" $((after - before)) "$expr"
    fail=1; return
  fi
  local s; s=$(date +%s)
  (cd "$d/formal" && timeout 3600 sby -f esc_core.sby dg_bmc) > "$d/sby.log" 2>&1
  local done; done=$(grep -E 'DONE \(' "$d/sby.log" | tail -1 | sed 's/.*DONE/DONE/')
  local got; got=$(grep -oE 'failed assertion esc_core\.u_dg\.dg_[a-z0-9_]+' "$d/sby.log" | sed 's/.*u_dg\.//' | sort -u)
  local step; step=$(grep -oE 'Assert failed in step [0-9]+|Checking assertions in step [0-9]+' "$d/sby.log" | grep -oE '[0-9]+$' | tail -1)
  if [[ "$done" == "DONE (FAIL"* ]] && printf '%s\n' "$got" | grep -qxE "$want"; then
    printf "BITES   %-10s %s in %ss: step %s, fails on %s\n" "$name" "$done" $(( $(date +%s) - s )) "${step:-?}" "$(echo $got)"
  else
    printf "NO-BITE %-10s %s in %ss (failed: %s; wanted %s)\n" "$name" "${done:-no verdict}" \
      $(( $(date +%s) - s )) "$(echo ${got:-none})" "$want"
    tail -5 "$d/sby.log"; fail=1
  fi
}
dg_tooth dg-poly   "s/DG_POLY = 32'h04C11DB7;/DG_POLY = 32'h04C11DB6;/" "DG_POLY = 32'h04C11DB6;" 'dg_(eq|rd16)'
dg_tooth dg-stop   "/^        dg <= 32'hFFFF_FFFF;/,/if (dg_act) dg <= dg_n;/ s/end else if (run \&\& !stop) begin/end else if (run) begin/" "end else if (run) begin" 'dg_(eq|rd16)'
dg_tooth dg-ldt    "s/ ^ (ld_v ? tape_rdata : 32'd0);/;/" "w_rd_data : 32'd0);$" 'dg_(eq|rd16)'
dg_tooth dg-oc     "s/{16'd0, outcome, cctx, 3'd0, cs_pc}/{18'd0, cctx, 3'd0, cs_pc}/" "{18'd0, cctx, 3'd0, cs_pc}" 'dg_(eq|rd16)'
dg_tooth dg-order  "s/{uio_oe, uio_out, 3'd0, ob_low, 8'd0}/{uio_out, uio_oe, 3'd0, ob_low, 8'd0}/" "{uio_out, uio_oe, 3'd0, ob_low, 8'd0}" 'dg_eq'
dg_tooth dg-span   "s/{16'd0, outcome, cctx, 3'd0, cs_pc}/{16'd0, outcome, cctx, 4'd0, cs_pc[7:0]}/" "cctx, 4'd0, cs_pc\[7:0\]}" 'dg_(eq|rd16)'
dg_tooth dg-bankb  "s/wire \[4:0\]  ob_low = ~ob_out;/wire [4:0]  ob_low = ob_out;/" "ob_low = ob_out;" 'dg_(eq|l_prev)'
dg_tooth dg-act16  "s/({ob_low, uio_oe, uio_out} != dg_prev)/({uio_oe, uio_out} != dg_prev[15:0])/" "!= dg_prev\[15:0\])" 'dg_(eq|rd16|l_prev)'
dg_tooth dg-start0 "s/\.en(start | (run \& ~stop \& dg_mv))/.en(run \& ~stop \& ~start \& dg_mv)/" "en(run & ~stop & ~start & dg_mv)" 'dg_l_prev'
dg_tooth dg-act    "s/if (dg_act) dg <= dg_n;/if (1'b1) dg <= dg_n;/" "if (1'b1) dg <= dg_n;" 'dg_(eq|rd16)'
dg_tooth dg-rd16   "s/5'd16: dbg_rdata = dg;/5'd16: dbg_rdata = dg_n;/" "dbg_rdata = dg_n;" 'dg_rd16'
dg_tooth dg-rst    "/^    if (!rst_n) begin$/{n;s/dg <= 32'hFFFF_FFFF;/dg <= 32'd0;/}" "dg <= 32'd0;" 'dg_(eq|rd16|pre)'

# ---- 9.1, the line unit of a pair with an understudy. lp-*: the understudy sees the unit in its own cycle instead of its
# lead's; a lead's request with the operand of whoever commits next, or taken when nobody of the pair goes on, or thrown
# away; the booked cycle kept over a stop; a refused CONFIG that marks a context the host had stopped, or names it; the pair's
# pins let go with its first context; a context's own slots lent to one of the two alone. lpn-*: the difference flag blind to
# an operand (then the lead may ask the unit for what the understudy does not). r6-*: a register that does not exist, or the
# third bit of a register's number, dropped.
isa_tooth lp-busy  "s/lv_busy   = lu_cu ? lub_u : lu_busy;/lv_busy   = lu_busy;/" "lv_busy   = lu_busy;" 'isa_(out|state|pc|z|rd|r[0-5]|tmr|tpast)'
isa_tooth lp-eng   "s/lv_eng    = lu_cu ? lue_u : lu_engaged;/lv_eng    = lu_engaged;/" "lv_eng    = lu_engaged;" 'isa_(out|state|pc|q_cnt|z)'
isa_tooth lp-opv   "s/assign opv     = ev_sel ? ev_v : opv_c;/assign opv     = opv_c;/" "assign opv     = opv_c;" 'isa_hand_luv' isa_hand esc_line.v
isa_tooth lp-surv  "s/assign ev_use  = ev_sel \& surv\[ev_p\] \& ~halt;/assign ev_use  = ev_sel;/" "assign ev_use  = ev_sel;" 'isa_hand_lu' isa_hand esc_line.v
isa_tooth lp-lost  "s/wire   ev_sel  = ev_op \& ~drv_n\[ev_p\];/wire   ev_sel  = 1'b0;/" "ev_sel  = 1'b0;" 'isa_hand_luv?' isa_hand esc_line.v
ff_tooth  lp-ff    's/lu_owner\[0\] | (lu_pair & ~lu_cfgd\[lu_owner\])/lu_owner[0]/' 'lu_ffc  = {lu_owner[1], lu_owner[0]};'
tooth lp-pins esc_pins.v 's/ | (lu_pair \& ~lu_on \& lu_sel\[k\])}}/}}/' '{13{dead_k\[k\] | rs_k\[k\]}}' esc_pins.sby bmc 3600
tooth lp-keep esc_pins.v "s/\& ~(lu_pair \& lu_on \& lu_sel\[k\] ? to_phys(lu_bank, lu_claimed) : 13'd0);/;/" '^ *;$' esc_pins.sby bmc 3600
tooth lp-both esc_pins.v "s/wire \[12:0\] un_val = (uc_val \& ~ul) | (lv \& ul)/wire [12:0] un_val = uc_val/" 'un_val = uc_val' esc_pins.sby bmc 3600
tooth lp-lent esc_core.v 's/ \& {lent\[3\] ~^ lent\[2\], lent\[1\] ~^ lent\[0\]};/;/' '&ctx_enable\[1:0\]};' esc_core.sby ahead 3600
ind_tooth lpn-ask esc_line.v "s/ | ((|ku) \& (ev_v != opv_c))$//" "((ev_ops \& {5{e}}) != ku)$" esc_under_ni.sby lu 'esc_ni_env'
isa_tooth r6-six   "s/ | noreg_of(onehot(w\[31:24\]), {w\[23\], w\[21\], w\[19\], w\[18\], w\[15\], w\[13\]});/;/" "rsv_of(onehot(w\[31:24\]))));$" 'isa_[a-z0-9_]*(out|state|tape_none|ff[a-z0-9_]*)'
isa_tooth r6-rd    "s/  wire \[2:0\]  f_rd    = {insn\[19\], insn\[23:22\]};/  wire [2:0]  f_rd    = {1'b0, insn[23:22]};/" "f_rd    = {1'b0," 'isa_(rd|r[0-5])'
tooth r6-rs esc_core.v "s/{p2_insn\[18\], p2_insn\[21:20\]}/{1'b0, p2_insn[21:20]}/" "{1'b0, p2_insn\[21:20\]}" esc_core.sby ahead 3600

[ $fail = 0 ] && echo "every tooth bites" || echo "a tooth did not bite: the proof it stands for cannot be trusted"
exit $fail
