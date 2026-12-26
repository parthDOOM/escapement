/*
 * esc_pins.v - everything between the pads and the contexts (docs/11-SEMANTICS.md §5, §6.3, §8, §9.1).
 *
 * Copyright (c) 2026 Escapement contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * In    The 13 pads go through two flip-flops (psync). Each context sees them as 8 logical pins
 *       through its bank: bank A is physical 0-7, bank B physical 8-12 as logical 0-4.
 * Whose A pin has one owner, a context. pown[13k+p] says that context k owns physical pin p.
 * Out   One level and one output enable per pin (pin_val, pin_oe). At an edge, in this order: the
 *       retiring DRIVEs of the contexts write them, except the pins the line unit claims; a
 *       context that faults, stops or restarts releases its pins; the line unit writes its own.
 *
 * Understudies (§9.1). In a pair with one, context 2p+1 (u) runs context 2p's (k) program one tick
 * behind, both own the pair's pins, and the pads follow one of them, the driver. So the pair's
 * pins exist three times: as k last set them (k_val, k_oe), as u did (u_val, u_oe), and in the
 * pin registers, which take the driver's copy: u's at once and k's a tick late. The two copies
 * then name the same levels on every tick, and changing the driver changes no pin. The driver
 * changes when it is no longer live and the other context is, and at a swap (esc_core.v), and is
 * the lead again when both restart together. `differ` records that the copies
 * disagreed at some edge while both were live.
 */
// verification builds see the pins' synchronisers and copies (ports o_* and c_pval)
`ifdef FORMAL
`define ESC_PINS_OBS
`endif
`ifdef ESC_ISA_CHECK
`define ESC_PINS_OBS
`endif
`default_nettype none

// One copy of the pins at the next edge: the DRIVEs of the contexts that write this copy, then
// the releases.
/* verilator lint_off DECLFILENAME */
module esc_pin_copy (
    input  wire [12:0] val, oe,          // the copy during this cycle
    input  wire [3:0]  drive,            // context k writes this copy, and a DRIVE of it retires
    input  wire [51:0] d_mask, d_val, d_oe,  // its physical mask, levels and enables (13 bits each)
    input  wire [12:0] release_m,        // pins released at this edge
    output reg  [12:0] val_n, oe_n
);
  integer k;
  always @* begin
    val_n = val;
    oe_n  = oe;
    for (k = 0; k < 4; k = k + 1) if (drive[k]) begin
      val_n = (val_n & ~d_mask[13*k +: 13]) | (d_val[13*k +: 13] & d_mask[13*k +: 13]);
      oe_n  = (oe_n  & ~d_mask[13*k +: 13]) | (d_oe[13*k +: 13]  & d_mask[13*k +: 13]);
    end
    oe_n = oe_n & ~release_m;
  end
endmodule
/* verilator lint_on DECLFILENAME */

module esc_pins (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,            // a run starts at this edge
    input  wire        stop,             // the run stops at this edge
    input  wire        run,
    // configuration, static during a run
    input  wire [3:0]  ctx_enable,
    input  wire [3:0]  ctx_bank,
    input  wire [12:0] pin_owned,
    input  wire [25:0] pin_owner,
    input  wire [7:0]  pin_od,
    input  wire [1:0]  und,              // pair p has an understudy, and both contexts are on
    // pads
    input  wire [7:0]  uio_in,
    input  wire [4:0]  ib_in,
    input  wire [12:0] pin_h,            // the pads sampled at the falling edge (project.v)
    output wire [7:0]  uio_out,
    output wire [7:0]  uio_oe,
    output wire [4:0]  ob_out,
    // what the contexts, the capture unit and the monitor see
    output reg  [12:0] psync,            // the pads, synchronised
    output wire [31:0] vsync,            // context k's 8 logical inputs
    output wire [31:0] owned_by,         // ... and the logical pins it owns
    output wire [51:0] pown,             // ... and the physical ones
    // what the contexts do
    input  wire [3:0]  c_drv,            // a DRIVE of context k retires at this edge
    input  wire [31:0] c_dmask, c_dval, c_doe,
    input  wire [3:0]  dead_k,           // k faults or is stopped at this edge
    input  wire [3:0]  rs_k,             // k restarts at this edge
    input  wire [1:0]  rs_both,          // pair p's lead does, and its understudy at the next one
    input  wire [1:0]  sw_go,            // pair p changes its driver at this edge (a swap)
    // the line unit: its owner's inputs, and its pin writes (logical pins of bank lu_bank)
    input  wire        lu_owned,
    input  wire        lu_bank,
    input  wire [3:0]  lu_sel,           // its owner, one-hot, or both contexts of a pair (9.1)
    input  wire        lu_pair,          // its owner's pair has an understudy, whose inputs it sees
    input  wire        lu_on,            // ... and one of the two goes on after this edge
    input  wire [7:0]  lu_claim_u,       // the claimed pins during the cycle before
    input  wire [1:0]  lu_unlike,        // the contexts of pair p asked the unit for different things
    output wire [7:0]  lu_view, lu_view_h,
    input  wire [7:0]  lu_claimed, lu_rel, lu_drv, lu_dval,
    input  wire        lu_doe,
    // understudies
    input  wire [1:0]  differ_clr,
    output wire [1:0]  drv,              // pair p: 1 when u drives
    output wire [1:0]  drv_n,            // ... after this edge
    output wire [3:0]  live,             // not stopped nor faulted since its start
    output wire [1:0]  differ,
    // the pin registers, and each context's own copy of its pins
    output wire [12:0] pin_val, pin_oe,
    output wire [51:0] c_poe
`ifdef ESC_PINS_OBS
    // verification only: the synchronisers and the copies
    , output wire [12:0] o_s1, o_s3, o_kval, o_koe, o_uval, o_uoe
    , output wire [51:0] c_pval
