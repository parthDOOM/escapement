; The puzzle chip of the 2026 ASIC reverse-engineering puzzle (its source is credited in the docs),
; emulated: the chip is sent an 11 x 11 Star Battle board one cell per clock and answers
; with a 16-byte message, one byte per clock. Its behaviour is the gate netlist recovered
; from the puzzle's GDS, restated as sw/escmodels/starchip.py and test/puzzle/starchip_ref.v
; (proved equivalent to that netlist) and checked here against the reference model.
;
; Pins, as on the puzzle chip:
;   inputs   clk B0, rst_n B1, enable B2, I B3       (ui_in[3], [4], [5], [6])
;   outputs  success B4 (uo_out[7]); O[7:0] on uio[7:0], push-pull
; A context sees one bank, so two contexts share the work through the tape:
;   CK (bank B) watches clk and rst_n, checks the board, drives success, and keeps the
;      byte O should show in tape word OB;
;   MR (bank A) copies OB onto uio[7:0] every 10 ticks.
; Both contexts are paired (.pair: each also takes the slot of context k ^ 2, which stays
; off), so each commits every 2 ticks instead of 4: polls, checks and the reset's relay to O
; take half the time.
;
; Behaviour (the netlist's): every rising clk edge with rst_n high and enable high takes I
; as the next cell, row by row; the edge after the 121st cell shows the verdict on success
; and the reply's first byte on O, then one byte per edge (bytes 1 to 15; the last is 0 in
; every reply), and nothing more until reset. rst_n low clears everything at once. Replies:
; "(* TWO STARS *)" with success high for a valid board (two stars in every row, column and
; region, none touching, even diagonally); 'TWO"NOT TOUCH' when the counts are right but
; stars touch; "EMPTY SKY" for no star; "BIG BANG" for all 121; "TRY AGAIN" otherwise.
; FLOAT: the touching reply depends on one net that nothing drives in the puzzle's GDS; the
; build takes it as 0 (the default) or 1 (bytes 3, 12, 13 and 14 differ).
;
; How it checks, per enabled edge (registers: r0 the cells shifted in, with an empty
; column after each row so that left, up-left, up and up-right are window bits 1, 13, 12
; and 11; r1 the cell number k in bits 6:0, the current row's stars in 11:8 and all stars
; in 18:12; r2, r3 scratch): a star bumps its column's and region's counts in the tape
; (descriptor DESC[k] names them) and sets TOUCH if a neighbour is a star; a row is
; checked at its end, a column at its last cell, a region at its last cell, and any count
; other than 2 sets BAD. The verdict is then read from the star count, BAD and TOUCH.
;
; Timing, in ticks of the chip's clock (40 ns at 25 MHz), from polls alone (inputs lag the
; pads by 2 ticks). rst_n, enable and I change at the falling clk edge; O and success are
; read just before the next rising edge.
;   CLK_PERIOD  shortest clk period (142 ticks, 5.68 us: about 176 kHz)
;   CLK_HIGH    shortest high phase
;   CLK_LOW     shortest low phase, which is also the time rst_n low takes to clear O and
;               success, and the setup time of enable and I
; The checker restarts its poll a fixed time after each edge it sees, so where a poll falls
; is set by the phase before it, not by where the clock starts; the mirror's loop runs free.
; So each limit holds with the other phase over 10 consecutive values (the checker's poll
; loop), each at 20 starts (the mirror's 10-tick loop, and the 4-tick grid on which the
; WAITP for the end of a reset retries, which sets the phase the checker's polls keep for
; the whole frame), on a full board (sent after an idle edge, and from the first edge after
; the reset), a reset during the reply and a reset one edge long. sw/tests/test_puzzle_chip.py
; checks each at its limit and one tick past it, where some alignment must miss the model.
; Until 6 December the program was unpaired and rated 248, 20 and 65 ticks from tests that
; swept only the start, which moves the mirror but never the checker: a reset could take up
; to 105 ticks to clear O.
.equ CLK_PERIOD, 142
.equ CLK_HIGH,   10
.equ CLK_LOW,    37

