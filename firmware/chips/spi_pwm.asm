; spi_pwm: krasin_tt02_verilog_spi_7_channel_pwm_driver
; Written by `python -m escrtl` from the chip's Verilog; do not edit.
; Source: https://github.com/krasin/tt02-verilog-spi-7-channel-pwm-driver at e2ee709, Ivan Krasin, Apache-2.0.
;
; B0: io_in[0]
; B1: io_in[1]
; B2: io_in[2]
; B3: io_in[3]
; B4: io_in[4]
; A0, A1, A2, A3, A4, A5, A6, A7: outputs
;
; counter[8]: r2
; spi_counter[3]: r3
; prev_sclk[1]: r1 bit 8
; is_writing[1]: r1 bit 9
; is_reading[1]: r1 bit 10
; pwm_level_0[8]: tape 0
; pwm_level_1[8]: tape 1
; pwm_level_2[8]: tape 2
; pwm_level_3[8]: tape 3
; pwm_level_4[8]: tape 4
; pwm_level_5[8]: tape 5
; pwm_level_6[8]: tape 6
; out_buf[8]: tape 7
; cur_addr[3]: tape 8
; in_buf[8]: tape 9

.equ CTX, 0
.equ HLP, 1
.equ STEP, 172               ; ticks of the longest step, with the jump back to the poll
.equ PERIOD, 202             ; shortest period of the chip's clock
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
.own   7, HLP

; ---- the other bank: its inputs go to the tape for the chip, the chip's outputs come from there
.equ OB, 10
helper:
    MOVI   r1, 0
    RDTIME r2
    SETT   r2
    ADDT   4
h_loop:
    LDT    r0, r1, OB
    ADDT   10
    EMITR  0xFF, r0, 0xFF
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
    JZ     N170
    ; counter <= 8'd0
    MOVI   r2, 0
    ; pwm_level_0 <= 8'd0
    MOVI   r4, 0
    STT    r4, r1, 0
    ; pwm_level_1 <= 8'd0
    MOVI   r5, 0
    STT    r5, r1, 1
    ; pwm_level_2 <= 8'd0
    MOVI   r4, 0
    STT    r4, r1, 2
    ; pwm_level_3 <= 8'd0
    MOVI   r4, 0
    STT    r4, r1, 3
    ; pwm_level_4 <= 8'd0
    MOVI   r4, 0
    STT    r4, r1, 4
    ; pwm_level_5 <= 8'd0
    MOVI   r4, 0
    STT    r4, r1, 5
    ; pwm_level_6 <= 8'd0
    MOVI   r4, 0
    STT    r4, r1, 6
    ; out_buf <= 8'd0
    MOVI   r4, 0
    STT    r4, r1, 7
    ; cur_addr <= 3'd0
    MOVI   r4, 0
    STT    r4, r1, 8
N156:
    ; spi_counter <= 3'd0
    MOVI   r3, 0
    ; in_buf <= 8'd0
    MOVI   r4, 0
    STT    r4, r1, 9
    ; prev_sclk <= 1'd0; is_writing <= 1'd0; is_reading <= 1'd0
    MOVI   r4, 0xf800
N35:
    AND    r1, r4
