// DG1-DG3 (3.4): reference model of the execution digest, written from
// docs/11-SEMANTICS.md section 10.1 (and sections 2, 5, 7, 9, 10 for the terms it uses)
// ALONE, before the RTL's digest code (src/esc_core.v "digest (sec. 10.1)") or the ISS's
// (sw/esciss/machine.py) was read.
//
// Spec text this restates (sec. 10.1):
//   At an edge E_t of a run (not a start or stop edge) the digest is updated if the edge is
//   active: a commit is observed at E_t, an LDT completed at E_(t-1), or the outputs
//   (uio_out, uio_oe, ob) during t differ from the outputs during t-1 (outputs during cycle
//   0 are compared with 0). Otherwise dg is unchanged.
//     dg  <= ((dg << 1) mod 2^32) XOR (dg[31] ? 0x04C11DB7 : 0) XOR x_t
//     x_t  = ((uio_oe_t << 24) | (uio_out_t << 16) | ((ob_t XOR 0x1F) << 8)) XOR cw_t XOR wv_t
//     cw_t = commit observed at E_t ? (outcome << 14) | (ctx << 12) | pc : 0   (pc 9 bits)
//     wv_t = XOR of every register value written at E_t: rd result of a COMPLETE MOV, MOVI,
//            MOVHI, ADD, ADDI, SUB, AND, OR, XOR, SHL, SHR, STSH, RDTIME, GETP, GETI,
//            POP, GETC or GETL committing at E_t, and the loaded value of an LDT that
//            completed at E_(t-1)
//   dg = 0xFFFFFFFF at start; it does not change while stopped. A run that never drives
//   bank B (ob stays 0x1F) produces the same digest as on 1.1.0.
//
// Readings taken (each is a spec ambiguity the text left open; R<n> below):
//   R1 "outputs during cycle 0 are compared with 0": compared in the folded form, i.e. with
//      released outputs (uio_out = uio_oe = 0, ob = 0x1F). The literal reading (raw ob
//      against 0) makes E_0 always active, so no run would keep its 1.1.0 digest, which
//      the last sentence of 10.1 says it does. The comparison covers all 21 output bits
//      (uio_out, uio_oe and ob); docs/13's "16 for the previous outputs" predates bank B.
//   R2 The run flag is the core's `running` status port; start and stop edges are the edges
//      ending a cycle with `start`, resp. `stop`, high. An edge with both is a start edge
//      for dg (dg = 0xFFFFFFFF): sec. 9 does not say which wins.
//   R3 "an LDT completed at E_(t-1)" requires E_(t-1) to be an edge of the same run (not
//      the start edge): sec. 9, start: "no pending LDT write".
//   R4 GETM (v3) writes R[rd] but is not in the wv_t list, so its result is NOT folded
//      (only its commit word cw_t is). Same for LDT at its own commit edge (its value folds
//      one edge later), CMP/CMPI/TSTI (no register written), DJNZ/LDLC (lc), CALL (lr).
//   R5 Before the first start after reset dg was not specified; the model checked only that
//      it did not change (sec. 10.1 "does not change while stopped"). Sec. 10.1 has said
//      "dg = 0xFFFFFFFF at reset and at start" since 3.4; the model took it in the 3.4.1
//      review, so DG1 and DG2 hold from reset and DG3 checks the reset value.
//
// Observation (sec. 10): dbg_commit_* and dbg_post_* during cycle c+1 describe a commit at
// E_c; the LDT record shows the loaded value (sec. 7.6 implementation note). So the model
// learns of the commit at E_t only in cycle t+1, and computes "dg after E_t" combinationally
// in cycle t+1 from its own copy of "dg during t". Encodings from isa/isa.yaml: opcode
// [31:24], rd / ra [23:22].
//
// Change after phase 1 (log section 2): parameter GETM_FOLDS. GETM_FOLDS = 0 is R4, the
// list as sec. 10.1 printed it up to v3.3; the proof fails there, because the RTL and the ISS
// both fold GETM's result (finding F1). The bound check uses GETM_FOLDS = 1, the list with
// GETM (v3) added, as sec. 10.1 now prints it; that is the only change against the phase-1
// model. (R1-R5 above are the phase-1 readings, kept as written.)
`default_nettype none
module esc_digest_ref #(parameter GETM_FOLDS = 1) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,          // during cycle t
    input  wire        stop,
    input  wire        running,        // run flag during cycle t
    input  wire [7:0]  uio_out,        // outputs during cycle t
    input  wire [7:0]  uio_oe,
    input  wire [4:0]  ob_out,
    input  wire        dbg_commit_valid,   // during t+1: a commit at E_t
    input  wire [1:0]  dbg_commit_ctx,
    input  wire [8:0]  dbg_commit_pc,
    input  wire [31:0] dbg_commit_insn,
    input  wire [1:0]  dbg_commit_outcome,
    input  wire [31:0] dbg_post_r0,
    input  wire [31:0] dbg_post_r1,
    input  wire [31:0] dbg_post_r2,
    input  wire [31:0] dbg_post_r3, dbg_post_r4, dbg_post_r5,
    output reg         m_valid,        // a start has been seen since reset
    output reg  [31:0] m_dg,           // model dg during this cycle's previous cycle (t)
    output wire [31:0] exp_dg,         // model dg during this cycle (after E_t)
    // internals, for the check's lemma and covers (added after phase 1, no logic change)
    output wire [31:0] o_p_out, o_opins,
    output wire        o_ldt, o_outchg, o_run, o_stop, o_start, o_listed
);
  localparam [31:0] POLY = 32'h04C11DB7;

  function [31:0] fold(input [31:0] d, input [31:0] x);
    fold = {d[30:0], 1'b0} ^ (d[31] ? POLY : 32'd0) ^ x;
  endfunction

  // outputs in folded form: bits [31:24] oe, [23:16] out, [12:8] ob ^ 0x1F
  wire [31:0] o_now = {uio_oe, uio_out, 3'b000, ob_out ^ 5'h1F, 8'h00};

  wire [7:0] op  = dbg_commit_insn[31:24];
  wire [2:0] rd  = {dbg_commit_insn[19], dbg_commit_insn[23:22]};
  reg  [31:0] post_rd;
  always @(*)
    case (rd)
      3'd0: post_rd = dbg_post_r0;
      3'd1: post_rd = dbg_post_r1;
      3'd2: post_rd = dbg_post_r2;
      3'd3: post_rd = dbg_post_r3;
      3'd4: post_rd = dbg_post_r4;
      default: post_rd = dbg_post_r5;
    endcase
  // (a sum of compares, not a case: Yosys turns a constant case into a ROM, whose contents
  // are free in a k-induction step)
  wire listed =
      (op == 8'h08) | (op == 8'h09) | (op == 8'h0A) | (op == 8'h0B) |   // MOV MOVI MOVHI ADD
      (op == 8'h0C) | (op == 8'h0D) | (op == 8'h0E) | (op == 8'h0F) |   // SUB AND OR XOR
      (op == 8'h12) | (op == 8'h13) | (op == 8'h14) | (op == 8'h17) |   // SHL SHR ADDI STSH
      (op == 8'h20) | (op == 8'h30) | (op == 8'h32) |                    // RDTIME GETP GETI
      (op == 8'h38) | (op == 8'h37) | (op == 8'h3D) |                   // POP GETC GETL
      ((GETM_FOLDS != 0) & (op == 8'h3F));                              // GETM (v3), F1
  wire complete = (dbg_commit_outcome == 2'd0);
  wire is_ldt   = (op == 8'h34);

  // registered at E_t from cycle t
  reg        r_start, r_stop, r_run;
  reg [31:0] r_opins;        // folded outputs during t
  reg [31:0] p_out;          // folded outputs during t-1, 0 if E_(t-1) was a start edge
  reg        r_outchg;       // outputs during t differ from outputs during t-1
  reg        r_ldt;          // an LDT completed at E_(t-1) (its record was seen during t)
  reg [31:0] r_ldt_v;

  always @(posedge clk) begin
    if (!rst_n) begin
      r_start <= 1'b0; r_stop <= 1'b0; r_run <= 1'b0;
      r_opins <= 32'd0; p_out <= 32'd0; r_outchg <= 1'b0;
      r_ldt <= 1'b0; r_ldt_v <= 32'd0;
      m_valid <= 1'b0; m_dg <= 32'hFFFFFFFF;       // "dg = 0xFFFFFFFF at reset"
    end else begin
      r_start  <= start;
      r_stop   <= stop;
      r_run    <= running;
      r_opins  <= o_now;
      r_outchg <= (o_now != p_out);
      p_out    <= start ? 32'd0 : o_now;
      // the record seen during t describes E_(t-1); E_(t-1) must not be a start edge (R3)
      r_ldt    <= dbg_commit_valid & complete & is_ldt & ~r_start;
      r_ldt_v  <= post_rd;
      m_valid  <= m_valid | start;
      m_dg     <= exp_dg;
    end
  end

  // edge E_t, evaluated in cycle t+1
  wire cm_now  = dbg_commit_valid;
  wire [31:0] cw = cm_now ? {16'd0, dbg_commit_outcome, dbg_commit_ctx, 3'b000, dbg_commit_pc} : 32'd0;
  // NB (spec): cw = (outcome << 14) | (ctx << 12) | pc; pc[8:0] occupies bits 8..0
  wire [31:0] wv = ((cm_now & complete & listed) ? post_rd : 32'd0) ^ (r_ldt ? r_ldt_v : 32'd0);
  wire active = cm_now | r_ldt | r_outchg;
  wire [31:0] x = r_opins ^ cw ^ wv;

  assign {o_p_out, o_opins} = {p_out, r_opins};
  assign {o_ldt, o_outchg, o_run, o_stop, o_start, o_listed} =
         {r_ldt, r_outchg, r_run, r_stop, r_start, listed};

  assign exp_dg = r_start             ? 32'hFFFFFFFF :
                  (r_stop | ~r_run)    ? m_dg :
                  active               ? fold(m_dg, x) : m_dg;
endmodule

// The check, bound in esc_core under `ifdef ESC_DG_CHECK (esc_core.sby tasks dg, dg_bmc,
// dg_cover). Assertions dg_*, covers dg_cv_*. It sees the core's ports and, for the two
// assertions on the register itself, dg and its previous-output register dg_prev.
module esc_digest_check #(parameter GETM_FOLDS = 1) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    input  wire        stop,
    input  wire        running,
    input  wire [7:0]  uio_out,
    input  wire [7:0]  uio_oe,
    input  wire [4:0]  ob_out,
    input  wire        dbg_commit_valid,
    input  wire [1:0]  dbg_commit_ctx,
    input  wire [8:0]  dbg_commit_pc,
    input  wire [31:0] dbg_commit_insn,
    input  wire [1:0]  dbg_commit_outcome,
    input  wire [31:0] dbg_post_r0,
    input  wire [31:0] dbg_post_r1,
    input  wire [31:0] dbg_post_r2,
    input  wire [31:0] dbg_post_r3, dbg_post_r4, dbg_post_r5,
    input  wire [4:0]  dbg_sel,
    input  wire [31:0] dbg_rdata,
    input  wire [31:0] dg,            // the RTL's digest register
    input  wire [20:0] dg_prev        // the RTL's previous outputs ({~ob, uio_oe, uio_out})
);
  wire        m_valid;
  wire [31:0] m_dg, exp_dg, p_out, r_opins;
  wire        r_ldt, r_outchg, r_run, r_stop, r_start, listed;