.default CK,     0          ; the checker context (bank B)
.default MR,     1          ; the O mirror context (bank A)
.default FLOAT,  0          ; value taken for the undriven net (touching reply only)
.assert (FLOAT == 0) | (FLOAT == 1), FLOAT is 0 or 1
.assert CK != MR, two contexts
.assert (CK ^ MR) != 2, each context's pair partner (k ^ 2) stays off

.equ CLK,   1 << 0          ; bank B logical pins
.equ RST,   1 << 1
.equ EN,    1 << 2
.equ IN,    1 << 3
.equ SUCC,  1 << 4
.equ LAT,   7               ; RDTIME..EMIT is 6 ticks (paired): deadline lead 1
.equ MPER,  10              ; mirror: one loop, LDT..LDT (the instruction after LDT waits 4)
.equ MLEAD, 3               ; mirror: RDTIME..EMITR is 12 ticks, deadline 3 + MPER = 13 (lead 1)
.equ FAR,   0xFFFFFF
.equ STAR,  0x1100          ; r1: this row's stars + 1, all stars + 1
.equ ROWC,  0x0F00          ; r1: this row's stars
.equ NBR,   (1 << 1) | (1 << 11) | (1 << 12) | (1 << 13)

; tape
.equ DESC,  0               ; 121 descriptors: [7:0] column count's word, [15:8] flags,
                            ; [23:16] region count's word
.equ COL,   121             ; 11 column counts
.equ REG,   132             ; 11 region counts
.equ TOUCH, 143             ; 1: two stars touch
.equ BAD,   144             ; 1: a row, column or region did not have exactly 2 stars
.equ OB,    145             ; the byte O shows (MR drives it)
.equ T_SUCC,  160           ; the five replies, 16 bytes each, one per word
.equ T_TRY,   176
.equ T_EMPTY, 192
.equ T_BANG,  208
.equ T_TOUCH, 224
.equ ROWEND, 1 << 8         ; descriptor flags: the row, column or region ends here
.equ COLEND, 2 << 8
.equ REGEND, 4 << 8
.equ LAST,   8 << 8         ; the 121st cell

.bank  CK
.entry CK, reset
.pair  CK
.own   B4, CK
.entry MR, mirror
.pair  MR
.own   0, MR
.own   1, MR
.own   2, MR
.own   3, MR
.own   4, MR
.own   5, MR
.own   6, MR
.own   7, MR

