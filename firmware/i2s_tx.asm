; I2S transmitter and controller, Philips format, 16-bit stereo: the chip generates SCK and WS
; and sends SD. Reference: NXP UM11732, I2S bus specification, Rev. 3.0 (17 February 2022):
; section 3.1 (two's complement, MSB first; the MSB of each word one clock period after WS
; changes), 3.2 (WS = 0 left, WS = 1 right; WS changes one clock period before the MSB), and
; section 4 with Figure 2 and Table 3 (controller transmitter: a fixed mark/space ratio,
; tHC and tLC >= 0.35T; SD and WS delay tdtr <= 0.8T and hold thtr >= 0, both from the
; rising edge of SCK, note [5]).
;
; A frame is 32 SCK periods: the left sample's 16 bits, MSB first, then the right sample's.
; SCK has a period of 2H ticks, high H and low H (mark/space 1:1). Each bit is three DRIVE
; events at absolute deadlines: SCK low at t (with WS, at a word's last bit), SD at t + 1,
; SCK high at t + H. So WS changes H ticks and SD H + 1 ticks after the rising edge on which
; the receiver latched the previous bit: hold > 0, and delay (H + 1) / 2H <= 0.8T for every
; H >= 2. WS changes with the last bit of each word, one period before the next word's MSB.
;
; Host (mailbox, context CTX): one word a frame, the left sample in [31:16] and the right in
; [15:0]. Halfway through each frame the program takes the next frame's word if one is there;
; if none is, the next frame is silent (0, 0) and counted in tape word UNDER, so SCK and WS
; never stop. The clock starts with the first word. At H = 15, the shortest half period,
; FS_HZ is at most CLK_KHZ * 1000 / 960: 26 kHz at 25 MHz, 52 kHz at 50 MHz.
;
; Registers: r0 the next frame's word; r1 scratch; r2 the count of silent frames, kept in tape
; word UNDER (r3 its address); sh the frame being sent.

.default CTX, 0
.default CLK_KHZ, 25000
.default FS_HZ, 16000                    ; samples a second, each channel
.default PIN_SCK, 0
.default PIN_WS, 1
.default PIN_SD, 2
.default UNDER, 0xFF                     ; tape: silent frames sent for want of a word
.equ H, (CLK_KHZ * 1000 + FS_HZ * 32) // (FS_HZ * 64)   ; half an SCK period, ticks (nearest)
.equ SCK, 1 << PIN_SCK
.equ WS, 1 << PIN_WS
.equ SD, 1 << PIN_SD
.equ LEAD, 24
.assert H >= 15, a half period of 15 ticks or more: below it the program falls behind its edges (escert certifies it from H = 15)
.assert H <= 0xFFFF, a half period must fit 16 bits

.entry CTX, main
.own   PIN_SCK, CTX
.own   PIN_WS, CTX
.own   PIN_SD, CTX
.tape  UNDER, 0

main:
    MOVI  r2, 0                          ; silent frames so far
    MOVI  r3, UNDER
    POP   r0                             ; the first frame
    LDSH  r0
    RDTIME r1
    ADDI  r1, LEAD
    SETT  r1
    EMIT  SCK | WS | SD, WS, SCK | WS | SD   ; SCK low, WS right, SD low
    ADDT  H
    EMIT  SCK, SCK, SCK                  ; a rising edge that latches WS high
    ADDT  H
    EMIT  SCK | WS, 0, SCK | WS          ; a lead-in bit: WS to left, a period before the MSB
    ADDT  1
    EMIT  SD, 0, SD
    ADDT  H - 1
    EMIT  SCK, SCK, SCK
    ADDT  H
frame:
    LDLC  15                             ; the left word's first 15 bits, WS low
left:
    EMIT  SCK, 0, SCK
    ADDT  1
    EMITX SD, MSB, SD
    ADDT  H - 1
    EMIT  SCK, SCK, SCK
    ADDT  H
    DJNZ  left
    EMIT  SCK | WS, WS, SCK | WS         ; the left LSB: SCK low, WS high
    ADDT  1
    EMITX SD, MSB, SD
    ADDT  H - 1
    EMIT  SCK, SCK, SCK
    ADDT  H
    RXREADY                              ; the next frame's word, fetched while the right
    JZ    none                           ; word's bits give the time back (Z: none waiting)
    POP   r0
    JMP   got
none:
    MOVI  r0, 0                          ; a silent frame, counted
    ADDI  r2, 1
    STT   r2, r3, 0
got:
    LDLC  15                             ; the right word's first 15 bits, WS high
right:
    EMIT  SCK, 0, SCK
    ADDT  1
    EMITX SD, MSB, SD
    ADDT  H - 1
    EMIT  SCK, SCK, SCK
    ADDT  H
    DJNZ  right
    EMIT  SCK | WS, 0, SCK | WS          ; the right LSB, WS back to left
    ADDT  1
    EMITX SD, MSB, SD
    ADDT  H - 1
    EMIT  SCK, SCK, SCK
    ADDT  H
    LDSH  r0
    JMP   frame
