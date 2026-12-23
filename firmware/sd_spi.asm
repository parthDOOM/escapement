; SD card host in SPI mode (SD Physical Layer Simplified Specification v9.10, chapter 7):
; mode 0, MSB first, SCK at SCK_KHZ (400 kHz: the identification-mode limit) on pins SCK,
; MOSI, MISO (input) and CS_n. After power-up: 80 clocks with CS_n high, CMD0 (into SPI
; mode), CMD8 (2.7-3.6 V, check pattern 0xAA echoed), CMD59 (enable CRC), ACMD41 with HCS
; until the card leaves idle, and CMD58 (OCR). On each host request, CMD17 reads one
; 512-byte block into the tape and checks its CRC-16.
;
; A command is 6 bytes: 0x40 | index, the 32-bit argument (most significant byte first),
; then CRC7 << 1 | 1. The chip computes CRC7 (x^7 + x^3 + 1) for every command, and the data
; block's CRC-16 (x^16 + x^12 + x^5 + 1, initial 0). A response can follow eight bytes
; of 0xFF (Ncr). A 0xFE read token has a timeout of at least 100 ms. CS_n stays low from
; one byte before the command through its response (through the block for CMD17),
; then goes high for 8 clocks.
;
; Chip to host (PUSH): after start-up, a status word, then (if good) the OCR; after each
; block, a status word. Status codes in [7:0] are 0 for success, 1 for CMD0, 2 for CMD8
; or its echo, 3 for CMD59 or the CMD55/ACMD41 loop, 4 for CMD58, 5 for CMD17, 6 for a
; missing or error token, and 7 for a data CRC-16 error. On failure, [15:8] holds the
; low byte of the offending value. On successful start-up, [31:16] holds the ACMD41
; attempt count. A start-up failure halts.
; Host to chip (POP): the CMD17 argument is a block number on SDHC/SDXC (OCR bit 30
; set). On a CMD8-capable SDSC card it is a byte address. The block lands in tape words
; TB..TB+127, least significant byte first.