`endif
);
  function [12:0] to_phys(input bank, input [7:0] v);
    to_phys = bank ? {v[4:0], 8'd0} : {5'd0, v};
  endfunction
  function [7:0] to_logical(input bank, input [12:0] p);
    to_logical = bank ? {3'd0, p[12:8]} : p[7:0];
  endfunction
  wire [3:0] is_u = {und[1], 1'b0, und[0], 1'b0};

  // ------------------------------------------------------------------ inputs
  reg  [12:0] s1;
  wire [12:0] s3;                        // psync during the cycle before: an understudy's inputs
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin s1 <= 13'd0; psync <= 13'd0; end
    else        begin s1 <= {ib_in, uio_in}; psync <= s1; end

  // The falling-edge samples, two flip-flops on: h3 is the pads half a period before psync's
  // sample. Only the line unit's cell decoder reads them, with a configuration in force, which is
  // two edges or more after the unit took its owner (esc_line.v, fresh_h): so they are clocked
  // only while it has one.
  wire [12:0] h2, h3;
  esc_greg #(26) g_hsmp (.clk(clk), .rst_n(rst_n), .en(lu_owned), .d({pin_h, h2}), .q({h2, h3}));
  wire [12:0] h4;                        // ... a cycle older, for the unit of a pair with an understudy
  esc_greg #(13) g_h4 (.clk(clk), .rst_n(rst_n), .en(lu_pair), .d(h3), .q(h4));
  assign lu_view   = to_logical(lu_bank, lu_pair ? s3 : psync);
  assign lu_view_h = to_logical(lu_bank, lu_pair ? h4 : h3);

  // ------------------------------------------------------------------ ownership and views
  genvar k, p;
  generate
    for (k = 0; k < 4; k = k + 1) begin : g_own
      for (p = 0; p < 13; p = p + 1) begin : g_pin      // (a pair with an understudy shares its pins)
        assign pown[13*k + p] = pin_owned[p] & (pin_owner[2*p + 1] == k[1])
                              & ((pin_owner[2*p] == k[0]) | und[k[1]]);
      end
      assign owned_by[8*k +: 8] = to_logical(ctx_bank[k], pown[13*k +: 13]);
      assign vsync[8*k +: 8]    = to_logical(ctx_bank[k], is_u[k] ? s3 : psync);
    end
  endgenerate

  // ------------------------------------------------------------------ who drives a pair
  wire [3:0] live_n = rs_k | (live & ~dead_k);
  generate
    for (p = 0; p < 2; p = p + 1) begin : g_drv
      wire [1:0] l = live_n[2*p +: 2];
      wire       d = drv[p] ^ sw_go[p];
      assign drv_n[p] = und[p] & ~rs_both[p] & (l[d] | ~l[~d] ? d : ~d);
    end
  endgenerate

  // ------------------------------------------------------------------ outputs
  wire [12:0] k_val, k_oe, u_val, u_oe;  // the pair's copies, 0 on every other pin
  wire [12:0] pair1  = pown[26 +: 13] & {13{und[1]}}, pair0 = pown[0 +: 13] & {13{und[0]}};
  wire [12:0] shared = pair1 | pair0;    // the pins of pairs with an understudy

  wire [51:0] d_mask, d_val, d_oe;       // a retiring DRIVE on the physical pins
  wire [51:0] off;                       // the pins context k releases
  generate
    for (k = 0; k < 4; k = k + 1) begin : g_phys
      assign d_mask[13*k +: 13] = to_phys(ctx_bank[k], c_dmask[8*k +: 8]
                                          & ~(lu_sel[k] ? lu_claimed | (is_u[k] ? lu_claim_u : 8'd0) : 8'd0));
      assign d_val[13*k +: 13]  = to_phys(ctx_bank[k], c_dval[8*k +: 8]);
      assign d_oe[13*k +: 13]   = to_phys(ctx_bank[k], c_doe[8*k +: 8]);
      // (the pins the unit drives for a pair stay as they are while one of the two goes on)
      assign off[13*k +: 13]    = pown[13*k +: 13] & {13{dead_k[k] | rs_k[k] | (lu_pair & ~lu_on & lu_sel[k])}}
                                & ~(lu_pair & lu_on & lu_sel[k] ? to_phys(lu_bank, lu_claimed) : 13'd0);
    end
  endgenerate
  function [12:0] offs(input [51:0] o, input [3:0] s);     // the releases of the contexts in s
    offs = (o[0 +: 13] & {13{s[0]}}) | (o[13 +: 13] & {13{s[1]}})
         | (o[26 +: 13] & {13{s[2]}}) | (o[39 +: 13] & {13{s[3]}});
  endfunction

  // every context but the understudies: the pin registers, or k's copy where a pair shares pins
  wire [12:0] m_val, m_oe, uc_val, uc_oe;
  esc_pin_copy u_main (.val((pin_val & ~shared) | k_val), .oe((pin_oe & ~shared) | k_oe),
      .drive(c_drv & ~is_u), .d_mask(d_mask), .d_val(d_val), .d_oe(d_oe),
      .release_m(offs(off, ~is_u) | to_phys(lu_bank, lu_rel)), .val_n(m_val), .oe_n(m_oe));
  wire [12:0] lm    = to_phys(lu_bank, lu_drv), lv = to_phys(lu_bank, lu_dval);
  // the unit of a pair writes every copy of its pins at once
  wire [12:0] ul    = lm & {13{lu_pair}}, ur = to_phys(lu_bank, lu_rel) & {13{lu_pair}};
  wire [12:0] val_n = (m_val & ~lm) | (lv & lm);
  wire [12:0] oe_n  = lu_doe ? (m_oe | lm) : (m_oe & ~lm);
  // the understudies
  esc_pin_copy u_under (.val(u_val), .oe(u_oe), .drive(c_drv & is_u),
      .d_mask(d_mask), .d_val(d_val), .d_oe(d_oe), .release_m(offs(off, is_u) | ur), .val_n(uc_val), .oe_n(uc_oe));
  wire [12:0] un_val = (uc_val & ~ul) | (lv & ul), un_oe = lu_doe ? (uc_oe | ul) : (uc_oe & ~ul);

  // the pin registers: a shared pin takes its driver's copy, u's new one or k's of a tick ago
  wire [12:0] by_u   = (pair1 & {13{drv_n[1]}}) | (pair0 & {13{drv_n[0]}});
  wire [12:0] pval_n = (((val_n & ~shared) | (un_val & by_u) | (k_val & ~by_u)) & ~ul) | (lv & ul);
  wire [12:0] pp_oe  = ((oe_n & ~shared) | (un_oe & by_u) | (k_oe & ~by_u)) & ~ur;
  wire [12:0] poe_n  = lu_doe ? (pp_oe | ul) : (pp_oe & ~ul);
  // clocked at the edges that can change them: a start, a stop, and in a run whatever acts on a pin
  // (with an understudy every edge, since a pin then follows its driver's copy)
  wire pin_mv = start | stop | (run & ((|c_drv) | (|dead_k) | (|rs_k) | (|lu_rel) | (|lu_drv) | (|und)));
  esc_greg #(26) g_pin (.clk(clk), .rst_n(rst_n), .en(pin_mv),
                        .d(start ? 26'd0 : stop ? {pin_val, 13'd0} : {pval_n, poe_n}), .q({pin_val, pin_oe}));

  assign uio_out = pin_val[7:0] & ~pin_od;
  assign uio_oe  = (pin_oe[7:0] & ~pin_od) | (pin_oe[7:0] & ~pin_val[7:0] & pin_od);
  // split pins: released means high, the level bank A floats to on its pull-up
  assign ob_out  = pin_val[12:8] | ~pin_oe[12:8];

  // ------------------------------------------------------------------ the understudies' registers
  // Clocked only while the image has an understudy, and at a start. Without one nothing reads them.
  // (a pin the unit writes at this edge is the same in both copies after it)
  wire [12:0] unlike = ((k_oe ^ un_oe) | (k_oe & un_oe & (k_val ^ un_val))) & ~(ul | ur);
  wire [1:0]  dif_n  = {(&live_n[3:2]) & ((|(unlike & pair1)) | lu_unlike[1]),
                        (&live_n[1:0]) & ((|(unlike & pair0)) | lu_unlike[0])};
  reg  [59:0] und_d;
  always @*
    if (start)     und_d = {52'd0, 2'd0, ctx_enable, 2'd0};
    else if (stop) und_d = {k_val, 13'd0, u_val, 13'd0, drv, live, differ};
    else           und_d = {val_n & shared, oe_n & shared, un_val, un_oe,
                            run ? drv_n : drv, run ? live_n : live,
                            ({2{run}} & dif_n) | (differ & ~(differ_clr & und))};
  esc_greg #(73) g_und (.clk(clk), .rst_n(rst_n), .en(start | (|und)), .d({psync, und_d}),
                        .q({s3, k_val, k_oe, u_val, u_oe, drv, live, differ}));

  // the enables of context k's pins as its own copy has them: what a faulted context must release
  generate
    for (k = 0; k < 4; k = k + 1) begin : g_mine
      assign c_poe[13*k +: 13] = is_u[k] ? u_oe : und[k[1]] ? k_oe : pin_oe;
`ifdef ESC_PINS_OBS
      assign c_pval[13*k +: 13] = is_u[k] ? u_val : und[k[1]] ? k_val : pin_val;
