# Host protocol versions 5 to 10

What each version of [the host protocol](../12-HOST-PROTOCOL.md) added. Versions 11 and 12 are
[there](../12-HOST-PROTOCOL.md#protocol-versions).

| Version | Chip | Adds |
| --- | --- | --- |
| 5 | 1.0 | The base command set |
| 6 | 1.1 | WRITE_TAPE and READ_TAPE (0x13, 0x14) for the tape ([11-SEMANTICS](../11-SEMANTICS.md) §7.6); a 5-bit READ_DBG select, reaching the digest and capture registers |
| 7 | 1.2 | Four optional WRITE_CFG bytes for pin bank B ([11-SEMANTICS](../11-SEMANTICS.md) §5) |
| 8 | 1.3 to 1.6 | READ_TAPE during a run and TAPE_ACK (0x15), for streaming capture ([11-SEMANTICS](../11-SEMANTICS.md) §6.5). The line unit needs no command: firmware uses it, and the host sees it through READ_DBG selects 21, 25 and 26 |
| 9 | 1.7 | WRITE_CFG byte 10 bits 7:4 set pair mode ([11-SEMANTICS](../11-SEMANTICS.md) §3); live reload: CTX_STOP and CTX_START (0x22, 0x23) and WRITE_IMEM during a run (below) |
| 10 | 2 and 3 | Program pages: WRITE_CFG byte 14 sets each context's page, and IMEM_PAGE (0x24) selects the page that WRITE_IMEM and READ_IMEM address ([11-SEMANTICS](../11-SEMANTICS.md) §3). Version 3's additions (the monitor, the receive strobes) are used from firmware and need no command |

A chip ignores the configuration bytes and bits that came after it. It then runs a paired image unpaired, at half its
rate, below version 9; every context from its one page below version 10; and a spanning context into a fault at the
end of its own page below version 11. `sw/eschost` still speaks to all of them: it sends the 13 bytes up to bank B on
every chip, the page and span bytes only from the versions that have them, and refuses an image the chip cannot run.

Up to version 3.4.1 a context restart left more behind than it does now: the line unit and the monitor stayed the
context's until the next START, a capture it had armed ran on into the tape, and without a CTX_STOP before it the pins
stayed driven. `Host.reload` therefore sends CTX_STOP first on every chip, and `plan_reload` refuses by default what
such a restart could reach.