`ifdef ESC_DG_LITERAL
  localparam G = 0;              // the list as sec. 10.1 printed it up to v3.3 (task dg_lit)
`else
  localparam G = GETM_FOLDS;
`endif
  esc_digest_ref #(.GETM_FOLDS(G)) u_ref (
    .clk(clk), .rst_n(rst_n), .start(start), .stop(stop), .running(running),
    .uio_out(uio_out), .uio_oe(uio_oe), .ob_out(ob_out),
    .dbg_commit_valid(dbg_commit_valid), .dbg_commit_ctx(dbg_commit_ctx),
    .dbg_commit_pc(dbg_commit_pc), .dbg_commit_insn(dbg_commit_insn),
    .dbg_commit_outcome(dbg_commit_outcome),
    .dbg_post_r0(dbg_post_r0), .dbg_post_r1(dbg_post_r1),
    .dbg_post_r2(dbg_post_r2), .dbg_post_r3(dbg_post_r3), .dbg_post_r4(dbg_post_r4), .dbg_post_r5(dbg_post_r5),
    .m_valid(m_valid), .m_dg(m_dg), .exp_dg(exp_dg),
    .o_p_out(p_out), .o_opins(r_opins), .o_ldt(r_ldt), .o_outchg(r_outchg), .o_run(r_run),
    .o_stop(r_stop), .o_start(r_start), .o_listed(listed));

`ifdef FORMAL
  reg f_past = 1'b0;
  always @(posedge clk) f_past <= 1'b1;

  always @(*) if (f_past && rst_n) begin
    // DG1: the digest register is the model's in every cycle
    dg_eq: assert (dg == exp_dg);
    // DG2: READ_DBG select 16 returns it (any dbg_sel_ctx)
    if (dbg_sel == 5'd16) dg_rd16: assert (dbg_rdata == exp_dg);
    // DG3: from reset to the first start dg is 0xFFFFFFFF (R5)
    if (!m_valid) dg_pre: assert (dg == 32'hFFFFFFFF);
    // DGL0 (lemma): a run follows a start (run is set only by start, both cleared by reset)
    if (running) dg_l_run: assert (m_valid);
    // DGL1 (lemma): during a run the previous-output register holds the model's comparison
    // value, in its own bit order
    if (m_valid && running)
      dg_l_prev: assert (p_out == {dg_prev[15:8], dg_prev[7:0], 3'b000, dg_prev[20:16], 8'h00});
  end

  // reachability (dg_cover): each kind of active edge folds, under the design's assumptions
  always @(*) if (f_past && rst_n && m_valid && r_run && !r_stop && !r_start) begin
    dg_cv_commit: cover (dbg_commit_valid && dbg_commit_outcome == 2'd0 && listed);
    dg_cv_wait:   cover (dbg_commit_valid && dbg_commit_outcome == 2'd1);
    dg_cv_fault:  cover (dbg_commit_valid && dbg_commit_outcome == 2'd2);
    dg_cv_ldt:    cover (r_ldt && !dbg_commit_valid);
    dg_cv_out:    cover (r_outchg && !dbg_commit_valid && !r_ldt && r_opins[31:16] != 16'd0);
    dg_cv_ob:     cover (r_outchg && r_opins[12:8] != 5'd0);
    dg_cv_span:   cover (dbg_commit_valid && dbg_commit_pc[8]);
    dg_cv_getm:   cover (dbg_commit_valid && dbg_commit_outcome == 2'd0 && dbg_commit_insn[31:24] == 8'h3F);
    dg_cv_idle:   cover (!dbg_commit_valid && !r_ldt && !r_outchg);
  end
  // a stop edge after a fold
  always @(*) if (f_past && rst_n && m_valid)
    dg_cv_stop: cover (r_stop && r_run && exp_dg != 32'hFFFFFFFF);
`endif
endmodule
`default_nettype wire