; Cell k = 11 * row + column. The region map is the puzzle's (recovered from its netlist).
.tape DESC +   0, 0x840079, 0x84007A, 0x84007B, 0x84007C, 0x84007D, 0x85007E, 0x85007F, 0x860080, 0x870081, 0x870082, 0x880183
.tape DESC +  11, 0x840079, 0x84007A, 0x89007B, 0x84007C, 0x84007D, 0x85007E, 0x86007F, 0x860080, 0x870081, 0x870082, 0x880183
.tape DESC +  22, 0x840079, 0x84007A, 0x89007B, 0x85007C, 0x85007D, 0x85007E, 0x85007F, 0x860080, 0x860081, 0x870482, 0x880183
.tape DESC +  33, 0x840079, 0x84007A, 0x89007B, 0x85007C, 0x8A007D, 0x8A007E, 0x8A007F, 0x880080, 0x860081, 0x860482, 0x880183
.tape DESC +  44, 0x890079, 0x84047A, 0x89007B, 0x85007C, 0x8A007D, 0x88007E, 0x88007F, 0x880080, 0x880081, 0x880082, 0x880183
.tape DESC +  55, 0x890079, 0x89007A, 0x89047B, 0x85007C, 0x8A007D, 0x8A007E, 0x8A007F, 0x880080, 0x8B0081, 0x8B0082, 0x8B0183
.tape DESC +  66, 0x850079, 0x85007A, 0x85007B, 0x85007C, 0x85007D, 0x85007E, 0x8A007F, 0x880080, 0x8B0081, 0x8C0082, 0x8C0183
.tape DESC +  77, 0x850079, 0x8D007A, 0x8D007B, 0x8D007C, 0x8A007D, 0x8A007E, 0x8A047F, 0x880080, 0x8B0081, 0x8C0082, 0x8C0183
.tape DESC +  88, 0x850079, 0x8D007A, 0x8D007B, 0x8E007C, 0x88007D, 0x88007E, 0x88007F, 0x880080, 0x8B0081, 0x8C0082, 0x8C0583
.tape DESC +  99, 0x850079, 0x85007A, 0x8D007B, 0x8E007C, 0x8E007D, 0x88007E, 0x88007F, 0x880080, 0x8B0081, 0x8B0082, 0x8B0583
.tape DESC + 110, 0x850679, 0x8D027A, 0x8D067B, 0x8E067C, 0x88027D, 0x88027E, 0x88027F, 0x880280, 0x880281, 0x880282, 0x880F83
.tape T_SUCC,  0x28, 0x2A, 0x20, 0x54, 0x57, 0x4F, 0x20, 0x53, 0x54, 0x41, 0x52, 0x53, 0x20, 0x2A, 0x29, 0x00
.tape T_TRY,   0x54, 0x52, 0x59, 0x20, 0x41, 0x47, 0x41, 0x49, 0x4E, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
.tape T_EMPTY, 0x45, 0x4D, 0x50, 0x54, 0x59, 0x20, 0x53, 0x4B, 0x59, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
.tape T_BANG,  0x42, 0x49, 0x47, 0x20, 0x42, 0x41, 0x4E, 0x47, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
.if FLOAT
.tape T_TOUCH, 0x54, 0x57, 0x4F, 0x20, 0x4E, 0x4F, 0x54, 0x20, 0x54, 0x4F, 0x55, 0x43, 0x4A, 0x02, 0x10, 0x00
.else
.tape T_TOUCH, 0x54, 0x57, 0x4F, 0x22, 0x4E, 0x4F, 0x54, 0x20, 0x54, 0x4F, 0x55, 0x43, 0x48, 0x00, 0x00, 0x00
.endif

; ---- CK: reset (also the start). O and success go low (OB first: O's relay through MR is
; the longer one), the counts are cleared, then it waits for rst_n high. Clock edges while
; rst_n is low do nothing, as on the chip.
reset:
    MOVI  r0, 0
    STT   r0, r0, OB
    RDTIME r3
    SETT  r3
    ADDT  LAT
    EMIT  SUCC, 0, SUCC
    MOVI  r1, 0
    STT   r0, r0, COL + 0
    STT   r0, r0, COL + 1
    STT   r0, r0, COL + 2
    STT   r0, r0, COL + 3
    STT   r0, r0, COL + 4
    STT   r0, r0, COL + 5
    STT   r0, r0, COL + 6
    STT   r0, r0, COL + 7
    STT   r0, r0, COL + 8
    STT   r0, r0, COL + 9
    STT   r0, r0, COL + 10
    STT   r0, r0, REG + 0
    STT   r0, r0, REG + 1
    STT   r0, r0, REG + 2
    STT   r0, r0, REG + 3
    STT   r0, r0, REG + 4
    STT   r0, r0, REG + 5
    STT   r0, r0, REG + 6
    STT   r0, r0, REG + 7
    STT   r0, r0, REG + 8
    STT   r0, r0, REG + 9
    STT   r0, r0, REG + 10
    STT   r0, r0, TOUCH
    STT   r0, r0, BAD
rst_wait:
    ADDT  FAR
    WAITP RST, RST
    JNZ   rst_wait

; ---- the board: one cell per enabled edge
frame:
    CALL  edge
    TSTI  r3, EN
    JZ    frame
    LDT   r2, r1, DESC
    TSTI  r3, IN
    JZ    blank
    ADDI  r1, STAR
    SHL   r0, 1
    ADDI  r0, 1
    MOVI  r3, NBR
    AND   r3, r0
    JZ    count
    MOVI  r3, 1
    STT   r3, r3, TOUCH - 1
