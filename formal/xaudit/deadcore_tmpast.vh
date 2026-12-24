  // esc_core_const_fe399092 and esc_core_const_f0b86753 (3.4.2): a start, or a restart, leaves
  // the timer-passed flag set, not clear. tm_past_s is that mutant's tm_past, written by hand
  // (deadval.py's LINE 0), and more: at a start and at a restart it takes any value at all, so
  // the one proof covers both mutants. tm_past is read only as t_past, in t_rch and t_ahd,
  // whose readers (the commit decode: outcome, w_*, z_src, the fault cause) act only under
  // commit_valid, and in tm_past's own next value. The check: at a commit where the two flags
  // differ the timer has been reached, so t_rch is 1 and t_ahd 0 with either flag, and after it
  // the flags are equal. (Run without FORMAL_ANYNOW: a start sets tmr to 0 and now to 0.)
  reg  [3:0] tm_past_s;
  (* anyseq *) wire [3:0] xa_any;
  wire       xa_rch_s  = rch_tmr | tm_past_s[cctx];
  wire       xa_keep_s = d_op[I_GETL]
                       | (xa_rch_s & far_tmr & (d_op[I_ADDT] | (d_op[I_ADDTR] & (opb[31:30] == 2'b00))));
  integer xa_k;
  always @(posedge clk or negedge rst_n)
    if (!rst_n)     tm_past_s <= 4'd0;
    else if (start) tm_past_s <= xa_any;
    else for (xa_k = 0; xa_k < 4; xa_k = xa_k + 1)
      if (rs_k[xa_k])                                tm_past_s[xa_k] <= xa_any[xa_k];
      else if (commit_valid && cctx == xa_k[1:0])    tm_past_s[xa_k] <= (w_tmr_we & cm_ok) ? xa_keep_s : xa_rch_s;
  always @(*) if (rst_n && commit_valid && tm_past[cctx] != tm_past_s[cctx])
`ifdef XA_CONTROL
    assert (ahd_now);                    // the control: false, so the check must fail
`else
    assert (rch_tmr && !ahd_now);
`endif
  // lemma: while a running context's flags differ, its timer lies less than 12 ticks back (it
  // was set to the frame's first tick at the start or restart, and the first commit is near)
  genvar xa_g;
  generate for (xa_g = 0; xa_g < 4; xa_g = xa_g + 1) begin : g_xa
    wire [31:0] xa_age = now - c_tmr[32*xa_g +: 32];
    always @(*) if (rst_n && run && c_state[2*xa_g +: 2] == ST_RUN && tm_past[xa_g] != tm_past_s[xa_g])
      assert (xa_age < 32'd12);
  end endgenerate