`endif
    end
  endgenerate
`ifdef ESC_PINS_OBS
  assign {o_s1, o_s3, o_kval, o_koe, o_uval, o_uoe} = {s1, s3, k_val, k_oe, u_val, u_oe};
`endif

`ifdef ESC_GATE_CHECK
  // formal/esc_gate.sby: the gated banks against copies clocked at every edge. The pins are equal
  // always; the others hold a stale value while nothing reads them, and are equal whenever
  // something does (the configuration holds still during a run).
  reg  [12:0] f_pv, f_po, f_s3, f_kv, f_ko, f_uv, f_uo, f_h2, f_h3;
  reg  [1:0]  f_drv, f_dif, f_own;       // f_own: the line unit had an owner one and two edges ago
  reg  [3:0]  f_live;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      {f_pv, f_po, f_s3, f_kv, f_ko, f_uv, f_uo, f_h2, f_h3, f_drv, f_dif, f_live, f_own} <= 0;
    end else begin
      f_s3 <= psync; f_h2 <= pin_h; f_h3 <= f_h2; f_own <= {f_own[0], lu_owned};
      if (start) begin
        {f_pv, f_po, f_kv, f_ko, f_uv, f_uo, f_drv, f_dif} <= 0; f_live <= ctx_enable;
      end else if (stop) begin
        f_po <= 0; f_ko <= 0; f_uo <= 0;
      end else begin
        if (run) begin f_pv <= pval_n; f_po <= poe_n; end
        if (und != 0) begin f_kv <= val_n & shared; f_ko <= oe_n & shared; f_uv <= un_val; f_uo <= un_oe; end
        if (run) begin f_live <= rs_k | (f_live & ~dead_k); f_drv <= drv_n; end
        f_dif <= ({2{run}} & dif_n) | (f_dif & ~(differ_clr & und));
      end
    end
  always @(*) if (rst_n) begin
    // a stopped chip drives nothing (proved with the units in place: esc_core.sby, group faulted)
    if (!run) gate_idle: assume ((f_ko | f_uo) == 13'd0);
    // (esc_lpair is cut free here; as built, both are and-ed with und)
    gate_pair: assume ((lu_unlike & ~und) == 2'd0 && (!lu_pair || und != 2'd0));
    gate_out: assert ({pin_val, pin_oe} == {f_pv, f_po});
    gate_pins: assert ({k_val, k_oe, u_val, u_oe, drv, differ} == {f_kv, f_ko, f_uv, f_uo, f_drv, f_dif});
    if (run && und != 0) gate_s3: assert (s3 == f_s3);
    if (run && und[0]) gate_live0: assert (live[1:0] == f_live[1:0]);
    if (run && und[1]) gate_live1: assert (live[3:2] == f_live[3:2]);
    if (run && und == 0) gate_off: assert ({k_val, k_oe, u_val, u_oe, drv, differ} == 0);
    if (f_own[0]) gate_h2: assert (h2 == f_h2);
    if (f_own == 2'b11) gate_h3: assert (h3 == f_h3);
    gate_cv: cover (run && und != 0 && drv != 0 && s3 != 0);
    gate_ch: cover (f_own == 2'b11 && h3 != 0);
  end
`endif
endmodule
`default_nettype wire