count:
    LDT   r3, r2, 0             ; the column's count + 1
    ADDI  r3, 1
    STT   r3, r2, 0
    SHR   r2, 16
    LDT   r3, r2, 0             ; the region's count + 1
    ADDI  r3, 1
    STT   r3, r2, 0
    LDT   r2, r1, DESC
    JMP   finish
blank:
    SHL   r0, 1
finish:                         ; r2 = DESC[k]: check what ends at this cell
    TSTI  r2, ROWEND
    JZ    f_col
    SHL   r0, 1                 ; the empty column between rows
    TSTI  r1, ROWC & ~0x0200    ; the row's count is 2: bit 9 alone
    JNZ   row_bad
    TSTI  r1, 0x0200
    JZ    row_bad
row_clr:
    MOVI  r3, ROWC
    AND   r3, r1
    SUB   r1, r3
f_col:
    TSTI  r2, COLEND
    JZ    f_reg
    LDT   r3, r2, 0
    CMPI  r3, 2
    JZ    f_reg
    MOVI  r3, 1
    STT   r3, r3, BAD - 1
f_reg:
    TSTI  r2, REGEND
    JZ    f_next
    SHR   r2, 16
    LDT   r3, r2, 0
    CMPI  r3, 2
    JZ    f_next
    MOVI  r3, 1
    STT   r3, r3, BAD - 1
f_next:
    ADDI  r1, 1
    LDT   r2, r1, (DESC - 1) & 0xFF   ; this cell's descriptor again (r1 holds k + 1), for LAST
    TSTI  r2, LAST
    JZ    frame

; ---- the next edge shows the verdict and the reply's first byte
    CALL  edge
    MOVI  r0, 0
    MOV   r3, r1
    SHR   r3, 12                ; the number of stars
    JZ    v_empty
    CMPI  r3, 121
    JZ    v_bang
    LDT   r3, r0, BAD
    TSTI  r3, 1
    JNZ   v_try
    LDT   r3, r0, TOUCH
    TSTI  r3, 1
    JNZ   v_touch
    MOVI  r1, T_SUCC
    LDT   r2, r1, 0
    STT   r2, r0, OB
    RDTIME r3
    SETT  r3
    ADDT  LAT
    EMIT  SUCC, SUCC, SUCC
    JMP   replying
v_empty:
    MOVI  r1, T_EMPTY
    JMP   show
v_bang:
    MOVI  r1, T_BANG
    JMP   show
v_try:
    MOVI  r1, T_TRY
    JMP   show
v_touch:
    MOVI  r1, T_TOUCH
show:
    LDT   r2, r1, 0
    STT   r2, r0, OB
replying:                       ; bytes 1 to 15 on the next 15 edges
    LDLC  16
reply:
    CALL  edge
    DJNZ  r_next
done:                           ; byte 15 (0) stays until reset
    CALL  edge
    JMP   done
r_next:
    ADDI  r1, 1
    LDT   r2, r1, 0
    STT   r2, r0, OB
    JMP   reply

row_bad:
    MOVI  r3, 1
    STT   r3, r3, BAD - 1
    JMP   row_clr

; ---- wait for a rising edge of clk; return with r3 = the pins sampled with clk high.
; rst_n low at any poll goes to reset (the link is dropped).
edge:
e_lo:
    GETP  r3
    TSTI  r3, RST
    JZ    reset
    TSTI  r3, CLK
    JNZ   e_lo
e_hi:
    GETP  r3
    TSTI  r3, RST
    JZ    reset
    TSTI  r3, CLK
    JZ    e_hi
    RET

; ---- MR: O[7:0] = tape[OB], driven every MPER ticks with a lead of 1
mirror:
    MOVI  r1, 0
    RDTIME r2
    SETT  r2
    ADDT  MLEAD
m_loop:
    LDT   r0, r1, OB
    ADDT  MPER
    EMITR 0xFF, r0, 0xFF
    JMP   m_loop