N34:
    ; =tape <= cat(lt(counter, pwm_level_0), lt(counter, pwm_level_1), lt(counter,...
    MOVI   r4, 0
    LDT    r5, r1, 0              ; pwm_level_0
    CMP    r2, r5
    JNC    N29
    ADDI   r4, 1
N29:
    LDT    r5, r1, 1              ; pwm_level_1
    CMP    r2, r5
    JNC    N25
    ADDI   r4, 2
N25:
    LDT    r5, r1, 2              ; pwm_level_2
    CMP    r2, r5
    JNC    N21
    ADDI   r4, 4
N21:
    LDT    r5, r1, 3              ; pwm_level_3
    CMP    r2, r5
    JNC    N17
    ADDI   r4, 8
N17:
    LDT    r5, r1, 4              ; pwm_level_4
    CMP    r2, r5
    JNC    N13
    ADDI   r4, 16
N13:
    LDT    r5, r1, 5              ; pwm_level_5
    CMP    r2, r5
    JNC    N9
    ADDI   r4, 32
N9:
    LDT    r5, r1, 6              ; pwm_level_6
    CMP    r2, r5
    JNC    N5
    ADDI   r4, 64
N5:
    LDT    r5, r1, 7              ; out_buf
    TSTI   r5, 128
    JZ     N1
    ADDI   r4, 128
N1:
    STT    r4, r1, 10             ; the outputs of the other bank
    JMP    loop
N170:
    CMPI   r2, 254
    JNZ    N167
    ; counter <= 8'd0
    MOVI   r2, 0
N164:
    TSTI   r0, 4
    JZ     N137
    TSTI   r0, 8
    JZ     N152
    ; out_buf <= 8'd0
    MOVI   r4, 0
    STT    r4, r1, 7
    ; cur_addr <= 3'd0
    MOVI   r5, 0
    STT    r5, r1, 8
    JMP    N156
N152:
    TSTI   r1, 0x100              ; prev_sclk
    JNZ    N140
    ; spi_counter <= add(spi_counter, 3'd1)
    ADDI   r3, 1
    SHL    r3, 29
    SHR    r3, 29
    ; in_buf <= cat(4, in_buf[0+:7])
    LDT    r4, r1, 9              ; in_buf
    SHL    r4, 25
    SHR    r4, 24
    TSTI   r0, 16
    JZ     N141
    ADDI   r4, 1
N141:
    STT    r4, r1, 9
N140:
    ; prev_sclk <= 1'd1
    MOVI   r4, 0xfe00
    AND    r1, r4
    ADDI   r1, 0x100
    JMP    N34
N137:
    TSTI   r0, 8
    JZ     N126
    ; out_buf <= 8'd0
    MOVI   r4, 0
    STT    r4, r1, 7
    ; cur_addr <= 3'd0
    MOVI   r5, 0
    STT    r5, r1, 8
    ; spi_counter <= 3'd0
    MOVI   r3, 0
    ; in_buf <= 8'd0
    MOVI   r4, 0
    STT    r4, r1, 9
    ; is_writing <= 1'd0; is_reading <= 1'd0
    MOVI   r4, 0xf900
    AND    r1, r4
N36:
    ; prev_sclk <= 1'd0
    MOVI   r4, 0xfe00
    JMP    N35
N126:
    TSTI   r1, 0x100              ; prev_sclk
    JZ     N36
    CMPI   r3, 0
    JNZ    N76
    TSTI   r1, 0x200              ; is_writing
    JZ     N89
    LDT    r4, r1, 8              ; cur_addr
    TSTI   r4, 1
    JZ     N105
    TSTI   r4, 4
    JZ     N111
    CMPI   r4, 7
    JZ     N91
    ; pwm_level_5 <= in_buf
    LDT    r4, r1, 9              ; in_buf
    STT    r4, r1, 5
N91:
    ; is_writing <= 1'd0; is_reading <= 1'd1
    MOVI   r4, 0xf900
    AND    r1, r4
N77:
    ADDI   r1, 0x400
N40:
    ; out_buf <= cat(1'd0, out_buf[0+:7])
    LDT    r4, r1, 7              ; out_buf
    SHL    r4, 25
    SHR    r4, 24
    STT    r4, r1, 7
    JMP    N36
N111:
    TSTI   r4, 2
    JZ     N107
    ; pwm_level_3 <= in_buf
    LDT    r4, r1, 9              ; in_buf
    STT    r4, r1, 3
    JMP    N91
N107:
    ; pwm_level_1 <= in_buf
    LDT    r4, r1, 9              ; in_buf
    STT    r4, r1, 1
    JMP    N91
N105:
    TSTI   r4, 4
    JZ     N97
    TSTI   r4, 2
    JZ     N99
    ; pwm_level_6 <= in_buf
    LDT    r4, r1, 9              ; in_buf
    STT    r4, r1, 6
    JMP    N91
N99:
    ; pwm_level_4 <= in_buf
    LDT    r4, r1, 9              ; in_buf
    STT    r4, r1, 4
    JMP    N91
N97:
    TSTI   r4, 2
    JZ     N93
    ; pwm_level_2 <= in_buf
    LDT    r4, r1, 9              ; in_buf
    STT    r4, r1, 2
    JMP    N91
N93:
    ; pwm_level_0 <= in_buf
    LDT    r4, r1, 9              ; in_buf
    STT    r4, r1, 0
    JMP    N91
N89:
    ; cur_addr <= in_buf[0+:3]
    LDT    r4, r1, 9              ; in_buf
    SHL    r4, 29
    SHR    r4, 29
    STT    r4, r1, 8
    ; is_writing <= in_buf[7+:1]
    LDT    r5, r1, 9              ; in_buf
    TSTI   r5, 128
    JZ     N81
    ADDI   r1, 0x200
N81:
    TSTI   r5, 128
    JNZ    N40
    ; is_reading <= 1'd1
    MOVI   r5, 0xfb00
    AND    r1, r5
    JMP    N77
N76:
    CMPI   r3, 1
    JNZ    N40
    TSTI   r1, 0x400              ; is_reading
    JZ     N46
    LDT    r4, r1, 8              ; cur_addr
    CMPI   r4, 7
    JNZ    N68
    ; out_buf <= 8'd0
    MOVI   r4, 0
N49:
    STT    r4, r1, 7
    ; cur_addr <= 3'd0
    MOVI   r5, 0
    STT    r5, r1, 8
N42:
    ; is_reading <= 1'd0
    MOVI   r5, 0xfb00
    AND    r1, r5
    JMP    N36
N68:
    TSTI   r4, 4
    JZ     N59
    TSTI   r4, 2
    JZ     N63
    ; out_buf <= pwm_level_6
    LDT    r4, r1, 6              ; pwm_level_6
    JMP    N49
N63:
    TSTI   r4, 1
    JZ     N60
    ; out_buf <= pwm_level_5
    LDT    r4, r1, 5              ; pwm_level_5
    JMP    N49
N60:
    ; out_buf <= pwm_level_4
    LDT    r4, r1, 4              ; pwm_level_4
    JMP    N49
N59:
    TSTI   r4, 2
    JZ     N53
    TSTI   r4, 1
    JZ     N54
    ; out_buf <= pwm_level_3
    LDT    r4, r1, 3              ; pwm_level_3
    JMP    N49
N54:
    ; out_buf <= pwm_level_2
    LDT    r4, r1, 2              ; pwm_level_2
    JMP    N49
N53:
    TSTI   r4, 1
    JZ     N50
    ; out_buf <= pwm_level_1
    LDT    r4, r1, 1              ; pwm_level_1
    JMP    N49
N50:
    ; out_buf <= pwm_level_0
    LDT    r4, r1, 0              ; pwm_level_0
    JMP    N49
N46:
    ; out_buf <= cat(1'd0, out_buf[0+:7])
    LDT    r4, r1, 7              ; out_buf
    SHL    r4, 25
    SHR    r4, 24
    STT    r4, r1, 7
    JMP    N42
N167:
    ; counter <= add(counter, 8'd1)
    ADDI   r2, 1
    SHL    r2, 24
    SHR    r2, 24
    JMP    N164
