; i2c_regs: tt_um_sanojn_ttrpg_dice
; Written by `python -m escrtl` from the chip's Verilog; do not edit.
; Source: https://github.com/sanojn/tt06_ttrpg_dice at 9652a95, Jonas Nilsson, Apache-2.0.
;
; A0: uio_in[0], uio_out[0]
; A1: uio_in[1], uio_out[1]
; A2: uio_in[2]
; A3: uio_in[3]
; A4: uio_in[4]
; A7: rst_n
; A0, A1: outputs
;
; i2c_dbyte[8]: r2
; i2c_bus_start[1]: r1 bit 8
; i2c_bus_stop[1]: r1 bit 9
; i2c_addr_ok[1]: r1 bit 10
; io_oe[1]: r1 bit 11
; i2c_wen[1]: r1 bit 12
; uio_oe_1[1]: r1 bit 13
; pwm[8]: tape 0
; addr[8]: tape 1
; i2c_state[4]: tape 2
; i2c_scl_d[4]: tape 3
; i2c_counter[4]: tape 4
; IOctrl[8]: tape 5
; i2c_sda_d[4]: tape 6
; i2c_last_event[2]: tape 7
; ~n0: tape 16

.equ CTX, 0
.equ STEP, 330               ; ticks of the longest step, with the jump back to the poll
.default PERIOD, 340           ; ticks per clock of the chip
.default OUT, 338              ; ticks from a sample to its outputs
.assert PERIOD % 4 == 0, a wait for a tick ends on a grid of four
.assert PERIOD >= 340, the longest step has to fit

.entry CTX, start
.pair  CTX
.span  CTX
.own   0, CTX
.own   1, CTX
.od    1

start:
    MOVI   r1, 0
    MOVI   r2, 0
    RDTIME r0
    SETT   r0
    ADDT   16
loop:
    WAITT
    GETP   r0
step:
    LDT    r3, r1, 1              ; addr
    TSTI   r3, 8
    JZ     N359
    MOVI   r4, 15
    AND    r4, r3
    CMPI   r4, 8
    JNZ    N371
    ; ~n0 <= IOctrl
    LDT    r3, r1, 5              ; IOctrl
N360:
    STT    r3, r1, 16
N355:
    LDT    r3, r1, 1              ; addr
    TSTI   r3, 8
    JNZ    N347
    TSTI   r1, 0x1000             ; i2c_wen
    JZ     N347
    ; @mem <= cat(addr[0+:3], i2c_dbyte)
    MOVI   r4, 7
    AND    r4, r3
    STT    r2, r4, 8
