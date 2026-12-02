  // esc_core_const_ca1d67be / esc_core_arith_acea6627: while stopped nq is dbg_sel_ctx + 2
  // (or - 1), not + 1. nq_s is the mutant's nq (deadval.py). nq's reads: f_chain and x_npc
  // (through f_pc only with f_chain), both needing x_ok (the main check); and illegal_n
  // (span_on[nq]), registered as illegal at every enabled p3 edge (line 1288), whose every
  // reader is gated by commit_valid (outcome's consumers: cm_ok, cm_wf, cm_fault, cm_wait,
  // the digest, the fault record; the decode strobes w_*: esc_greg enables and esc_ctx's
  // commit effects, all under commit_valid or cm_ok; dbg_commit_outcome is unconnected in
  // project.v): shadowed here.
  wire illegal_n_s = illegal_of(p2_insn) | far_of(p2_insn[31:24], p2_insn[8], span_on[nq_s]);
  reg  illegal_s;
  always @(posedge gc_p3 or negedge rst_n)
    if (!rst_n)     illegal_s <= 1'b1;
    else if (ge_p3) illegal_s <= illegal_n_s;
  always @(*) if (rst_n && illegal != illegal_s) assert (!commit_valid);
