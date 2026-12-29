; rc5: rc5_top
; Written by `python -m escrtl` from the chip's Verilog; do not edit.
; Source: https://github.com/jeanthom/tt02-rc5-receiver at 03662a9, Jean Thomas, Apache-2.0.
;
; B0: io_in[0]
; B1: io_in[1]
; B2: io_in[2]
; A0, A1, A2, A3, A4, A5, A6: outputs
;
; rc5_sr[13]: r2
; counter[4]: r3
; rc5_active[1]: r1 bit 8
; control[1]: r1 bit 9
; rc5_o_valid[1]: r1 bit 10
; control_d[1]: r1 bit 11
; command[6]: tape 0
; rc5_counter[4]: tape 1

.equ CTX, 0
.equ HLP, 1
.equ STEP, 116               ; ticks of the longest step, with the jump back to the poll
.equ PERIOD, 146             ; shortest period of the chip's clock
.equ HIGH, 8                  ; shortest high phase
.equ LOW, 8                   ; shortest low phase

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
.tape 2, 0x3F, 0x06, 0x5B, 0x4F, 0x66, 0x6D, 0x7C, 0x07, 0x7F, 0x67
.tape 18, 0x3F

; ---- the other bank: its inputs go to the tape for the chip, the chip's outputs come from there
.equ OB, 18
helper:
    MOVI   r1, 0
    RDTIME r2
    SETT   r2
    ADDT   4
h_loop:
    LDT    r0, r1, OB
    ADDT   10
    EMITR  0x7F, r0, 0x7F
    JMP    h_loop

; ---- the chip
start:
    MOVI   r1, 0
    MOVI   r2, 0
    MOVI   r3, 0
loop:
    GETP   r0
    TSTI   r0, 1
    JNZ    loop
edge:
    GETP   r0
    TSTI   r0, 1
    JZ     edge
step:
    TSTI   r0, 2
    JZ     N63
    ; counter <= 4'd0
    MOVI   r3, 0
    ; rc5_counter <= 4'd13
    MOVI   r4, 13
    STT    r4, r1, 1
    ; rc5_sr <= 13'd0
    MOVI   r2, 0
    ; rc5_o_valid <= 1'd0; control_d <= 1'd0; rc5_active <= 1'd0
    MOVI   r5, 0xf200
    AND    r1, r5
N2:
    ; =tape <= mem(=table1, counter)
    LDT    r4, r3, 2              ; =table1[counter]
    STT    r4, r1, 18             ; the outputs of the other bank
    JMP    loop
N63:
    TSTI   r1, 0x400              ; rc5_o_valid
    JZ     N41
    TSTI   r1, 0x800              ; control_d
    JZ     N57
    TSTI   r1, 0x200              ; control
    JNZ    N46
N55:
    LDT    r4, r1, 0              ; command
    CMPI   r4, 16
    JNZ    N51
    ; counter <= add(counter, 4'd1)
    ADDI   r3, 1
N48:
    SHL    r3, 28
    SHR    r3, 28
N46:
    ; control_d <= control
    MOVI   r4, 0xf700
    AND    r1, r4
    TSTI   r1, 0x200              ; control
    JZ     N41
    ADDI   r1, 0x800
N41:
    TSTI   r1, 0x100              ; rc5_active
    JZ     N14
    ; rc5_o_valid <= eq(rc5_counter, 4'd0)
    MOVI   r4, 0xfb00
    AND    r1, r4
    LDT    r4, r1, 1              ; rc5_counter
    CMPI   r4, 0
    JNZ    N33
    ADDI   r1, 0x400
N33:
    CMPI   r4, 0
    JNZ    N23
    ; command <= rc5_sr[0+:6]
    MOVI   r5, 63
    AND    r5, r2
    STT    r5, r1, 0
    ; control <= rc5_sr[11+:1]; rc5_active <= 1'd0
    MOVI   r4, 0xfc00
    AND    r1, r4
    TSTI   r2, 0x800
    JZ     N23
    ADDI   r1, 0x200
N23:
    ; rc5_counter <= add(rc5_counter, 4'd15)
    LDT    r4, r1, 1              ; rc5_counter
    ADDI   r4, 15
    SHL    r4, 28
    SHR    r4, 28
    STT    r4, r1, 1
    ; rc5_sr <= cat(2, rc5_sr[0+:12])
    SHL    r2, 20
    SHR    r2, 19
    TSTI   r0, 4
    JZ     N2
N3:
    ADDI   r2, 1
    JMP    N2
N14:
    ; rc5_o_valid <= 1'd0; rc5_active <= 2
    MOVI   r4, 0xfb00
    AND    r1, r4
    TSTI   r0, 4
    JZ     N9
    ADDI   r1, 0x100
N9:
    TSTI   r0, 4
    JZ     N2
    ; rc5_counter <= 4'd12
    MOVI   r4, 12
    STT    r4, r1, 1
    ; rc5_sr <= cat(1'd1, rc5_sr[0+:12])
    SHL    r2, 20
    SHR    r2, 19
    JMP    N3
N51:
    CMPI   r4, 17
    JNZ    N46
    ; counter <= add(counter, 4'd15)
    ADDI   r3, 15
    JMP    N48
N57:
    TSTI   r1, 0x200              ; control
    JNZ    N55
    JMP    N46
