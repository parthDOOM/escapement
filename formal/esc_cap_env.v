/*
 * esc_cap_env.v - assume-guarantee harness for the capture unit (formal only, 3.4).
 *
 * Binds the reference model formal/esc_cap_ref.v (written from docs/11-SEMANTICS.md
 * sec. 6.5, 7.6, 9 and 10 alone) to src/esc_cap.v, both driven by the same inputs, and
 * proves C5 and C7-C12 (docs/04; C6 is live reload's) for all time by k-induction
 * (`sby -f esc_cap.sby kind`), with C1-C4 (the unit's own FORMAL block) in the same proof.
 * The unit's inputs follow what esc_core guarantees (its capio assertions, C13):
 *   - the unit's `busy` is the OR of the three sec. 6.5 causes: an LDT or STT commit
 *     observed at the edge, a host tape write, the line unit's use of the port;
 *   - `stop` is masked by `start` (esc_core's stop_q: start wins);
 *   - a CAPT completes only during a run, never at a start or stop edge;
 *   - the first cycle is in reset.
 * Everything else is unconstrained: `now` (any value in any cycle, which covers the
 * core's counter and reaches the epoch marker at once), the pins, the host's acknowledge,
 * CAPT operands, the busy causes (host writes included, which the host makes only while
 * stopped).
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
module esc_cap_env (
    input wire        clk,
    input wire        rst_n,
    input wire        start,
    input wire        stop_in,
    input wire [31:0] now,
    input wire [12:0] psync,
    input wire        ldst,
    input wire        host_we,
    input wire        line_busy,
    input wire        capt,
    input wire [31:0] capt_v,
    input wire        tape_ack,
    input wire [7:0]  tape_ack_v
);
  wire stop = stop_in & ~start;                 // esc_core: stop_q = stop & ~start

  reg run;
  always @(posedge clk or negedge rst_n)
    if (!rst_n)     run <= 1'b0;
    else if (start) run <= 1'b1;
    else if (stop)  run <= 1'b0;

  reg f_init = 1'b1;
  always @(posedge clk) f_init <= 1'b0;
  always @(*) begin
    if (f_init) assume (!rst_n);
    if (capt) assume (run && !start && !stop_in);
  end

  // ---------------------------------------------------------------- the unit
  wire        drain;
  wire [7:0]  ptr, rptr, prev;
  wire [31:0] head, status, cfg, ovf_tick, st1;
  wire        snap;
  esc_cap u (
      .clk(clk), .rst_n(rst_n), .start(start), .stop(stop), .run(run), .now(now),
      .psync(psync), .busy(ldst | host_we | line_busy), .ack(tape_ack), .ack_v(tape_ack_v),
      .capt_we(capt), .capt_v(capt_v),
      .drain(drain), .ptr_o(ptr), .head_o(head), .status(status), .cfg(cfg), .rptr(rptr),
      .ovf_tick(ovf_tick), .f_st1(st1), .f_prev(prev), .f_snap(snap));
  wire       en      = status[31];
  wire       ovf     = status[30];
  wire       full    = status[29];
  wire       wrapped = status[28];
  wire [1:0] n       = status[9:8];
  wire [7:0] mask    = cfg[23:16];
  wire [7:0] lim     = cfg[15:8];
  wire [7:0] base    = cfg[7:0];
  wire       stream  = cfg[26];

  // ---------------------------------------------------------------- the model
  wire        m_en, m_snap, m_bank, m_ring, m_stream, m_ovf, m_full, m_wrapped;
  wire [7:0]  m_mask, m_base, m_lim, m_ptr, m_rptr, m_prev;
  wire [31:0] m_ovf_tick, m_f0, m_f1, m_wr_data, m_rec;
  wire [1:0]  m_cnt;
  wire        m_free, m_held, m_wr, m_gen;
  wire [7:0]  m_wr_addr;
  esc_cap_ref m (
      .clk(clk), .rst_n(rst_n), .start(start), .stop(stop), .run(run), .now(now),
      .psync(psync), .ldst(ldst), .host_we(host_we), .line_busy(line_busy),
      .capt(capt), .capt_v(capt_v), .tape_ack(tape_ack), .tape_ack_v(tape_ack_v),
      .en(m_en), .snap(m_snap), .bank(m_bank), .mask(m_mask), .base(m_base), .lim(m_lim),
      .ring(m_ring), .stream(m_stream), .ptr(m_ptr), .rptr(m_rptr), .prev(m_prev),
      .ovf(m_ovf), .full(m_full), .wrapped(m_wrapped), .ovf_tick(m_ovf_tick),
      .cnt(m_cnt), .f0(m_f0), .f1(m_f1), .free(m_free), .held(m_held), .wr(m_wr),
      .wr_addr(m_wr_addr), .wr_data(m_wr_data), .gen(m_gen), .rec(m_rec));

  // a word x is in the region [base, lim) mod 256 (base == lim: all 256)
  function in_region(input [7:0] x, input [7:0] b, input [7:0] l);
    in_region = (l - b == 8'd0) || ((x - b) < (l - b));
  endfunction

  reg f_capt_q = 1'b0;                          // a CAPT completed at the last edge
  always @(posedge clk) f_capt_q <= rst_n && capt;

  always @(*) if (rst_n) begin
    // C5 record contents: every record the unit stages, and so every word a drain
    // writes, is the model's {csync during the record's tick, tick mod 2^24}, in the
    // model's FIFO order
    if (m_cnt != 2'd0) c5_head: assert (head == m_f0);
    if (m_cnt == 2'd2) c5_second: assert (st1 == m_f1);
    if (m_wr) c5_write: assert (head == m_wr_data);

    // C7 when records are generated: the unit stages exactly the model's records (a
    // snapshot, a masked change against prev, the epoch marker), so its staged count is
    // the model's in every cycle; snap and the watched bits of prev agree while en
    // (lemmas: outside en, and outside the mask, they are never read)
    c7_count: assert (n == m_cnt);
    if (m_en) c7_snap: assert (snap == m_snap);
    if (m_en && !m_snap) c7_prev: assert (((prev ^ m_prev) & m_mask) == 8'd0);

    // C8 the drain during a run: it writes in exactly the model's cycles (staged, the port
    // free of LDT/STT commits, host writes and the line unit, not held) and at T[ptr]
    if (run) c8_drain: assert (drain == m_wr);
    if (run && m_wr) c8_addr: assert (ptr == m_wr_addr);

    // C9 end conditions: full and en at lim without ring or stream, the wrap and wrapped,
    // ovf, ovf_tick and en when a record meets a full FIFO; ptr follows
    c9_en: assert (en == m_en);
    c9_flags: assert ({ovf, full, wrapped} == {m_ovf, m_full, m_wrapped});
    c9_ptr: assert (ptr == m_ptr);
    c9_ovf_tick: assert (ovf_tick == m_ovf_tick);

    // C10 stream hold and acknowledge: rptr is the model's (the host's acknowledge at
    // every edge but a start edge, overridden by an enabling CAPT), a held drain never
    // writes, and an rptr outside the region never holds the drain
    c10_rptr: assert (rptr == m_rptr);
    if (m_held) c10_held: assert (!drain);
    if (stream && !in_region(rptr, base, lim) && n != 2'd0 && m_free && !start && !stop)
      c10_outside: assert (drain);

    // C11 CAPT at its edge: the configuration it sets (sec. 7.6) and keeps, and the whole
    // state after its edge: it suppresses generation, overrides step 1's pointer and flag
    // updates but not its tape write (v[31] = 1), or clears en and snap after step 1
    // (v[31] = 0)
    c11_cfg: assert (cfg == {5'd0, m_stream, m_bank, m_ring, m_mask, m_lim, m_base});
    if (f_capt_q) c11_after: assert (status == {m_en, m_ovf, m_full, m_wrapped, 18'd0, m_cnt, m_ptr}
                                     && rptr == m_rptr && ovf_tick == m_ovf_tick
                                     && (!m_en || snap == m_snap));

    // C12 after stop: staged records still drain, at the model's edges and addresses
    if (!run) c12_drain: assert (drain == m_wr);
    if (!run && m_wr) c12_addr: assert (ptr == m_wr_addr);
  end

  // reachability (vacuity guard): each behaviour above occurs
  always @(*) if (rst_n) begin
    cv_epoch:   cover (m_gen && now[23:0] == 24'd0 && !m_snap);
    cv_change:  cover (m_gen && !m_snap && now[23:0] != 24'd0);
    cv_ovf:     cover (m_en && m_cnt == 2'd2 && m_gen && !m_wr);
    cv_full:    cover (m_wr && m_lim - m_ptr == 8'd1 && !m_ring && !m_stream && m_cnt == 2'd2);
    cv_wrap:    cover (m_wr && m_lim - m_ptr == 8'd1 && m_stream);
    cv_held:    cover (m_held && m_cnt == 2'd2 && m_free);
    cv_outside: cover (m_stream && !in_region(m_rptr, m_base, m_lim) && m_wr);
    cv_capt_wr: cover (capt && capt_v[31] && m_wr);
    cv_capt_off_wr: cover (capt && !capt_v[31] && m_wr && m_en);
    cv_stopped: cover (!run && m_wr);
    cv_busy:    cover (m_cnt != 2'd0 && !m_held && (ldst ^ host_we ^ line_busy) && !start && !stop);
  end
endmodule
`default_nettype wire
