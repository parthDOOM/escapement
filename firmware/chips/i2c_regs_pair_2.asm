; i2c_regs: tt_um_sanojn_ttrpg_dice, program 2 of 2
; Written by `python -m escrtl` from the chip's Verilog; do not edit.
; Source: https://github.com/sanojn/tt06_ttrpg_dice at 9652a95, Jonas Nilsson, Apache-2.0.
;
; A0: outputs
; i2c_sda_d[4]: r2
; IOctrl[8]: r3
; i2c_bus_start[1]: r1 bit 8
; i2c_bus_stop[1]: r1 bit 9
; io_oe[1]: r1 bit 10
; pwm[8]: tape 27
; i2c_scl_d[4]: tape 28
; i2c_last_event[2]: tape 29

.equ CTX, 1
.equ FIRST, 64              ; the tick of the first sample, for both programs
.equ SYNC, 160              ; both have read what the other had before the step
.equ DONE, 160              ; both have left their new values on the tape
.default PERIOD, 196           ; ticks per clock of the chip
.default OUT, 194              ; ticks from a sample to its outputs
.assert PERIOD % 4 == 0, a wait for a tick ends on a grid of four
.assert PERIOD >= 196, the longest step has to fit

.entry CTX, start
.pair  CTX
.span  CTX
.own   0, CTX

start:
    RDTIME r0
    SETT   r0
    ADDT   FIRST - 3 - CTX
    MOVI   r1, 0
    MOVI   r2, 0
    MOVI   r3, 0
loop:
    WAITT
step:
    NOP
    NOP
    NOP
    NOP
    LDT    r0, r1, 0
    ; ~n0 <= add(cat(pwm[0+:7], 1'd0), cat(IOctrl[0+:7], 1'd0))
    LDT    r4, r1, 27             ; pwm
    SHL    r4, 25
    SHR    r4, 25
    MOVI   r5, 127
    AND    r5, r3
    ADD    r4, r5
    STT    r4, r1, 38
    TSTI   r0, 128
    JZ     N74
    ; pwm <= cat(~n0[0+:7], or(~n0[7+:1], IOctrl[7+:1]))
    MOVI   r5, 127
    AND    r5, r4
    TSTI   r4, 128
    JNZ    N93
    TSTI   r3, 128
    JZ     N92
N93:
    ADDI   r5, 128
N92:
    STT    r5, r1, 27
    LDT    r4, r1, 6              ; F0
    TSTI   r4, 0x200
    JZ     N69
    LDT    r4, r1, 5              ; addr'
    SHL    r4, 28
    SHR    r4, 28
    CMPI   r4, 9
    JNZ    N77
    ; io_oe <= i2c_dbyte'[0+:1]
    MOVI   r4, 0xfb00
    AND    r1, r4
    LDT    r4, r1, 7              ; i2c_dbyte'
    TSTI   r4, 1
    JZ     N69
    ADDI   r1, 0x400
N69:
    LDT    r4, r1, 28             ; i2c_scl_d
    CMPI   r4, 8
    JNZ    N49
    ; i2c_bus_start <= eq(i2c_last_event, 2'd3)
    MOVI   r5, 0xfe00
    AND    r1, r5
    LDT    r5, r1, 29             ; i2c_last_event
    CMPI   r5, 3
    JNZ    N60
    ADDI   r1, 0x100
N60:
    CMPI   r2, 7
    JNZ    N53
    ; i2c_bus_stop <= eq(i2c_last_event, 2'd0)
    MOVI   r4, 0xfd00
    AND    r1, r4
    CMPI   r5, 0
    JNZ    N51
    ADDI   r1, 0x200
N51:
    ; i2c_last_event <= 2'd1
    MOVI   r4, 1
    STT    r4, r1, 29
N27:
    ; i2c_scl_d <= cat(2, i2c_scl_d[0+:3])
    LDT    r4, r1, 28             ; i2c_scl_d
    SHL    r4, 29
    SHR    r4, 28
    TSTI   r0, 4
    JZ     N21
    ADDI   r4, 1
N21:
    STT    r4, r1, 28
    ; i2c_sda_d <= cat(1, i2c_sda_d[0+:3])
    SHL    r2, 29
    SHR    r2, 28
    TSTI   r0, 2
    JZ     N15
    ADDI   r2, 1
N15:
    ADDT   SYNC
    WAITT
    STT    r1, r1, 1              ; F1 for the other program
    STT    r4, r1, 2              ; i2c_scl_d for the other program
    STT    r3, r1, 3              ; IOctrl for the other program
    STT    r2, r1, 4              ; i2c_sda_d for the other program
    ; =reg <= pwm[7+:1]
    LDT    r5, r1, 27             ; pwm
    SHR    r5, 7
    ADDT   OUT - SYNC
    TSTI   r1, 0x400              ; io_oe
    JZ     N2
    EMITR  1, r5, 1
N1:
    ADDT   PERIOD - OUT - 0
    JMP    loop
N2:
    EMITR  1, r5, 0
    JMP    N1
N53:
    ; i2c_bus_stop <= 1'd0
    MOVI   r5, 0xfd00
    AND    r1, r5
    JMP    N51
N49:
    ; i2c_bus_start <= 1'd0
    MOVI   r5, 0xfe00
    AND    r1, r5
    CMPI   r2, 7
    JNZ    N36
    ; i2c_bus_stop <= eq(i2c_last_event, 2'd0)
    MOVI   r5, 0xfd00
    AND    r1, r5
    LDT    r5, r1, 29             ; i2c_last_event
    CMPI   r5, 0
    JNZ    N39
    ADDI   r1, 0x200
N39:
    CMPI   r4, 7
    JNZ    N37
N32:
    ; i2c_last_event <= 2'd0
    MOVI   r5, 0
N28:
    STT    r5, r1, 29
    JMP    N27
N37:
    ; i2c_last_event <= 2'd2
    MOVI   r5, 2
    JMP    N28
N36:
    ; i2c_bus_stop <= 1'd0
    MOVI   r5, 0xfd00
    AND    r1, r5
    CMPI   r4, 7
    JZ     N32
    CMPI   r2, 8
    JNZ    N27
    ; i2c_last_event <= 2'd3
    MOVI   r5, 3
    JMP    N28
N77:
    CMPI   r4, 8
    JNZ    N69
    ; IOctrl <= i2c_dbyte'
    LDT    r3, r1, 7              ; i2c_dbyte'
    JMP    N69
N74:
    ; pwm <= 8'd0
    MOVI   r4, 0
    STT    r4, r1, 27
    ; IOctrl <= 8'd0
    MOVI   r3, 0
    ; io_oe <= 1'd0
    MOVI   r5, 0xfb00
    AND    r1, r5
    JMP    N69
