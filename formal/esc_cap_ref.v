/*
 * esc_cap_ref.v - reference model of the capture unit (formal only, 3.4).
 *
 * Written from docs/11-SEMANTICS.md sec. 6.5, 7.6 (CAPT, GETC), 9 (start, stop) and 10
 * (tape_host_we, tape_ack) alone, before src/esc_cap.v was read. It shares no code with the
 * RTL. formal/esc_cap_env.v binds it to the unit and proves C5 and C7-C12 (docs/04).
 *
 * Inputs are the spec's own quantities, each during cycle t, for the edge E_t that ends t:
 *   start, stop  the run's one-cycle pulses (sec. 2, 9); E_t is a start or stop edge
 *   run          the run flag during cycle t
 *   now          the tick counter during cycle t (sec. 2)
 *   psync        the 13 synchronised inputs during cycle t (sec. 5)
 *   ldst         a commit observed at E_t has opcode LDT or STT, whatever its outcome
 *   host_we      the host writes the tape in cycle t (sec. 10)
 *   line_busy    the line unit makes the port busy in cycle t (sec. 6.6)
 *   capt, capt_v a CAPT completes at E_t with v = R[rs] (sec. 7.6)
 *   tape_ack, tape_ack_v  the host's acknowledge during cycle t (sec. 10)
 * Outputs: the unit's state during cycle t and the drain's tape write in cycle t
 * (`T[wr_addr] <= wr_data` at E_t when `wr`).
 *
 * Spec sentences each line follows are quoted in the comments. Reading choices where the
 * text allows two readings, and why neither changes what can be observed, are marked NOTE.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
module esc_cap_ref (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    input  wire        stop,
    input  wire        run,
    input  wire [31:0] now,
    input  wire [12:0] psync,
    input  wire        ldst,
    input  wire        host_we,
    input  wire        line_busy,
    input  wire        capt,
    input  wire [31:0] capt_v,
    input  wire        tape_ack,
    input  wire [7:0]  tape_ack_v,
    // state during cycle t
    output reg         en,
    output reg         snap,
    output reg         bank,
    output reg  [7:0]  mask,
    output reg  [7:0]  base,
    output reg  [7:0]  lim,
    output reg         ring,
    output reg         stream,
    output reg  [7:0]  ptr,
    output reg  [7:0]  rptr,
    output reg  [7:0]  prev,
    output reg         ovf,
    output reg         full,
    output reg         wrapped,
    output reg  [31:0] ovf_tick,
    output reg  [1:0]  cnt,        // staged records, 0..2
    output reg  [31:0] f0,         // staging head (valid when cnt >= 1)
    output reg  [31:0] f1,         // second record (valid when cnt == 2)
    // the drain in cycle t and what led to it
    output wire        free,
    output wire        held,
    output wire        wr,
    output wire [7:0]  wr_addr,
    output wire [31:0] wr_data,
    output wire        gen,        // a record is generated at E_t
    output wire [31:0] rec         // the record generated at E_t
);
  // "csync is psync[7:0] when bank = 0 and {3'b0, psync[12:8]} when bank = 1, and sync_t
  // in this section means csync during cycle t."
  wire [7:0] csync = bank ? {3'b000, psync[12:8]} : psync[7:0];

  // "A record is the word {levels[7:0], tick[23:0]}: bits 31:24 are csync during the
  // record's tick, bits 23:0 are that tick mod 2^24."
  assign rec = {csync, now[23:0]};

  // "The tape port is busy in cycle t if a commit observed at E_t has opcode LDT or STT,
  // whatever its outcome, or the host writes the tape in cycle t, or the line unit makes
  // it busy in cycle t. Otherwise it is free."
  assign free = !ldst && !host_we && !line_busy;

  // "The successor of ptr is base if ptr + 1 == lim (8-bit compare) and ring or stream is
  // set, and ptr + 1 otherwise."
  wire [7:0] p1   = ptr + 8'd1;
  wire       wrap_mode = ring || stream;
  wire [7:0] succ = (p1 == lim && wrap_mode) ? base : p1;

  // "The drain is held in cycle t if stream and the successor of ptr equals rptr."
  // "The drain in cycle t uses rptr during cycle t."
  assign held = stream && (succ == rptr);

  // "At every edge E_t of a run, unless start or stop is at E_t" (steps 1-3), and "After
  // stop, records still staged are drained (step 1) at the following edges at which the
  // port is free and the drain is not held."
  wire edge_ok = !start && !stop;

  // Step 1. "If the staging FIFO during cycle t is nonempty, the port is free in cycle t
  // and the drain is not held, its head is written, T[ptr] <= head, and removed."
  assign wr      = edge_ok && (cnt != 2'd0) && free && !held;
  assign wr_addr = ptr;
  assign wr_data = f0;

  // "Then ptr <= ptr + 1; if the new value equals lim (8-bit compare): with ring or
  // stream, ptr <= base and wrapped <= 1; with neither, full <= 1, en <= 0, and the rest
  // of the staging FIFO is discarded."
  wire hit      = wr && (p1 == lim);
  wire set_full = hit && !wrap_mode;
  wire set_wrap = hit && wrap_mode;
  wire [7:0] ptr1 = set_wrap ? base : p1;          // only used when wr

  // the staging FIFO after step 1
  wire [1:0]  cnt1 = !wr ? cnt : (set_full ? 2'd0 : cnt - 2'd1);
  wire [31:0] g0   = wr ? f1 : f0;

  // Step 2. "If en during cycle t and step 1 did not set full, a record {sync_t, t mod
  // 2^24} is generated when any of these holds: snap; ((sync_t ^ prev) & mask) != 0;
  // t mod 2^24 == 0 (epoch marker)." Step 3: "A CAPT completing at E_t suppresses step 2."
  wire step2 = edge_ok && run && en && !set_full && !capt;
  wire cond  = snap || (((csync ^ prev) & mask) != 8'd0) || (now[23:0] == 24'd0);
  assign gen = step2 && cond;
  // "If the staging FIFO after step 1 already holds 2 records, the record is dropped and
  // ovf <= 1, ovf_tick <= t, en <= 0 (records already staged are still written).
  // Otherwise it is appended."
  wire drop = gen && (cnt1 == 2'd2);
  wire app  = gen && (cnt1 != 2'd2);

  // Step 3, CAPT: "With v[31] = 1 it then sets every capture register as in sec. 7.6,
  // overriding step 1's ptr/flag updates (step 1's tape write still happens). With
  // v[31] = 0 it sets en = snap = 0 after step 1."
  wire capt_on  = edge_ok && capt &&  capt_v[31];
  wire capt_off = edge_ok && capt && !capt_v[31];

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      // sec. 6.5 "Start and reset: en = snap = ovf = full = wrapped = 0, ptr = rptr = 0,
      // mask = base = lim = prev = 0, ring = stream = bank = 0, ovf_tick = 0, staging empty."
      en <= 1'b0; snap <= 1'b0; ovf <= 1'b0; full <= 1'b0; wrapped <= 1'b0;
      ptr <= 8'd0; rptr <= 8'd0; mask <= 8'd0; base <= 8'd0; lim <= 8'd0; prev <= 8'd0;
      ring <= 1'b0; stream <= 1'b0; bank <= 1'b0; ovf_tick <= 32'd0;
      cnt <= 2'd0; f0 <= 32'd0; f1 <= 32'd0;
    end else if (start) begin
      // the same list at a start edge; "at every edge E_t with tape_ack during cycle t,
      // except a start edge, rptr <= tape_ack_v": the acknowledge is ignored here
      en <= 1'b0; snap <= 1'b0; ovf <= 1'b0; full <= 1'b0; wrapped <= 1'b0;
      ptr <= 8'd0; rptr <= 8'd0; mask <= 8'd0; base <= 8'd0; lim <= 8'd0; prev <= 8'd0;
      ring <= 1'b0; stream <= 1'b0; bank <= 1'b0; ovf_tick <= 32'd0;
      cnt <= 2'd0;
    end else begin
      // "rptr <= tape_ack_v, while stopped too; a CAPT that enables at E_t overrides it"
      if (tape_ack) rptr <= tape_ack_v;

      if (stop) begin
        // sec. 9 Stop: "capture generation stops (en = 0) and staged records drain".
        // NOTE: snap is not named at stop; it is read only while en (step 2), and every
        // way back to en = 1 (a CAPT enable) sets snap = 1, so its value here is never
        // observed. The model keeps it; the binding compares snap only while en.
        en <= 1'b0;
      end else begin
        // step 1
        if (wr) begin
          ptr <= ptr1;
          if (set_wrap) wrapped <= 1'b1;
          if (set_full) begin
            full <= 1'b1;
            en   <= 1'b0;
          end
        end
        cnt <= cnt1;
        f0  <= g0;

        // step 2
        if (step2) begin
          // NOTE: "Then prev <= sync_t and snap <= 0" is read as applying whenever step 2
          // runs. Read instead as "only when a record is generated", prev would differ
          // only in pins outside the mask between records, and the masked bits agree in
          // every cycle while en (a masked change always generates), so the records are
          // the same under both readings. The binding compares prev & mask only.
          prev <= csync;
          snap <= 1'b0;
        end
        if (drop) begin
          ovf      <= 1'b1;
          ovf_tick <= now;
          en       <= 1'b0;
        end
        if (app) begin
          if (cnt1 == 2'd0) f0 <= rec;
          else              f1 <= rec;
          cnt <= cnt1 + 2'd1;
        end

        // step 3
        if (capt_on) begin
          // sec. 7.6: "en = 1, snap = 1, mask = v[23:16], lim = v[15:8], base = v[7:0],
          // ring = v[24], bank = v[25], stream = v[26] and rptr = base, ptr = base,
          // ovf = full = wrapped = 0, ovf_tick = 0, staging emptied"
          en <= 1'b1; snap <= 1'b1;
          mask <= capt_v[23:16]; lim <= capt_v[15:8]; base <= capt_v[7:0];
          ring <= capt_v[24]; bank <= capt_v[25]; stream <= capt_v[26];
          rptr <= capt_v[7:0]; ptr <= capt_v[7:0];
          ovf <= 1'b0; full <= 1'b0; wrapped <= 1'b0; ovf_tick <= 32'd0;
          cnt <= 2'd0;
        end
        if (capt_off) begin
          // sec. 7.6: "en = 0 and snap = 0 (no record is generated at E_c); the other
          // capture registers keep their values after sec. 6.5 step 1"
          en <= 1'b0; snap <= 1'b0;
        end
      end
    end
  end
endmodule
`default_nettype wire
