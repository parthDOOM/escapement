; SSI master for absolute encoders: one context clocks the encoder at a fixed period and keeps
; the latest frame in the tape; another answers the host with it. Reference: SICK AG,
; Technical Information "SSI Interface Description" 8027422, 2022-02-08: 2.2 and Figure 2
; (the position is loaded at the clock's first high-low edge; the MSB goes out at the first
; low-high edge and each next bit at every next one, tv < T/2 after it; after the last bit the
; master holds the clock high and new values are loaded after tm, 15 to 25 us), Figure 3 (the
; clock interval Tp, the master's, always greater than tm), 2.1 (up to 2 MHz), and the SSI mode
; sections (asynchronous: the wait between two clock trains constant to +/-20% and at most
; 600 ms; synchronous: at least 150 us).
;
; The clock context (CTX) never touches the mailbox, so its period is exact: a train starts
; every PERIOD_US: BITS clocks of 2H ticks, each starting with the clock falling at T and
; rising at T + H. The data line is read as each falling edge comes, a half period after the
; bit's rising edge, where SICK's tv < T/2 has it valid (a SAMPLE reads the pin as it was two
; ticks before, through the input synchroniser, so it is placed 2 ticks after the edge): at
; the first falling edge that is the line before the train (high: the encoder is ready), at
; each next one the bit before, and the last bit a half period after its rising edge, where
; the next falling edge would be. The clock stays high after it, and the frame goes to tape
; word TAPE:
;   [BITS] the data line before the train (1: ready), [BITS-1:0] the frame, MSB first, as the
;   encoder sent it (position and error bits, Gray or binary: the host's to decode).
; The tape word is 0 until the first train.
;
; The host context (CTX_HOST): each word the host pushes (its value is ignored) is answered by
; the tape word: the latest frame.
;
; Registers, clock context: r0 0 (the tape base); r1 the frame. Host context: r0 the request,
; r1 the reply, r2 0.

.default CTX, 0
.default CTX_HOST, 1
.default CLK_KHZ, 25000
.default BAUD_KHZ, 500                   ; the clock at most this fast
.default BITS, 25                        ; clocks a train: the encoder's frame
.default PERIOD_US, 500                  ; a train every PERIOD_US
.default PIN_CLK, 0
.default PIN_DATA, 1
.default TAPE, 0                         ; the tape word for the latest frame
.equ H, (CLK_KHZ + 2 * BAUD_KHZ - 1) // (2 * BAUD_KHZ)   ; half a clock period, ticks (rounded up)
.equ PERIOD, PERIOD_US * CLK_KHZ // 1000
.equ TRAIN, 2 * H * BITS
.equ CLK, 1 << PIN_CLK
.assert BAUD_KHZ <= 2000, "the clock at most 2 MHz"
.assert 1 <= BITS <= 31, "1 to 31 bits a frame"
.assert (PERIOD - TRAIN) * 1000 >= 30 * CLK_KHZ, "the clock high 30 us between trains at least (tm 25 us)"
.assert PERIOD_US <= 600000, "a train every 600 ms at least"
.assert PERIOD < 1 << 24, PERIOD_US too long for one wait at this clock
.assert H >= 14, a half period of 14 ticks or more: below it the clock loop falls behind its edges (H = 13 refuted)

.entry CTX, clock
.own   PIN_CLK, CTX
.entry CTX_HOST, serve
.tape  TAPE, 0                           ; no frame yet (the ready bit 0)

clock:
    MOVI  r0, 0
    ADDT  40
    EMIT  CLK, CLK, CLK                  ; the clock high: idle
    ADDT  PERIOD                         ; the first train a period from now
train:
    LDLC  BITS
bit:
    EMIT  CLK, 0, CLK                    ; T: the first falling edge loads the position
    ADDT  2
    SAMPLE PIN_DATA, MSB                 ; the line at T: ready, then the bit before
    ADDT  H - 2
    EMIT  CLK, CLK, CLK                  ; T + H: the encoder sends the next bit
    ADDT  H
    DJNZ  bit
    ADDT  2
    SAMPLE PIN_DATA, MSB                 ; the last bit, a half period after its edge
    GETI  r1                             ; the ready bit, then the frame
    STT   r1, r0, TAPE
    ADDT  PERIOD - TRAIN - 2             ; the next train
    JMP   train

serve:
    MOVI  r2, 0
answer:
    POP   r0
    LDT   r1, r2, TAPE
    PUSH  r1
    JMP   answer
