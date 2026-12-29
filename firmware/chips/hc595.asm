; hc595: tt_um_ttl74hc595_v2
; Written by `python -m escrtl` from the chip's Verilog; do not edit.
; Source: https://github.com/splinedrive/74hc595 at 91bd977, Hirosh Dabui, Apache-2.0.
;
; B0: ui_in[0]
; B1: ui_in[1]
; B2: ui_in[2]
; B3: ui_in[3]
; B4: ui_in[4]
; A0, A1, A2, A3, A4, A5, A6, A7: outputs
;
; shift_reg[8]: r3
; was B2[1]: r2, the pins at the last step
; was B3[1]: r2, the pins at the last step
; uio_out[8]: tape 0

.equ CTX, 0
.equ HLP, 1
.equ STEP, 48               ; ticks of the longest step, with the jump back to the poll
.equ PERIOD, 88             ; shortest time from one change of the pins to the next

.bank  CTX
.entry CTX, start
.pair  CTX
.entry HLP, helper
.pair  HLP
.own   0, HLP
.own   1, HLP
.own   2, HLP
.own   3, HLP
.own   4, HLP
.own   5, HLP
.own   6, HLP
.own   7, HLP
.tape 1, 0x100

; ---- the other bank: its inputs go to the tape for the chip, the chip's outputs come from there
.equ OB, 1
helper:
    MOVI   r1, 0
    RDTIME r2
    SETT   r2
    ADDT   4
h_loop:
    LDT    r0, r1, OB
    ADDT   16
    TSTI   r0, 0x100
    JZ     h_off0
    EMITR  0xFF, r0, 0xFF
    JMP    h_on0
h_off0:
    EMITR  0xFF, r0, 0
    NOP
h_on0:
    JMP    h_loop

; ---- the chip
start:
    MOVI   r1, 0
    MOVI   r3, 0
    GETP   r0
    MOV    r2, r0
    JMP    step
again:
loop:
    GETP   r0
    CMP    r0, r2
    JZ     loop
step:
    TSTI   r0, 1
    JZ     N9
    TSTI   r0, 4
    JNZ    N18
    TSTI   r2, 4                  ; was B2
    JZ     N18
    ; uio_out <= shift_reg
    STT    r3, r1, 0
N18:
    TSTI   r0, 8
    JNZ    N6
    TSTI   r2, 8                  ; was B3
    JZ     N6
    ; shift_reg <= cat(1, shift_reg[0+:7])
    SHL    r3, 25
    SHR    r3, 24
    TSTI   r0, 2
    JZ     N6
    ADDI   r3, 1
N6:
    ; =tape <= cat(uio_out, not(4))
    LDT    r4, r1, 0              ; uio_out
    TSTI   r0, 16
    JNZ    N2
    ADDI   r4, 0x100
N2:
    STT    r4, r1, 1              ; the outputs of the other bank
    MOV    r2, r0
    JMP    again
N9:
    ; uio_out <= 8'd0
    MOVI   r4, 0
    STT    r4, r1, 0
    ; shift_reg <= 8'd0
    MOVI   r3, 0
    JMP    N6