.default CTX, 0
.default SCK_PIN, 4
.default MOSI_PIN, 5
.default MISO_PIN, 6
.default CS_PIN, 7
.default CLK_KHZ, 25000
.default SCK_KHZ, 400
.default TB, 0x40                           ; tape: the block (128 words), then scratch
.equ SCK, 1 << SCK_PIN
.equ MOSI, 1 << MOSI_PIN
.equ CS, 1 << CS_PIN
.equ H, (CLK_KHZ + 2 * SCK_KHZ - 1) // (2 * SCK_KHZ)
; Each byte takes at least 16 half-periods. Consecutive ACMD41s are at least 18 bytes
; apart, including both commands, both R1 bytes and the select/deselect clocks.
.default TRIES, (1000 * CLK_KHZ) // (18 * 16 * H) + 2  ; more than 1 s by default
.equ READ_POLLS, (100 * CLK_KHZ + 16 * H - 1) // (16 * H) + 1
.equ LAT, 40                                ; the first event of a byte after its anchor
.equ ARG, TB + 128                          ; the command argument
.equ NEXT, TB + 129                         ; where docmd goes on to
.equ TRY, TB + 130                          ; ACMD41 attempts, and other counts
.equ CMDB, TB + 131                         ; the command's first byte
.equ CT, TB + 132                           ; per step 1-7: the command index (CT + step)
.equ AT, TB + 139                           ; per step: its argument (step 6: the host's)
.equ FC, TB + 146                           ; per step: its failure code
; steps: 1 CMD0, 2 CMD8, 3 CMD55, 4 ACMD41 (HCS), 5 CMD58, 6 CMD17, 7 CMD59
.tape CT + 1, 0, 8, 55, 41, 58, 17, 59
.tape AT + 1, 0, 0x1AA, 0, 0x40000000, 0, 0, 1
.tape FC + 1, 1, 2, 3, 3, 4, 5, 3
.assert H >= 18, "the bit loop runs at half periods of 18 ticks and up (escert certifies 17 too, with a lead of 7, and not 16)"
.assert CLK_KHZ <= 800 * H, "SCK exceeds 400 kHz during initialization"
.assert TB + 154 <= 256, "the tape area does not fit"

.entry CTX, main
.own   SCK_PIN, CTX
.own   MOSI_PIN, CTX
.own   CS_PIN, CTX

main:
    ADDT  CLK_KHZ + 40       ; 1 ms minimum startup delay before the first command
    EMIT  SCK|MOSI|CS, MOSI|CS, SCK|MOSI|CS    ; CS_n high, MOSI high, SCK low
    MOVI  r2, 10             ; 80 clocks with CS_n high (more than 74)
pw:
    MOVI  r0, 0xFF
    CALL  xfer
    MOVI  r3, 1
    SUB   r2, r3
    JNZ   pw
; ---- CMD0: back to idle, into SPI mode (R1 = 0x01)
    MOVI  r1, 1
    JMP   docmd
n_cmd0:
    CMPI  r0, 0x01
    JNZ   failn
    CALL  csoff
; ---- CMD8: 2.7-3.6 V (VHS 1), check pattern 0xAA; R7 = R1 and 4 bytes, echo 0x1AA
    MOVI  r1, 2
    JMP   docmd
n_cmd8:
    CMPI  r0, 0x01
    JNZ   failn
    JMP   read_long
n_cmd59:
    CMPI  r0, 0x01
    JNZ   failn
    CALL  csoff
; ---- ACMD41 with HCS until R1 = 0x00, CMD55 before each
    MOVI  r3, 0
    STT   r3, r3, TRY
a41:
    MOVI  r1, 3
    JMP   docmd
n_cmd55:
    TSTI  r0, 0xFE           ; R1 0x01 (idle) or 0x00
    JNZ   failn
    CALL  csoff
    MOVI  r1, 4
    JMP   docmd
n_acmd41:
    MOVI  r3, 0
    LDT   r1, r3, TRY
    ADDI  r1, 1
    STT   r1, r3, TRY
    CMPI  r0, 0x00
    JZ    ready
    CMPI  r0, 0x01
    JNZ   failn
    CALL  csoff
    MOVI  r3, 0
    LDT   r1, r3, TRY
    CMPI  r1, TRIES
    JNZ   a41
    MOVI  r0, 0x01           ; still idle after TRIES attempts
    JMP   failn
; ---- CMD58: R3 = R1 and the OCR
ready:
    CALL  csoff
    MOVI  r1, 5
    JMP   docmd
n_cmd58:
    CMPI  r0, 0x00
    JNZ   failn
read_long:                   ; the four bytes after R1, for R3 or R7
    MOVI  r2, 0
    MOVI  r3, 4
long_byte:
    SHL   r2, 8
    MOVI  r0, 0xFF
    CALL  xfer
    OR    r2, r0
    MOVI  r0, 1
    SUB   r3, r0
    JNZ   long_byte
    CMPI  r1, 5
    JZ    got_ocr
    SHL   r2, 20
    SHR   r2, 20             ; voltage and check pattern
    MOV   r0, r2
    CMPI  r2, 0x1AA
    JNZ   failn
    CALL  csoff
    MOVI  r1, 7
    JMP   docmd
got_ocr:
    CALL  csoff
    MOVI  r3, 0
    LDT   r1, r3, TRY        ; good, with the ACMD41 attempts
    SHL   r1, 16
    PUSH  r1
    PUSH  r2
; ---- blocks: POP the argument, CMD17, the data
block:
    POP   r1
    MOVI  r3, 0
    STT   r1, r3, AT + 6     ; step 6's argument: the host's
    MOVI  r1, 6
    JMP   docmd
n_cmd17:
    CMPI  r0, 0x00
    JNZ   failn
    MOVI  r2, READ_POLLS     ; clock a full 100 ms before giving up on the start token
tok:
    MOVI  r0, 0xFF
    CALL  xfer
    CMPI  r0, 0xFF
    JNZ   gottok
    MOVI  r3, 1
    SUB   r2, r3
    JNZ   tok
gottok:
    CMPI  r0, 0xFE
    JNZ   f6
    MOVI  r1, 0              ; CRC-16
    MOVI  r2, 0              ; the word being packed
    MOVI  r3, 0              ; byte index
data:
    MOVI  r0, 0xFF
    CALL  xfer
    SHL   r0, 8
    XOR   r1, r0             ; crc ^= byte << 8
    SHL   r0, 16             ; the byte to [31:24]
    SHR   r2, 8
    OR    r2, r0             ; little endian: after four bytes the first is in [7:0]
    LDLC  8
c16:
    SHL   r1, 1
    MOV   r0, r1
    SHR   r0, 16
    JZ    c16n
    MOVI  r0, 0x1021
    XOR   r1, r0
c16n:
    SHL   r1, 16
    SHR   r1, 16
    DJNZ  c16
    MOV   r0, r3
    ADDI  r3, 1
    TSTI  r3, 3
    JNZ   data_n
    SHR   r0, 2
    STT   r2, r0, TB         ; a whole word
data_n:
    CMPI  r3, 512
    JNZ   data
    MOVI  r0, 0xFF
    CALL  xfer               ; the CRC-16, most significant byte first
    MOV   r2, r0
    SHL   r2, 8
    MOVI  r0, 0xFF
    CALL  xfer
    OR    r2, r0
    MOV   r0, r2
    CMP   r2, r1
    JNZ   f7
    CALL  csoff
    MOVI  r1, 0
    PUSH  r1                 ; good
    JMP   block

; ---- failures: r0 = the response; report it; a start-up failure halts
failn:                       ; the failing step's code
    MOVI  r3, 0
    LDT   r1, r3, NEXT
    LDT   r1, r1, FC
    JMP   fail
f6:
    MOVI  r1, 6
    JMP   fail
f7:
    MOVI  r1, 7
fail:
    MOV   r2, r0             ; (csoff keeps r1-r3)
    CALL  csoff
    MOV   r0, r2
    SHL   r0, 24
    SHR   r0, 16             ; the response in [15:8]
    OR    r0, r1
    PUSH  r0
    CMPI  r1, 5
    JC    stop               ; codes 1-4: start-up
    JMP   block
stop:
    HALT

; ---- step r1's command (index CT[r1], argument AT[r1]); R1 in r0, CS_n still low; then
; on to that step's handler
docmd:
    MOVI  r3, 0
    STT   r1, r3, NEXT
    LDT   r0, r1, CT
    ADDI  r0, 0x40
    STT   r0, r3, CMDB
    LDT   r2, r1, AT
    STT   r2, r3, ARG
    CALL  cson               ; CS_n low, one byte of 0xFF (r3 is still 0)
    LDT   r0, r3, CMDB       ; CRC7 over the first byte and the argument, into r1
    SHL   r0, 24
    MOVI  r1, 0
    LDLC  8
    CALL  crc7
    LDT   r0, r3, ARG
    LDLC  32
    CALL  crc7
    SHL   r1, 1
    ADDI  r1, 1              ; CRC7 << 1 | 1
    LDT   r0, r3, CMDB
    CALL  xfer
    LDT   r2, r3, ARG
    MOVI  r3, 4              ; the argument, most significant byte first (xfer keeps r1-r3)
ab:
    MOV   r0, r2
    SHR   r0, 24
    CALL  xfer
    SHL   r2, 8
    MOVI  r0, 1
    SUB   r3, r0
    JNZ   ab
    MOV   r0, r1
    CALL  xfer               ; the CRC byte
    MOVI  r2, 9              ; up to eight fill bytes followed by R1
r1w:
    MOVI  r0, 0xFF
    CALL  xfer
    TSTI  r0, 0x80
    JZ    r1got
    MOVI  r3, 1
    SUB   r2, r3
    JNZ   r1w
r1got:
    MOVI  r3, 0
    LDT   r1, r3, NEXT
    CMPI  r1, 1
    JZ    n_cmd0
    CMPI  r1, 2
    JZ    n_cmd8
    CMPI  r1, 3
    JZ    n_cmd55
    CMPI  r1, 4
    JZ    n_acmd41
    CMPI  r1, 5
    JZ    n_cmd58
    CMPI  r1, 7
    JZ    n_cmd59
    JMP   n_cmd17

; ---- CRC7 (x^7 + x^3 + 1): shift lc bits of r0, from bit 31 down, through r1 (uses r2)
crc7:
    SHL   r0, 1
    JC    k1
    TSTI  r1, 0x40
    JZ    k0
    JMP   kf
k1:
    TSTI  r1, 0x40
    JNZ   k0
kf:
    SHL   r1, 1
    MOVI  r2, 0x09
    XOR   r1, r2
    JMP   km
k0:
    SHL   r1, 1
km:
    MOVI  r2, 0x7F
    AND   r1, r2
    DJNZ  crc7
    RET

; ---- one byte: out r0[7:0], in r0 (mode 0: MOSI set, SCK rises, MISO sampled, SCK
; falls); uses only r0, lc and the shift registers
xfer:
    SHL   r0, 24
    LDSH  r0
    WAITT                    ; whatever came before has gone out
    RDTIME r0
    ADDI  r0, LAT
    SETT  r0
    LDLC  8
xb:                          ; T = the bit's start (the last bit's falling edge)
    ADDT  1
    EMITX MOSI, MSB, MOSI    ; T+1: data out (one event per tick: not on the falling edge)
    ADDT  H - 1
    EMIT  SCK, SCK, SCK      ; T+H: rising edge
    ADDT  1
    SAMPLE MISO_PIN, MSB
    ADDT  H - 1
    EMIT  SCK, 0, SCK
    DJNZ  xb
    WAITT
    GETI  r0
    RET

; ---- CS_n low, then one byte of 0xFF / CS_n high, then one byte of 0xFF (8 clocks);
; the level comes in through sh's bit 31
cson:
    MOVI  r0, 0
    JMP   csx
csoff:
    MOVI  r0, 0
    MOVHI r0, 0x8000
csx:
    LDSH  r0
    WAITT
    RDTIME r0
    ADDI  r0, LAT
    SETT  r0
    EMITX CS, MSB, CS
    ADDT  H
    MOVI  r0, 0xFF
    JMP   xfer
