  // esc_core_not_6edf7a77: dcs_ok <= run & (...), not ~run & (...) (line 1394). dcs_ok_s is the
  // mutant's dcs_ok (deadval.py); it is read only by dcs_en, which loads the debug cache
  // (dbg_cs) and its tag: both shadowed here with the mutant's enable. dbg_cs reaches only
  // dbg_rdata (selects 0-8), which the host takes only when dbg_sel and dbg_sel_ctx have held
  // and no strobe has reached the core for 14 cycles (XL-DBG, escapement_host_xl.v, proved);
  // a stop is such a strobe. xa_quiet counts cycles since the last stop, start or change of
  // either select (a subset of XL-DBG's strobes, so it is never smaller than the host's
  // count: asserting against it is the stronger check).
  wire        xa_dcs_en_s = (cctx == sk) & (run | ~dcs_ok_s | (dcs_tag_s != {dbg_sel[3:0], sk}));
  reg  [31:0] dbg_cs_s;
  reg  [5:0]  dcs_tag_s;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin dbg_cs_s <= 32'd0; dcs_tag_s <= 6'd0; end
    else if (xa_dcs_en_s) begin dbg_cs_s <= dcs; dcs_tag_s <= {dbg_sel[3:0], sk}; end
  reg  [4:0]  xa_quiet;
  reg  [4:0]  xa_sel_q;
  reg  [1:0]  xa_ctx_q;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin xa_quiet <= 5'd0; xa_sel_q <= 5'd0; xa_ctx_q <= 2'd0; end
    else begin
      xa_sel_q <= dbg_sel; xa_ctx_q <= dbg_sel_ctx;
      if (start || stop || dbg_sel != xa_sel_q || dbg_sel_ctx != xa_ctx_q) xa_quiet <= 5'd0;
      else if (xa_quiet != 5'd31) xa_quiet <= xa_quiet + 5'd1;
    end
  // the host's spacing, XL-GAP (escapement_host_xl.v, proved; project.v wires start and stop
  // straight from the host): a start or stop comes at least 12 cycles after reset and after
  // the previous start or stop. Without it a STOP and a START one cycle apart (not possible
  // from the SPI port: each is a command frame) leave the mutant's cache a reload behind,
  // which BMC shows lasting into a junior paired context's run (2026-12-02, step 18).
  // XL-GAP covers ctx_stop and ctx_start too, and XL-LIVE says those come the cycle after a
  // running cycle (the host refuses them while stopped)
  wire        xa_gstr = start | stop | (ctx_stop != 4'd0) | (ctx_start != 4'd0);
  reg  [4:0]  xa_gap;
  reg         xa_run_q;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin xa_gap <= 5'd0; xa_run_q <= 1'b0; end
    else begin
      xa_run_q <= run;
      if (xa_gstr) xa_gap <= 5'd0;
      else if (xa_gap != 5'd31) xa_gap <= xa_gap + 5'd1;
    end
  always @(*) if (xa_gstr) assume (xa_gap >= 5'd12);
  always @(*) if (ctx_stop != 4'd0 || ctx_start != 4'd0) assume (xa_run_q);
  // XL-SEL (proved there too; project.v wires dbg_ctx and dbg_sel straight to the core): a
  // change of the selects comes at least 12 cycles after reset and after the previous one
  reg  [4:0]  xa_sgap;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) xa_sgap <= 5'd0;
    else if (dbg_sel != xa_sel_q || dbg_sel_ctx != xa_ctx_q) xa_sgap <= 5'd0;
    else if (xa_sgap != 5'd31) xa_sgap <= xa_sgap + 5'd1;
  always @(*) if (rst_n && (dbg_sel != xa_sel_q || dbg_sel_ctx != xa_ctx_q)) assume (xa_sgap >= 5'd12);
  // the check: the cache differs only where the host does not read it
  always @(*) if (rst_n && dbg_cs != dbg_cs_s) assert (xa_quiet < 5'd14);
  // lemma: the difference lasts at most two stopped cycles after a stop (the mutant's dcs_ok
  // set during a run is cleared in the first stopped cycle, and the cache reloads in the next)
  // lemma: an LDT write-back (ld_v) follows a run cycle (its commit's), so no register changes
  // through it while stopped, beyond the first stopped cycle
  reg xa_prun;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) xa_prun <= 1'b0;
    else        xa_prun <= run;
  always @(*) if (rst_n && ld_v) assert (xa_prun);
  // and the original's dcs_ok is set only after a stopped cycle (dcs_ok <= ~run & ...)
  always @(*) if (rst_n && dcs_ok) assert (!xa_prun);
  // coherence (lemmas, proved here): the field a tag {sel, ctx} names, read straight from the
  // context arrays (as dcs reads them for cctx)
  function [31:0] xa_at(input [5:0] t);
    reg [1:0] k;
    begin
      k = t[1:0];
      case (t[5:2])
        4'd0:    xa_at = c_r0[32*k +: 32];
        4'd1:    xa_at = c_r1[32*k +: 32];
        4'd2:    xa_at = c_r2[32*k +: 32];
        4'd3:    xa_at = c_r3[32*k +: 32];
        4'd4:    xa_at = c_sh[32*k +: 32];
        4'd5:    xa_at = {16'd0, c_lc[16*k +: 16]};
        4'd6:    xa_at = c_tmr[32*k +: 32];
        4'd7:    xa_at = {6'd0, c_lr[9*k+8], c_pc[9*k+8], c_lr[9*k +: 8], c_pc[9*k +: 8], 4'd0,
                          c_state[2*k +: 2], c_z[k], c_c[k]};
        default: xa_at = c_ish[32*k +: 32];
      endcase
    end
  endfunction
  // (settled: no select change this cycle either, as the tag follows one cycle later)
  wire xa_settled = !run && xa_gap >= 5'd3 && xa_sgap >= 5'd2
                    && dbg_sel == xa_sel_q && dbg_sel_ctx == xa_ctx_q && !xa_gstr;
  wire [31:0] xa_at_g = xa_at(dcs_tag), xa_at_m = xa_at(dcs_tag_s);   // (for traces)
  always @(*) if (rst_n && xa_settled) begin
    assert (dcs_ok && dcs_tag == {dbg_sel[3:0], sk} && dbg_cs == xa_at(dcs_tag));
    assert (dcs_tag_s == {dbg_sel[3:0], sk} && dbg_cs_s == xa_at(dcs_tag_s));
  end
  // in a run (12 cycles or more after the stop, XL-GAP) the two caches are equal: both load at
  // every slot of sk, and they were equal and coherent at the start
  always @(*) if (rst_n && run) assert (dbg_cs == dbg_cs_s && dcs_tag == dcs_tag_s);
  // (counted from the stop, xa_gap: within it at most one select change, XL-SEL, so cctx
  // meets sk again within two cycles)
  always @(*) if (rst_n && (dbg_cs != dbg_cs_s || dcs_tag != dcs_tag_s)) assert (!run && xa_gap < 5'd5);