N347:
    TSTI   r0, 128
    JZ     N72
    ; pwm <= cat(add(cat(pwm[0+:7], 1'd0), cat(IOctrl[0+:7], 1'd0))[0+:7], or(ad...
    LDT    r5, r1, 0              ; pwm
    SHL    r5, 25
    SHR    r5, 25
    LDT    r3, r1, 5              ; IOctrl
    SHL    r3, 25
    SHR    r3, 25
    ADD    r5, r3
    MOVI   r4, 127
    AND    r4, r5
    TSTI   r5, 128
    JNZ    N331
    LDT    r3, r1, 5              ; IOctrl
    TSTI   r3, 128
    JZ     N330
N331:
    ADDI   r4, 128
N330:
    STT    r4, r1, 0
    TSTI   r1, 0x1000             ; i2c_wen
    JZ     N314
    LDT    r3, r1, 1              ; addr
    SHL    r3, 28
    SHR    r3, 28
    CMPI   r3, 9
    JNZ    N317
    ; io_oe <= i2c_dbyte[0+:1]
    MOVI   r3, 0xf700
    AND    r1, r3
    TSTI   r2, 1
    JZ     N314
    ADDI   r1, 0x800
N314:
    TSTI   r1, 0x100              ; i2c_bus_start
    JZ     N310
    ; i2c_dbyte <= 8'd0
    MOVI   r2, 0
    ; i2c_state <= 4'd1
    MOVI   r3, 1
N306:
    STT    r3, r1, 2
    ; i2c_counter <= 4'd0
    MOVI   r5, 0
    STT    r5, r1, 4
    ; uio_oe_1 <= 1'd0; i2c_wen <= 1'd0; i2c_addr_ok <= 1'd0
    MOVI   r3, 0xcb00
N60:
    AND    r1, r3
N59:
    LDT    r3, r1, 6              ; i2c_sda_d
    CMPI   r3, 7
    JNZ    N50
    ; i2c_bus_stop <= eq(i2c_last_event, 2'd0)
    MOVI   r4, 0xfd00
    AND    r1, r4
    LDT    r4, r1, 7              ; i2c_last_event
    CMPI   r4, 0
    JNZ    N48
    ADDI   r1, 0x200
N48:
    LDT    r4, r1, 3              ; i2c_scl_d
    CMPI   r4, 8
    JNZ    N37
    ; i2c_bus_start <= eq(i2c_last_event, 2'd3)
    MOVI   r5, 0xfe00
    AND    r1, r5
    LDT    r5, r1, 7              ; i2c_last_event
    CMPI   r5, 3
    JNZ    N39
    ADDI   r1, 0x100
N39:
    ; i2c_last_event <= 2'd1
    MOVI   r3, 1
    STT    r3, r1, 7
N25:
    ; i2c_scl_d <= cat(2, i2c_scl_d[0+:3])
    MOV    r3, r4
    SHL    r3, 29
    SHR    r3, 28
    TSTI   r0, 4
    JZ     N19
    ADDI   r3, 1
N19:
    STT    r3, r1, 3
    ; i2c_sda_d <= cat(1, i2c_sda_d[0+:3])
    LDT    r5, r1, 6              ; i2c_sda_d
    SHL    r5, 29
    SHR    r5, 28
    TSTI   r0, 2
    JZ     N12
    ADDI   r5, 1
N12:
    STT    r5, r1, 6
    ; =reg <= cat(pwm[7+:1], not(uio_oe_1))
    LDT    r5, r1, 0              ; pwm
    SHR    r5, 7
    TSTI   r1, 0x2000             ; uio_oe_1
    JNZ    N6
    ADDI   r5, 2
N6:
    ADDT   OUT
    TSTI   r1, 0x800              ; io_oe
    JZ     N2
    EMITR  3, r5, 3
N1:
    ADDT   PERIOD - OUT
    JMP    loop
N2:
    EMITR  3, r5, 2
    JMP    N1
N37:
    ; i2c_bus_start <= 1'd0
    MOVI   r5, 0xfe00
    AND    r1, r5
    CMPI   r4, 7
    JNZ    N32
    ; i2c_last_event <= 2'd0
    MOVI   r5, 0
N26:
    STT    r5, r1, 7
    JMP    N25
N32:
    CMPI   r3, 7
    JNZ    N29
    ; i2c_last_event <= 2'd2
    MOVI   r5, 2
    JMP    N26
N29:
    CMPI   r3, 8
    JNZ    N25
    ; i2c_last_event <= 2'd3
    MOVI   r5, 3
    JMP    N26
N50:
    ; i2c_bus_stop <= 1'd0
    MOVI   r4, 0xfd00
    AND    r1, r4
    JMP    N48
N310:
    TSTI   r1, 0x200              ; i2c_bus_stop
    JZ     N302
    ; i2c_dbyte <= 8'd0
    MOVI   r2, 0
    ; i2c_state <= 4'd0
    MOVI   r3, 0
    JMP    N306
N302:
    LDT    r3, r1, 3              ; i2c_scl_d
    CMPI   r3, 8
    JNZ    N190
    LDT    r5, r1, 2              ; i2c_state
    TSTI   r5, 1
    JZ     N229
    TSTI   r5, 4
    JZ     N273
    CMPI   r5, 5
    JNZ    N275
    ; i2c_state <= cat(1'd0, i2c_counter[3+:1], 2'd1)
    MOVI   r5, 4
    LDT    r3, r1, 4              ; i2c_counter
    TSTI   r3, 8
    JZ     N287
    ADDI   r5, 2
N287:
    STT    r5, r1, 2
    ; uio_oe_1 <= 1'd0; i2c_wen <= i2c_counter[3+:1]
    MOVI   r3, 0xcf00
    AND    r1, r3
    LDT    r3, r1, 4              ; i2c_counter
    TSTI   r3, 8
    JZ     N280
    ADDI   r1, 0x1000
N280:
    TSTI   r3, 8
    JZ     N277
    ; i2c_counter <= 4'd0
    MOVI   r3, 0
N276:
    STT    r3, r1, 4
    JMP    N59
N277:
    ; i2c_counter <= cat(i2c_counter[0+:3], 1'd0)
    LDT    r3, r1, 4              ; i2c_counter
    JMP    N276
N275:
    CMPI   r5, 7
    JNZ    N75
N183:
    ; addr <= add(addr, 8'd1)
    LDT    r5, r1, 1              ; addr
    ADDI   r5, 1
    SHL    r5, 24
    SHR    r5, 24
    STT    r5, r1, 1
    ; i2c_state <= 4'd8
    MOVI   r3, 8
    STT    r3, r1, 2
N157:
    ; i2c_counter <= 4'd0
    MOVI   r3, 0
N82:
    STT    r3, r1, 4
N73:
    ; i2c_wen <= 1'd0
    MOVI   r3, 0xef00
    JMP    N60
N75:
    ; i2c_state <= 4'd0
    MOVI   r5, 0
N74:
    STT    r5, r1, 2
    JMP    N73
N273:
    CMPI   r5, 3
    JNZ    N236
    TSTI   r1, 0x400              ; i2c_addr_ok
    JZ     N268
    ; addr <= i2c_dbyte
    STT    r2, r1, 1
N268:
    MOV    r5, r2
    SHR    r5, 1
    SHL    r5, 1
    CMPI   r5, 224
    JNZ    N242
    ; uio_oe_1 <= 1'd0
    MOVI   r5, 0xdf00
    AND    r1, r5
    TSTI   r1, 0x400              ; i2c_addr_ok
    JZ     N257
    ; i2c_state <= 4'd4
    MOVI   r5, 4
    STT    r5, r1, 2
N245:
    ; i2c_addr_ok <= 1'd1
    MOVI   r3, 0xfb00
    AND    r1, r3
    ADDI   r1, 0x400
    JMP    N157
N257:
    ; i2c_state <= cat(1'd1, i2c_dbyte[0+:1], i2c_dbyte[0+:1], 1'd0)
    MOVI   r5, 1
    TSTI   r2, 1
    JZ     N253
    ADDI   r5, 2
N253:
    TSTI   r2, 1
    JZ     N250
    ADDI   r5, 4
N250:
    STT    r5, r1, 2
    TSTI   r2, 1
    JZ     N246
    ; i2c_dbyte <= ~n0
    LDT    r2, r1, 16             ; ~n0
    JMP    N245
N246:
    ; i2c_dbyte <= 8'd224
    MOVI   r2, 224
    JMP    N245
N242:
    TSTI   r1, 0x400              ; i2c_addr_ok
    JZ     N164
    ; i2c_state <= 4'd4
    MOVI   r5, 4
    STT    r5, r1, 2
    ; uio_oe_1 <= 1'd0
    MOVI   r3, 0xdf00
    AND    r1, r3
    JMP    N157
N164:
    ; i2c_state <= 4'd0
    MOVI   r5, 0
    STT    r5, r1, 2
    JMP    N157
N236:
    CMPI   r5, 1
    JNZ    N233
    ; i2c_state <= 4'd1
    MOVI   r5, 1
N78:
    STT    r5, r1, 2
N77:
    ; uio_oe_1 <= 1'd0
    MOVI   r3, 0xdf00
N76:
    AND    r1, r3
    JMP    N73
N233:
    CMPI   r5, 9
    JNZ    N75
    ; i2c_dbyte <= ~n0
    LDT    r2, r1, 16             ; ~n0
    ; i2c_state <= 4'd7
    MOVI   r5, 7
    JMP    N74
N229:
    TSTI   r5, 4
    JZ     N215
    CMPI   r5, 6
    JNZ    N218
    ; addr <= add(addr, 8'd1)
    LDT    r5, r1, 1              ; addr
    ADDI   r5, 1
    SHL    r5, 24
    SHR    r5, 24
    STT    r5, r1, 1
    ; i2c_state <= 4'd4
    MOVI   r3, 4
    STT    r3, r1, 2
    JMP    N77
N218:
    CMPI   r5, 4
    JNZ    N75
    ; i2c_state <= 4'd4
    MOVI   r5, 4
    JMP    N78
N215:
    CMPI   r5, 0
    JNZ    N213
N105:
    ; i2c_dbyte <= 8'd0
    MOVI   r2, 0
    ; i2c_state <= 4'd0
    MOVI   r5, 0
    STT    r5, r1, 2
    ; i2c_counter <= 4'd0
    MOVI   r3, 0
    STT    r3, r1, 4
    ; uio_oe_1 <= 1'd0; i2c_addr_ok <= 1'd0
    MOVI   r3, 0xdb00
    JMP    N76
N213:
    CMPI   r5, 8
    JNZ    N197
    LDT    r5, r1, 4              ; i2c_counter
    TSTI   r5, 8
    JZ     N207
    ; i2c_state <= 4'd9
    MOVI   r5, 9
    JMP    N78
N207:
    TSTI   r2, 128
    JZ     N203
    ; uio_oe_1 <= 1'd0
    MOVI   r5, 0xdf00
    AND    r1, r5
N200:
    ; i2c_dbyte <= cat(1'd0, i2c_dbyte[0+:7])
    SHL    r2, 25
    SHR    r2, 24
    ; i2c_state <= 4'd8
    MOVI   r5, 8
    JMP    N74
N203:
    ; uio_oe_1 <= 1'd1
    MOVI   r5, 0xdf00
    AND    r1, r5
    ADDI   r1, 0x2000
    JMP    N200
N197:
    CMPI   r5, 2
    JNZ    N75
    ; i2c_state <= cat(1'd1, i2c_counter[3+:1], 2'd0)
    MOVI   r5, 1
    LDT    r3, r1, 4              ; i2c_counter
    TSTI   r3, 8
    JZ     N78
    ADDI   r5, 2
    JMP    N78
N190:
    LDT    r5, r1, 2              ; i2c_state
    TSTI   r5, 1
    JZ     N131
    TSTI   r5, 4
    JZ     N173
    CMPI   r5, 7
    JZ     N183
    CMPI   r5, 5
    JNZ    N75
    ; i2c_state <= 4'd5
    MOVI   r5, 5
    JMP    N78
N173:
    CMPI   r5, 3
    JNZ    N156
    MOV    r5, r2
    SHR    r5, 1
    SHL    r5, 1
    CMPI   r5, 224
    JNZ    N166
N162:
    ; i2c_state <= 4'd3
    MOVI   r5, 3
    STT    r5, r1, 2
    ; uio_oe_1 <= 1'd1
    MOVI   r3, 0xdf00
    AND    r1, r3
    ADDI   r1, 0x2000
    JMP    N157
N166:
    TSTI   r1, 0x400              ; i2c_addr_ok
    JNZ    N162
    JMP    N164
N156:
    CMPI   r5, 1
    JNZ    N142
    ; uio_oe_1 <= 1'd0
    MOVI   r5, 0xdf00
    AND    r1, r5
    CMPI   r3, 7
    JNZ    N143
    ; i2c_dbyte <= cat(i2c_sda_d[0+:1], i2c_dbyte[0+:7])
    SHL    r2, 25
    SHR    r2, 24
    LDT    r5, r1, 6              ; i2c_sda_d
    TSTI   r5, 1
    JZ     N144
    ADDI   r2, 1
N144:
    ; i2c_state <= 4'd2
    MOVI   r3, 2
N116:
    STT    r3, r1, 2
N86:
    ; i2c_counter <= add(i2c_counter, 4'd1)
    LDT    r3, r1, 4              ; i2c_counter
    ADDI   r3, 1
    SHL    r3, 28
    SHR    r3, 28
    JMP    N82
N143:
    ; i2c_state <= 4'd1
    MOVI   r5, 1
    JMP    N74
N142:
    CMPI   r5, 9
    JNZ    N75
    CMPI   r3, 7
    JNZ    N132
    LDT    r5, r1, 6              ; i2c_sda_d
    TSTI   r5, 1
    JZ     N134
    ; i2c_state <= 4'd0
    MOVI   r3, 0
N133:
    STT    r3, r1, 2
    JMP    N73
N134:
    ; i2c_state <= 4'd9
    MOVI   r3, 9
    JMP    N133
N132:
    ; i2c_state <= 4'd9
    MOVI   r5, 9
    JMP    N74
N131:
    TSTI   r5, 4
    JZ     N107
    CMPI   r5, 4
    JNZ    N114
    ; uio_oe_1 <= 1'd0
    MOVI   r5, 0xdf00
    AND    r1, r5
    CMPI   r3, 7
    JNZ    N115
    ; i2c_dbyte <= cat(i2c_sda_d[0+:1], i2c_dbyte[0+:7])
    SHL    r2, 25
    SHR    r2, 24
    LDT    r5, r1, 6              ; i2c_sda_d
    TSTI   r5, 1
    JZ     N117
    ADDI   r2, 1
N117:
    ; i2c_state <= 4'd5
    MOVI   r3, 5
    JMP    N116
N115:
    ; i2c_state <= 4'd4
    MOVI   r5, 4
    JMP    N74
N114:
    CMPI   r5, 6
    JNZ    N75
    ; i2c_state <= 4'd6
    MOVI   r5, 6
    STT    r5, r1, 2
    ; uio_oe_1 <= 1'd1
    MOVI   r3, 0xdf00
    AND    r1, r3
    ADDI   r1, 0x2000
    JMP    N73
N107:
    CMPI   r5, 0
    JZ     N105
    CMPI   r5, 8
    JNZ    N81
    TSTI   r2, 128
    JZ     N93
    ; uio_oe_1 <= 1'd0
    MOVI   r5, 0xdf00
    AND    r1, r5
N90:
    ; i2c_state <= 4'd8
    MOVI   r5, 8
    STT    r5, r1, 2
    CMPI   r3, 7
    JNZ    N73
    JMP    N86
N93:
    ; uio_oe_1 <= 1'd1
    MOVI   r5, 0xdf00
    AND    r1, r5
    ADDI   r1, 0x2000
    JMP    N90
N81:
    CMPI   r5, 2
    JNZ    N75
    ; i2c_state <= 4'd2
    MOVI   r5, 2
    JMP    N78
N317:
    CMPI   r3, 8
    JNZ    N314
    ; IOctrl <= i2c_dbyte
    STT    r2, r1, 5
    JMP    N314
N72:
    ; pwm <= 8'd0
    MOVI   r3, 0
    STT    r3, r1, 0
    ; addr <= 8'd0
    MOVI   r4, 0
    STT    r4, r1, 1
    ; i2c_dbyte <= 8'd0
    MOVI   r2, 0
    ; i2c_state <= 4'd0
    MOVI   r5, 0
    STT    r5, r1, 2
    ; i2c_counter <= 4'd0
    MOVI   r3, 0
    STT    r3, r1, 4
    ; IOctrl <= 8'd0
    MOVI   r3, 0
    STT    r3, r1, 5
    ; io_oe <= 1'd0; uio_oe_1 <= 1'd0; i2c_wen <= 1'd0; i2c_addr_ok <= 1'd0
    MOVI   r3, 0xc300
    JMP    N60
N371:
    CMPI   r4, 9
    JNZ    N366
    ; ~n0 <= cat(io_oe, 7'd0)
    MOV    r3, r1
    SHL    r3, 20
    SHR    r3, 31
    JMP    N360
N366:
    CMPI   r4, 10
    JNZ    N361
    ; ~n0 <= cat(0, 1, 2, 3, 4, 3'd2)
    MOVI   r3, 31
    AND    r3, r0
    ADDI   r3, 64
    JMP    N360
N361:
    ; ~n0 <= 8'd0
    MOVI   r3, 0
    JMP    N360
N359:
    ; ~n0 <= mem(mem, addr[0+:3])
    MOVI   r4, 7
    AND    r4, r3
    LDT    r4, r4, 8              ; mem[addr[0+:3]]
    STT    r4, r1, 16
    JMP    N355
