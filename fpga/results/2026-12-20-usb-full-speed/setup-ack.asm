.equ SETUP_TOKEN, 0x0010002d
; Address-zero SETUP/ACK bench probe. No descriptors or endpoint service.
; The release's full-speed profile drives uio[0] as D+ and uio[1] as D-.
.own 0, 0
.own 1, 0
.entry 0, main
.pair 0
.tape 0xF0, 0x801A6E08, 0x00200002, 0x02270000, 0x00001801, 0x00608005
.equ FAR, 0xFFFFFF

main:
    MOVI  r3, 0
    MOVI  r1, 0xF0
    MOVHI r1, 0x3000
    LINE  r1
    GETL  r1

next:
    STT   r3, r3, 0x20
    MOVI  r0, SETUP_TOKEN & 0xffff
    MOVHI r0, SETUP_TOKEN >> 16
    MOVI  r1, 0x1010
    MOVHI r1, 0x1000
    MOVI  r2, 0x1020
    MOVHI r2, 0x1000
    LINE  r1
    ADDT  FAR
    GETL  r1
    LINE  r2                 ; rearm for DATA0 before validating the token
    SHR   r1, 16
    CMPI  r1, 0x1018
    JNZ   next
    LDT   r1, r3, 0x10
    CMP   r1, r0
    JNZ   next

    ; Allow the first 32 data bits to reach tape, still well before its EOP.
    ADDT  190
    WAITT
    LDT   r1, r3, 0x20
    SHL   r1, 24
    MOVI  r0, 0
    MOVHI r0, 0xC300
    CMP   r1, r0
    JNZ   next
    MOVI  r2, 0
    MOVHI r2, 0x00D2
    MOVI  r0, 0x800D
    MOVHI r0, 0x1058         ; RECV OK, 88 bits, valid CRC16 residual
    ADDT  512
    GETL  r1
    CMP   r1, r0
    JNZ   next
    ADDT  18
    SEND  r2
    MOVI  r2, 0x1030
    MOVHI r2, 0x1000

follow:
    LINE  r2                 ; waits for TX to finish before arming
    ADDT  480000
    GETL  r1
    JNZ   finished
    STT   r1, r3, 0x34
    LDT   r0, r3, 0x30
    SHL   r0, 24
    SHR   r0, 24
    CMPI  r0, 0xA5           ; skip the host's frame markers
    JZ    follow
finished:
    HALT
