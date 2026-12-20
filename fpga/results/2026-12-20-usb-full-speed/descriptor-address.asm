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
    ADDT  256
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


    LDT   r1, r3, 0x20
    MOV   r0, r1
    SHL   r1, 8
    MOVI  r2, 0xC300
    MOVHI r2, 0x0500
    CMP   r1, r2
    JZ    address

    ; Windows' first device-descriptor request, no other setup gets a descriptor.
    LDT   r1, r3, 0x20
    MOVI  r0, 0x80C3
    MOVHI r0, 0x0006
    CMP   r1, r0
    JNZ   finished
    LDT   r1, r3, 0x21
    MOVI  r0, 0x0001
    MOVHI r0, 0x4000
    CMP   r1, r0
    JNZ   finished
    LDT   r1, r3, 0x22
    TSTI  r1, 0xFF
    JNZ   finished

    MOVI  r0, 0x0069          ; exact IN address zero, endpoint zero, including CRC5
    MOVHI r0, 0x0010
    MOVI  r2, 0x9038          ; append CRC16, 64 payload bits from tape word 0x38
    MOVHI r2, 0x014B          ; DATA1
    MOVI  r3, 0x003E
    MOVHI r3, 0x1018          ; successful 24-bit token and exact receive CRC residual

in_arm:
    MOVI  r1, 0x1030
    MOVHI r1, 0x1000
    LINE  r1
    NOP
    ADDT  FAR
    GETL  r1
    CMP   r1, r3
    JNZ   in_arm              ; a different packet, for example SOF
    LDT   r1, r0, 0xC7        ; low byte of r0 plus C7 selects tape word 0x30
    CMP   r1, r0
    JNZ   in_arm
    ADDT  23
    SEND  r2


    MOVI  r3, 0
    MOVI  r0, 0x1048
    MOVHI r0, 0x1000
    MOVI  r2, 0x103E
    MOVHI r2, 0x1000
    LINE  r2
    ADDT  1600
    GETL  r1
    LINE  r0                  ; reserve the next OUT before checking the ACK
    STT   r1, r3, 0x3F        ; first DATA1 receipt evidence
    SHR   r1, 16
    CMPI  r1, 0x1008
    JNZ   finished
    LDT   r1, r3, 0x3E
    CMPI  r1, 0xD2
    JNZ   finished

    MOVI  r2, 0x1048
    MOVHI r2, 0x1000
wait_out:
    ADDT  FAR
    GETL  r1
    LINE  r2
    SHR   r1, 16
    CMPI  r1, 0x1018
    JNZ   wait_out
    LDT   r1, r3, 0x48
    MOVI  r0, 0x00E1
    MOVHI r0, 0x0010
    CMP   r1, r0
    JNZ   wait_out

    STT   r1, r3, 0x4A
    MOVI  r0, 0x800D
    MOVHI r0, 0x1018
    MOVI  r2, 0
    MOVHI r2, 0x00D2
    ADDT  900
    GETL  r1
    CMP   r1, r0
    JNZ   finished
    LDT   r1, r3, 0x48
    CMPI  r1, 0x4B             ; exact DATA1 and zero CRC16 on the wire
    JNZ   finished
    ADDT  23
    SEND  r2
    ADDT  120
    WAITT
    GETL  r1
    STT   r1, r3, 0x4F        ; completed transmit status
    JMP   next
finished:
    HALT


.tape 0x38, 0x1100112, 0x40000000, 0x11209, 0x2000104, 0x100


address:
    SHR   r0, 24
    TSTI  r0, 0x80
    JNZ   finished
    STT   r0, r3, 0x50
    LDT   r1, r3, 0x21
    CMPI  r1, 0
    JNZ   finished
    LDT   r1, r3, 0x22
    TSTI  r1, 0xFF
    JNZ   finished

    MOVI  r0, 0x0069
    MOVHI r0, 0x0010
    MOVI  r2, 0x8000          ; DATA1, no data, CRC16 of the empty payload
    MOVHI r2, 0x004B
    MOVI  r3, 0x003E
    MOVHI r3, 0x1018
addr_arm:
    MOVI  r1, 0x1054
    MOVHI r1, 0x1000
    LINE  r1
    NOP
    ADDT  FAR
    GETL  r1
    CMP   r1, r3
    JNZ   addr_arm
    LDT   r1, r0, 0xEB       ; token 0x54 minus the low byte of r0
    CMP   r1, r0
    JNZ   addr_arm
    ADDT  23
    SEND  r2

    MOVI  r3, 0
    MOVI  r0, 0x1058
    MOVHI r0, 0x1000
    MOVI  r2, 0x1056
    MOVHI r2, 0x1000
    LINE  r2
    ADDT  800
    GETL  r1
    LINE  r0
    STT   r1, r3, 0x57
    SHR   r1, 16
    CMPI  r1, 0x1008
    JNZ   finished
    LDT   r1, r3, 0x56
    CMPI  r1, 0xD2
    JNZ   finished

    ; Observe the first SETUP at the new address. Leave the host's DATA unanswered.
addr_observe:
    ADDT  0x500000
    GETL  r1
    LINE  r0
    SHR   r1, 16
    CMPI  r1, 0x1018
    JNZ   addr_observe
    LDT   r1, r3, 0x58
    MOV   r2, r1
    SHL   r1, 24
    SHR   r1, 24
    CMPI  r1, 0x2D
    JNZ   addr_observe
    STT   r2, r3, 0x60
    HALT
