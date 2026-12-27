// esc_tape_ref.v -- Y1-Y9 (3.4): a reference model of the tape memory path, written from the
// spec alone (docs/11-SEMANTICS.md s.6.5, s.6.6, s.7.6, s.9, s.10; docs/12-HOST-PROTOCOL.md;
// docs/13-TAPE-AND-DIGEST.md), before the arbitration RTL was read.
//
// Two modules:
//   esc_tape_freemem  a free memory: it tracks one symbolic address `a` exactly, starts it
//                     at an arbitrary constant, and returns arbitrary data for every other
//                     address. It stands in for the tape macro in a formal build.
//   esc_tape_ref      the spec's port rules: which user owns the port in a cycle, what each
//                     access does, when a read's data returns, and the word T[a] the spec
//                     says the tape holds. Its inputs are spec-level events, bound to the RTL
//                     in Phase 2; its properties Y1.. compare them with the RTL's port and
//                     with the data each user receives.
//
// Spec sentences are quoted with their section. Nothing here is synthesised.

`default_nettype none

// ---------------------------------------------------------------------------------------
// The free memory.
//   s.1: "Tape | 256 words x 32 bits, single port"
//   s.4: the tape T[0..255] is "not reset, not cleared by start"
//   12, Typical session: "the SRAM powers up undefined"
//   s.10 (tape port): "tape_rdata[31:0] in (same timing as imem_rdata)", and s.3:
//   "The memory returns imem_rdata = IMEM[imem_addr] during cycle t+1 (synchronous read
//   registered at E_t)."
// So: one port; a read in cycle t presents the word during cycle t (before E_t's write) in
// cycle t+1; a write in cycle t takes effect at E_t. Data read at a different address is
// unconstrained; the word at `a` starts at `init`, an arbitrary constant.
// Read and write in one cycle: escapement_sram never asks for both (A_REN = re & ~we); the
// model then writes and returns nothing new, as the macro does with A_REN low.
// ---------------------------------------------------------------------------------------
module esc_tape_freemem (
    input  wire        clk,
    input  wire        first,      // step 0 (in reset, no access): the word starts at init
    input  wire [7:0]  a,          // the tracked address (constant)
    input  wire [31:0] init,       // the word at a at power-up (constant)
    input  wire [31:0] junk,       // free data for reads of any other address
    input  wire        en,         // port enabled this cycle
    input  wire        we,         // write (with en)
    input  wire [7:0]  addr,
    input  wire [31:0] wdata,
    output reg  [31:0] rdata,      // valid the cycle after a read
    output reg  [31:0] word_a      // the word at a, as the memory holds it
);
    // (one step-0 flag, shared with esc_tape_ref, so an induction starts both alike)
    always @(posedge clk) begin
        if (en && !we)
            rdata <= (addr == a) ? (first ? init : word_a) : junk;
        if (first)
            word_a <= init;
        else if (en && we && addr == a)
            word_a <= wdata;
    end
endmodule

// ---------------------------------------------------------------------------------------
// The port rules.
//
// Users and their rules, quoted:
//
// (F) Firmware. s.7.6: "LDT ra, rb, imm8 | R[ra] = T[a]", "STT ra, rb, imm8 | T[a] <= R[ra]
//     at E_c", "a = (R[rb][7:0] + imm8) mod 256. T is the tape during cycle c."
//     s.3: "FAULT: no architectural effect of the instruction"; "WAIT ...: no architectural
//     effect except the telemetry counter". So only a COMPLETE LDT reads and only a COMPLETE
//     STT writes.
//     s.7.6: "LDT and STT WAIT only in a line unit access cycle of their own context (v1.4,
//     s.6.6)." s.6.6: "A scheduled access in cycle u happens even if the job ends at E_u, and
//     an LDT or STT of the owner committing in u has outcome WAIT."
//     s.7.6 note: "the memory is read at E_c and R[ra] is physically written at E_(c+1)."
//     13: "Firmware uses the port only in its own commit cycle, and one context commits per
//     cycle, so loads and stores never conflict."
//
// (L) Line unit. s.6.6: "The LU uses the tape port only in its owner's commit cycles: SEND and
//     RECV words in the cycles u with u mod 4 == (owner + 3) mod 4, whether or not the owner
//     commits in u, and CONFIG and CRC words in the cycles 4, 8, ... after the LINE that
//     started them (v1.7: a paired owner's LINE may commit in its partner's slot, and the job
//     keeps that slot)." "A read in cycle u returns T during cycle u, and the LU can use it
//     from cycle u+1. A write in cycle u sets T[a] <= v at E_u."
//     s.6.6 "The port is busy (s.6.5) in the commit cycle of every SEND and LINE, whatever its
//     outcome, and in every cycle with a scheduled access".
//     s.6.6 OFF: "LINE OFF at E_c ends any job ... (an access scheduled in cycle c happens;
//     none after it)". "When the owner faults (s.8) the LU does the same at that edge."
//     s.9 Stop: "The line unit ends its job as on OFF (s.6.6); no access is made at E_t."
//
// (C) Capture. s.6.5: "The tape port is busy in cycle t if a commit observed at E_t
//     (commit_valid, s.10) has opcode LDT or STT, whatever its outcome, or (v1.3) the host
//     writes the tape in cycle t (tape_host_we, s.10; the host writes only while stopped), or
//     (v1.4) the line unit makes it busy in cycle t (s.6.6). Otherwise it is free."
//     Step 1: "If the staging FIFO during cycle t is nonempty, the port is free in cycle t and
//     the drain is not held, its head is written, T[ptr] <= head, and removed."
//     "At every edge E_t of a run, unless start or stop is at E_t, in this order:"
//     "After stop, records still staged are drained (step 1) at the following edges at which
//     the port is free and the drain is not held."
//     13: "A two-record staging buffer drains into any cycle without a load or store."
//
// (H) Host. 12: "WRITE_TAPE ... only while stopped, else host error and no write".
//     "READ_TAPE fetches each word in a cycle in which none of the core, the line unit and the
//     capture unit uses the tape port (s.10, tape_busy), so a host read never delays an
//     instruction, a line unit access or a capture record."
//     "If a word was not fetched in time, host error is set and the word sent is undefined".
//     s.10: "tape_busy is high exactly in the cycles s.6.5 calls busy, other than a host
//     write, and in the cycles in which the capture unit drains" (listed at busy10 below).
//     "The top gives the host the port in every other cycle, during a run too. A host access in cycle t changes
//     tape_rdata only from cycle t+1 on, and the core reads tape_rdata only in the cycle right
//     after its own LDT, so a host access never changes a value the core sees.
//     tape_host_we in: the host writes the tape in this cycle (only while stopped); a drain
//     waits for it."
//
// Writers of T, s.4: "written only by STT, the capture unit, the line unit's RECV (s.6.6) and
// the host while stopped".
// ---------------------------------------------------------------------------------------
module esc_tape_ref (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [7:0]  a,            // the tracked address (constant)
    input  wire [31:0] init,         // the word at a at power-up (constant, = freemem init)

    // run control, during cycle t
    input  wire        start,        // E_t is a start edge
    input  wire        stop,         // E_t is a stop edge
    input  wire        run,          // the run flag during cycle t

    // (F) a commit observed at E_t (s.10 commit_valid and the commit's fields)
    input  wire        f_commit,
    input  wire [1:0]  f_ctx,
    input  wire        f_ldt,
    input  wire        f_stt,
    input  wire        f_complete,   // outcome COMPLETE
    input  wire        f_wait,       // outcome WAIT
    input  wire        f_mute,     // 4.0, s.9.1: "An STT of the context that is not the driver after its commit edge writes nothing"
    input  wire [7:0]  f_addr,       // (R[rb][7:0] + imm8) mod 256, during cycle t
    input  wire [31:0] f_wdata,      // R[ra] during cycle t

    // (L) the line unit, during cycle t
    input  wire        l_cmd,        // the commit at E_t is a SEND or a LINE (any outcome)
    input  wire        l_acc,        // a scheduled access in cycle t
    input  wire        l_we,         // ... which is a write (RECV)
    input  wire [7:0]  l_addr,
    input  wire [31:0] l_wdata,
    input  wire        l_owned,      // the LU has an owner
    input  wire [1:0]  l_owner,
    // M1 (Phase 2): the reads the LU makes in the commit cycle of the LINE or SEND that
    // starts a job. s.6.6 CONFIG: "The LU reads T[a] in cycle c"; SEND: "if the packet has
    // stream bits the LU reads stream word 0, T[v[7:0]], in cycle c"; CRC: "The LU reads
    // stream word m in cycle c + 32m" (m = 0: cycle c), "(With nb = 0 it ends at E_c and
    // reads nothing.)"
    input  wire        l_crd,
    input  wire [7:0]  l_caddr,      // v[7:0]
    // s.9.1: a pair with an understudy owns the unit together, and the unit's cycles are the understudy's: its
    // accesses, and the word read for a request, the lead's of the cycle before (l_late) or the understudy's own.
    // The lead WAITs in the cycle before one of the unit's, the understudy in the unit's (f_pwait)
    input  wire        l_pair,
    input  wire        l_late,
    input  wire        f_pwait,
    // M2 (Phase 2): the slot rule. s.6.6 "The LU uses the tape port only in its owner's
    // commit cycles: a SEND's [...] other words and RECV words in the cycles u with
    // u mod 4 == (owner + 3) mod 4"
    input  wire        l_ocyc,       // cycle t is a commit cycle of the owner (s.3 slots)
    input  wire        l_sr_cyc,     // t mod 4 == (owner + 3) mod 4
    input  wire        l_txrx,       // the LU is in TX or RX (its SEND and RECV words)

    // (C) the capture unit, during cycle t
    input  wire        c_nonempty,   // staging FIFO nonempty
    input  wire        c_held,       // the drain is held (stream, successor of ptr == rptr)
    input  wire [7:0]  c_ptr,
    input  wire [31:0] c_head,

    // (H) the host, during cycle t
    input  wire        h_we,         // tape_host_we
    input  wire [7:0]  h_waddr,
    input  wire [31:0] h_wdata,
    input  wire        h_re,         // the host fetches a word in cycle t
    input  wire [7:0]  h_raddr,

    // what the RTL did, bound in Phase 2
    input  wire        p_en,         // the macro port is enabled in cycle t
    input  wire        p_we,
    input  wire [7:0]  p_addr,
    input  wire [31:0] p_wdata,
    input  wire [31:0] p_rdata,      // the macro's read data during cycle t
    input  wire [31:0] p_word_a,     // the free memory's word at a during cycle t
    input  wire        p_busy,       // the core's tape_busy during cycle t
    input  wire        p_drain,      // the capture unit drained at E_t (RTL)

    // the data each reader received, during cycle t+1 of its read (bound in Phase 2)
    input  wire [31:0] f_ld_got,     // the LDT's loaded value (s.10: the observation record)
    input  wire        f_ld_we,      // M3: the LDT's register write happens in cycle c+1
    input  wire [31:0] l_rd_got,     // the word the LU takes in cycle u+1
    input  wire [31:0] h_rd_got,     // the word the host takes in cycle t+1

    output wire        busy65,       // s.6.5 "busy"
    output wire        busy10,       // s.10 tape_busy
    output wire        drain,        // s.6.5 step 1 happens at E_t
    output reg  [31:0] ref_a,        // T[a] during cycle t, by the spec
    output wire        first         // step 0 (for esc_tape_freemem)
);
    // ---- who uses the port in cycle t ------------------------------------------------
    // s.6.6 / s.9: the LU makes no access at a stop edge.
    // M5: nor at a start edge (A6: s.9 says it for stop only; a start resets the LU)
    wire l_acc_eff = l_acc && !stop && !start;
    wire f_mem   = f_commit && (f_ldt || f_stt);               // s.6.5 "whatever its outcome"
    wire f_rd    = f_commit && f_ldt && f_complete;            // s.7.6 + s.3 (no effect else)
    wire f_wr    = f_commit && f_stt && f_complete && !f_mute;
    // s.6.5: busy if LDT/STT commit, host write, or the LU makes it busy (s.6.6: SEND/LINE
    // commit cycle, or a scheduled access).
    assign busy65 = f_mem || h_we || l_cmd || l_acc;
    // s.6.5 step 1 with "unless start or stop is at E_t" and "After stop ... drained".
    // AMBIGUITY A1 (logged): a stop pulse while already stopped. Read as: no drain at any
    // edge with stop or start high.
    assign drain  = c_nonempty && !busy65 && !c_held && !start && !stop;
    // s.10 (3.4 text): tape_busy is high exactly in "a commit observed at that cycle's edge
    // is an LDT or STT (whatever its outcome), or (v1.4) a SEND or LINE (whatever its
    // outcome), or the line unit has an access scheduled in that cycle (s.6.6; also at a
    // start or stop edge, where none is made", or "the capture unit drains". Until the 3.4.1
    // review this model kept the earlier text, which named neither a SEND or LINE that makes
    // no access nor the start and stop edges, so Y5 let both go either way.
    assign busy10 = f_mem || l_cmd || l_acc || drain;
    wire l_wr = l_acc_eff && l_we;
    wire l_rd = (l_acc_eff && !l_we) || l_crd;
    wire f_own = l_owned && (f_ctx == l_owner || (l_pair && f_ctx == {l_owner[1], 1'b1}));
    wire [7:0] l_raddr = l_crd ? l_caddr : l_addr;
    // s.12: a host read only in a cycle with tape_busy low.
    wire h_rd = h_re;

    // ---- the spec's T[a] -------------------------------------------------------------
    reg past = 1'b0;
    assign first = !past;
    always @(posedge clk) past <= 1'b1;
    always @(posedge clk) begin
        if (!past)
            ref_a <= init;
        else if (f_wr && f_addr == a)            ref_a <= f_wdata;   // s.7.6 STT
        else if (l_wr && l_addr == a)            ref_a <= l_wdata;   // s.6.6 write
        else if (drain && c_ptr == a)            ref_a <= c_head;    // s.6.5 step 1
        else if (h_we && !run && h_waddr == a)   ref_a <= h_wdata;   // 12 WRITE_TAPE
    end

    // ---- read data returns one cycle later -------------------------------------------
    reg        r_f, r_l, r_h;       // a read of a in cycle t-1, by each user
    reg [31:0] r_val;               // T[a] during that cycle
    always @(posedge clk) begin
        r_f   <= past && rst_n && f_rd && f_addr == a;
        r_l   <= past && rst_n && l_rd && l_raddr == a;
        r_h   <= past && rst_n && h_rd && h_raddr == a;
        r_val <= ref_a;
    end

`ifdef FORMAL
    // Y1: every read of a returns the last value written to a (port data, cycle t+1).
    always @(posedge clk) if (past && rst_n) begin
        if (r_f || r_l || r_h) Y1_port: assert (p_rdata == r_val);
        if (r_f) Y1_ldt:  assert (f_ld_we && f_ld_got == r_val);
        if (r_l) Y1_line: assert (l_rd_got == r_val);
        if (r_h) Y1_host: assert (h_rd_got == r_val);
    end

    // Y2: no write is lost or reordered: the memory's word at a is the spec's T[a] in every
    // cycle, and the port carries exactly one access per cycle (s.1 "single port").
    // (the word, in reset too: nothing reaches the port then)
    always @(*) if (past) Y2_word: assert (p_word_a == ref_a);
    always @(*) if (past && rst_n) begin
        // s.4 + 13: the users never meet in one cycle
        Y2_one:  assert ({2'd0, f_rd || f_wr} + l_acc_eff + l_crd + drain + (h_we && !run) + h_rd
                         <= 3'd1);
    end

    // Y3: the spec's access is the RTL's port access, in the same cycle.
    always @(*) if (past && rst_n) begin
        if (f_wr)            Y3_stt:   assert (p_en && p_we && p_addr == f_addr && p_wdata == f_wdata);
        if (f_rd)            Y3_ldt:   assert (p_en && !p_we && p_addr == f_addr);
        if (l_wr)            Y3_lwr:   assert (p_en && p_we && p_addr == l_addr && p_wdata == l_wdata);
        if (l_acc_eff && !l_we) Y3_lrd: assert (p_en && !p_we && p_addr == l_addr);
        if (l_crd)           Y3_lcrd:  assert (p_en && !p_we && p_addr == l_caddr);
        if (drain)           Y3_drain: assert (p_en && p_we && p_addr == c_ptr && p_wdata == c_head);
        if (h_we && !run)    Y3_hwr:   assert (p_en && p_we && p_addr == h_waddr && p_wdata == h_wdata);
        if (h_rd)            Y3_hrd:   assert (p_en && !p_we && p_addr == h_raddr);
        // and no other write reaches the memory
        if (p_en && p_we)    Y3_nowr:  assert (f_wr || l_wr || drain || (h_we && !run));
    end

    // Y4: a user denied the port waits as the spec says.
    always @(*) if (past && rst_n) begin
        // capture: drains exactly when s.6.5 step 1 says (a denied record stays staged)
        Y4_drain: assert (p_drain == drain);
        // firmware: s.6.6 the owner's LDT/STT in a scheduled access cycle WAITs, and s.7.6
        // LDT/STT WAIT only there
        // M6: or FAULT ILLEGAL (s.7: "even for a wait-class opcode that would otherwise WAIT");
        // either way it does not complete, so it makes no access
        if (f_mem && l_acc)  Y4_fwwait: assert (!f_complete && f_own);
        if (f_mem && f_wait) Y4_fwonly: assert ((l_acc && f_own) || f_pwait);
        // host: writes only while stopped (12), and reads only where tape_busy is low
        if (h_we)            Y4_hstop:  assert (!run);
        if (h_rd)            Y4_hfree:  assert (!busy10 && !p_busy);
    end

    // Y6: the LU's scheduled accesses are in its owner's commit cycles, and its SEND and
    // RECV words in the cycles (owner + 3) mod 4 (s.6.6; M2); its commit-cycle reads are
    // the owner's commits.
    always @(*) if (past && rst_n) begin
        if (l_acc)           Y6_owner: assert (run && l_owned && l_ocyc);
        if (l_acc && l_txrx) Y6_srcyc: assert (l_sr_cyc);
        // M4: a CONFIG with no owner takes the unit at E_c (s.7.7), so it may be unowned here
        if (l_crd)           Y6_crd:   assert (run && (l_late || (f_commit && (!l_owned || f_own))));
    end

    // Y5: tape_busy is the s.10 set, no more and no less.
    always @(*) if (past && rst_n) Y5_busy: assert (p_busy == busy10);
`endif
endmodule

`default_nettype wire
