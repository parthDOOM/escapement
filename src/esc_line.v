/*
 * esc_line.v - the line unit (docs/11-SEMANTICS.md section 6.6, D-33..D-37).
 *
 * Copyright (c) 2026 Escapement contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * One line unit, owned by the first context whose LINE CONFIG commits. It moves packets
 * between the tape and the owner's pins with NRZI, bit stuffing, a sync prefix, a CRC of
 * any width up to 32 and an end-of-packet, and recovers the clock on receive. esc_core
 * decodes SEND, LINE and GETL, routes the unit's tape accesses and pin writes, and turns
 * a failed CONFIG into a fault of the owner.
 *
 * Every input is its value during cycle t; registers change at edge E_t. The core
 * supplies the owner's logical input view and ownership, the COMPLETE commits that act
 * on the unit, the owner's LINE retirements, HALT completions and faults, and the tape
 * read data.
 *
 * Area: one 12-bit tick counter `el` serves every mode (bit timer in TX and RX, idle
 * counter in ARM, CRC bit index, CONFIG step, end-of-packet wait); a bit lasts P_int or
 * P_int + 1 ticks, so the fractional accumulator is one 8-bit adder; the claimed pins
 * are decoded from the configuration, not stored; a new W0 waits in the buffer until
 * the CONFIG completes, so the old claimed pins are still known then; the CRC width is
 * never computed (the start mask is a prefix OR of the polynomial, and the CRC field
 * ends at its lowest set bit). Power: configuration, command and end tick are
 * clock-gated banks, and every other register shares one gate that is closed while the
 * unit is idle (D-29).
 */
`default_nettype none

module esc_line (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,          // start, or a restart of the owner: reset (section 9)
    input  wire [1:0]  now,            // the slot (now[1:0]); the end tick e is kept in the core
    input  wire [7:0]  view,           // the owner's logical inputs (sync) during this cycle
    input  wire [7:0]  view_h,         // the same inputs sampled half a tick earlier
    input  wire [7:0]  owns,           // the owner's logical pins (section 5)
    // a COMPLETE commit acting on the unit at this edge; at most one is set
    input  wire        op_send,
    input  wire        op_off,
    input  wire        op_recv,
    input  wire        op_crc,
    input  wire        op_cfg,
    input  wire [1:0]  op_ctx,         // the committing context (a CONFIG may take ownership)
    input  wire [29:0] op_v,           // R[rs][29:0]
    input  wire        line_ret,       // the owner's LINE entry retires at this edge
    input  wire        halt_done,      // the owner's HALT completes at this edge
    input  wire        kill,           // the owner faults, or stop, at this edge: as OFF
    input  wire        pair,           // the owner's pair has an understudy: its cycle is the next one (9.1)
    input  wire        acc_q,          // ... and the port was booked for this cycle in the one before
    input  wire [31:0] rdata,          // tape data of the unit's read in the previous cycle
    // state during this cycle
    output reg         owned,
    output reg  [1:0]  owner,
    // For timing: (owned ? 1 << owner : 0), a second register written by the same
    // assignments, so the core's per-context selects start at a flop (formal: sel_def)
    (* keep *) output reg [3:0] sel,
    output reg         conf,
    output wire [7:0]  claimed,        // logical pins of the owner the unit claims
    output wire        engaged,
    output reg         cxl,            // the LINE entry of a SEND that an OFF cancelled is still
                                       //   queued: a SEND waits, or it would start that packet
    output wire        busy,
    output wire [31:0] status,
    input  wire [1:0]  aux_sel,        // GETM's read chain: 0x aux_in (the monitor's word),
    input  wire [31:0] aux_in,         //   2 the whole bit count, 3 the CRC register: one word
    output wire [45:0] raw_o,          // {count, CRC register}
    output wire [31:0] aux_o,          //   to the core's write-back mux for every GETM
    output wire        e_ld,           // e (the end tick, = now) is taken at this edge; the
                                       //   core keeps it beside now (32 bits fewer each way)
    output reg  [2:0]  mode,
    output wire        flt_owner,      // a CONFIG completing at this edge faults ADMIT/OWNER
    output wire        flt_config,     //   ... or ADMIT/CONFIG
    output wire        send_rd,        // a SEND with operand op_v reads stream word 0
    // a scheduled tape access in this cycle (the commit-cycle reads of SEND, CRC and
    // CONFIG use the committing instruction's address, R[rs][7:0])
    output wire        port_nx,        // booked for the next cycle (used for a pair only)
    output wire        port,
    output wire        port_we,
    output wire [7:0]  port_addr,
    output wire [31:0] port_wdata,
    // pin writes at this edge, after DRIVE retirement (logical pins of the owner)
    output reg  [7:0]  rel_m,          // oe <= 0
    output reg  [7:0]  drv_m,          // val <= drv_val, oe <= drv_oe
    output reg  [7:0]  drv_val,
    output reg         drv_oe
`ifdef FORMAL
    , output wire [11:0] f_el           // formal only: the tick counter (esc_core.sby, esc_ni_ind.sby)
`endif
`ifdef ESC_ISA_CHECK
    , output wire [45:0] f_aux          // verification only (esc_isa_check.v): {crc, count}
`endif
);
  localparam [2:0] IDLE = 3'd0, CFG = 3'd1, PEND = 3'd2, TX = 3'd3, ARM = 3'd4, RX = 3'd5,
                   CRCM = 3'd6;
  localparam [2:0] OK = 3'd0, VIOL = 3'd1, SE0 = 3'd2, STUFF = 3'd3, FULL = 3'd4,
                   NOSYNC = 3'd5, MISMATCH = 3'd6;

  // ------------------------------------------------------------------ state
  wire [28:0] w0;                          // configuration (gated banks): W0[31:24, 20:0],
  wire [31:0] w1;                          //   W1, W2[25:0], and with ext W3[28:0],
  wire [25:0] w2;                          //   W4[20:0] (the bits section 6.6 defines)
  wire [28:0] w3;
  wire [26:0] w4;
  wire [29:0] cmd;                         // SEND command, RECV/CRC/CONFIG operand
  reg  [31:0] buf_q;                       // stream word
  reg  [31:0] nxt_q;                       // ext transmit: the next stream word;
                                           // receive: the word waiting for its write
  reg  [7:0]  wa_q;                        // receive: that word's index in the buffer
  reg         ld;                          // the unit read the tape in the previous cycle
  reg         ldn;                         // ... into the next-word buffer
  reg  [31:0] crc;                         // 32 bits, the polynomial left-aligned
  reg  [2:0]  job, cause;
  reg  [13:0] count;                       // 14 bits (8,192 = a full long buffer)
  reg  [11:0] el;                          // tick counter (see header)
`ifdef FORMAL
  assign f_el = el;
`endif
  reg  [8:0]  acc;                         // alpha + P_frac of the current bit; [8] = carry
  reg         xtick;                         // the current bit is P_int + 1 long: one more tick
  reg  [3:0]  rn;                          // stuffing run; idle bit times in ARM
  reg         rb;                          // the run's bit (any = 1)
  reg  [8:0]  kc;                          // TX: monitored bits; RX: ticks since t0 (to 255)
  reg  [12:0] pos;                         // TX: bit within the segment
  reg  [2:0]  cel;                         // TX: cell of the symbol in progress
  reg  [1:0]  sk;                          // TX: that symbol: 0 a line bit, 1 SE0, 2 L = 1
  reg  [2:0]  seg;                         // TX: 0 prefix, 1 header, 2 data, 3 CRC, 4 EOP
  reg         lv;                          // TX: line level L; RX: NRZI reference
  reg         xp;                          // RX: x during the previous cycle
  reg  [1:0]  pair_prev, pair_old;         // four-tick RX: the last two raw pin pairs
  reg         req;                         // TX read or RX write waiting for an owner cycle
  reg         reqn;                        // ... a TX read for the next-word buffer (ext)
  reg         fin;                         // RX: ended; a last word waits for its write
  reg         prt;                         // RX, ended: a part word waits in buf_q behind the
                                           //   word in nxt_q, and is written after it
  reg         eopw;                        // RX: waiting for the end of SE0
  reg         hunt, dec, stor;             // RX: in sync hunt; decoded a bit; storing
  reg         nkp, pb;                     // RX: n in the previous cycle; the last bit
  reg  [1:0]  noted;                       // RX: 0 OK, 1 STUFF, 2 FULL
  reg         mon, abt;                    // TX: monitor armed for this bit; mismatch seen

  // ------------------------------------------------------------------ configuration
  wire [2:0]  c_d = w0[2:0], c_n = w0[5:3], c_r = w0[8:6];
  wire        c_diff = w0[9], c_nrzi = w0[10], c_lsb = w0[11];
  wire [2:0]  c_stf = w0[14:12];                        // stuffing run length N
  wire        c_any = w0[15];
  wire [1:0]  c_eop = w0[17:16];
  wire        c_idrv = w0[18], c_skip = w0[19], c_txp = w0[20];
  wire [7:0]  c_pre = w0[28:21];
  wire [11:0] c_P = w1[11:0];
  wire [7:0]  c_F = w1[19:12];
  wire [11:0] c_S = w1[31:20];
  wire        c_init = w2[16], c_inv = w2[17], c_hdr = w2[18], c_fall = w2[19],
              c_abort = w2[20];
  wire [3:0]  c_imin = w2[24:21];
  // Extended configuration (ext); without it, one cell per symbol and NRZ patterns
  wire        c_ext   = w2[25];
  wire [2:0]  c_cells = c_ext ? w3[2:0] : 3'd0;         // cells per symbol, minus one
  wire [7:0]  c_p0    = c_ext ? w3[10:3] : 8'h00;       // cell levels of a line bit 0
  wire [7:0]  c_p1    = c_ext ? w3[18:11] : 8'h01;      //   ... and of a line bit 1
  wire        c_clk   = c_ext & w3[19];                 // n carries the clock pattern
  wire [7:0]  c_pc    = w3[27:20];
  wire        c_cidle = w3[28];                         // n while idle, with clk
  wire [31:0] c_poly  = c_ext ? {w4[15:0], w2[15:0]} : {w2[15:0], 16'd0};
  wire [2:0]  c_prep  = c_ext ? w4[18:16] : 3'd0;       // the prefix goes prep + 1 times
  wire        c_eopl  = c_ext & w4[19];                 // EOP symbols are L = 1, no J
  wire        c_ilow  = c_ext & w4[20];                 // the idle state is L = 0
  // Receive strobe source (0 bit timer, 1 cell decoder, 2 external clock on n,
  // 3 bit timer with an additional four-tick NRZI configuration),
  // polarity (cells: bit = level after the mid-bit edge, inverted; clock: falling edge),
  // both-edge sampling of the receive line, long receive (limit in 32-byte units)
  wire [1:0]  c_rxs   = c_ext ? w4[22:21] : 2'd0;
  wire        c_rxpol = c_ext & w4[23];
  wire        c_both  = c_ext & w4[24];   // with the cell decoder: el, P and S in half ticks
  wire        c_long  = c_ext & w4[25];
  // A transmit's boundaries after its first follow the edges of n (an input: no diff),
  // rising, or falling with rxpol
  wire        c_txs   = c_ext & w4[26] & ~c_diff;

  function [7:0] dec8(input [2:0] i);
    dec8 = 8'd1 << i;
  endfunction
  // M = -(poly & -poly) mod 2^32: bit i is set iff poly has a set bit at or below i
  function [31:0] pfx(input [31:0] p);
    integer i;
    begin
      pfx[0] = p[0];
      for (i = 1; i < 32; i = i + 1) pfx[i] = pfx[i-1] | p[i];
    end
  endfunction
  function [15:0] rev16(input [15:0] x);
    integer i;
    for (i = 0; i < 16; i = i + 1) rev16[i] = x[15-i];
  endfunction
  // levels dl on d and, with diff, nl on n
  function [7:0] pins2(input [2:0] d, input [2:0] n, input diff, input dl, input nl);
    pins2 = (dl ? dec8(d) : 8'd0) | ((diff & nl) ? dec8(n) : 8'd0);
  endfunction

  wire [31:0] m_c = pfx(c_poly);
  wire [31:0] lsbm = m_c & ~{m_c[30:0], 1'b0};          // the polynomial's lowest set bit
  wire [31:0] crc_start = c_init ? m_c : 32'd0;
  // the CRC in transmission order (CRC wire flag): bit 16 + i = bit 31 - i, for i below the
  // width and below 16 (where the 16-bit status field shows it)
  // (functions take every input as an argument: a simulator re-evaluates a continuous
  // assignment only when an argument changes)
  function [31:0] xf(input [15:0] c, input inv, input [15:0] m);    // c, m: bits 31:16
    xf = {rev16(inv ? ~c : c) & rev16(m), 16'd0};
  endfunction
  function [31:0] crc_nx(input [31:0] c, input b, input [31:0] poly);
    crc_nx = {c[30:0], 1'b0} ^ ((c[31] ^ b) ? poly : 32'd0);
  endfunction

  assign claimed = (conf & c_txp) ? (dec8(c_d) | (c_diff ? dec8(c_n) : 8'd0)) : 8'd0;
  assign engaged = (mode == CFG) | (mode == PEND) | (mode == TX) | (mode == RX)
                 | (mode == CRCM);
  assign busy    = (mode != IDLE);
  assign status  = {busy, job, cause, count[8:0], crc[31:16]};
  // A long receive counts to 8,192 bits and CRC-32 needs all 32 bits; the status word
  // has room for neither, so the owner reads them whole with GETM 3 and 4
  assign raw_o = {count, crc};
  assign aux_o = !aux_sel[1] ? aux_in : aux_sel[0] ? crc : {18'd0, count};

  wire own_k   = owned & (now[1:0] == owner - 2'd1);     // the owner's commit cycles
  wire own_cyc = pair ? acc_q : own_k;                   // ... or its understudy's, one later
  wire x   = c_diff ? view[c_d] : view[c_r];             // line level
  wire se0 = c_diff & ~view[c_d] & ~view[c_n];
  wire anyop = op_send | op_off | op_recv | op_crc | op_cfg;
  wire step  = ~start & ~kill & ~anyop;                  // mode handlers run at this edge

  wire [11:0] el_inc = el + 12'd1;
  // With txs the peer's edge, seen in cycle s (n against the cycle before, nt), makes E_(s+1) a
  // boundary: registered, so that the pin writes are known a cycle ahead as with the timer
  reg         nt, txk;
  wire        tk_n  = (mode == TX) & c_txs & (c_rxpol ? (nt & ~view[c_n]) : (~nt & view[c_n]));
  wire tb_hit = (c_txs & (mode == TX)) ? txk
              : ((el == c_P) & ~acc[8]) | xtick;           // the next timed boundary is now
  wire [8:0]  acc_go = {1'b0, c_F};                      // a bit starting with alpha = 0
  wire [8:0]  acc_nx = {1'b0, acc[7:0]} + {1'b0, c_F};   // ... after a timed boundary

  // stuffing (shared by TX and RX)
  wire due = (c_stf != 3'd0) & (rn >= {1'b0, c_stf});
  wire sb  = c_any & ~rb;                                // the stuff bit
  function [4:0] push(input [3:0] r, input bit_r, input b, input any);   // {run, bit}
    if (any) push = (r != 4'd0 && b == bit_r) ? {r + 4'd1, bit_r} : {4'd1, b};
    else       push = b ? {r + 4'd1, 1'b0} : {4'd0, 1'b0};
  endfunction

  // stream bit of the buffer (TX data, CRC job); a word read in the previous cycle is
  // used straight from the tape, and then always from its bit 0 in stream order
  wire [4:0] sidx = ((mode == CRCM) ? el[4:0] : pos[4:0]) ^ {5{~c_lsb}};
  // (not a load of the next-word buffer, which fills nxt_q, not buf_q)
  wire sbit = (ld & ~ldn) ? (c_lsb ? rdata[0] : rdata[31]) : buf_q[sidx];

  // ------------------------------------------------------------------ CONFIG
  wire        cfg_on   = (mode == CFG);
  // cycles c+4 and c+8, and with the new W2's ext (written at el = 8) c+12 and c+16;
  // done at E_(c+9), or E_(c+17) with ext
  wire        cfg_rd   = cfg_on & ((el == 12'd3) | (el == 12'd7)
                                   | (w2[25] & ((el == 12'd11) | (el == 12'd15))));
  wire        cfg_x    = cfg_on & (el == 12'd16);                    // an ext CONFIG's last edge
  wire        cfg_done = cfg_on & (((el == 12'd8) & ~rdata[25]) | (el == 12'd16));
  wire [2:0]  n_d = buf_q[2:0], n_n = buf_q[5:3];
  wire        n_diff = buf_q[9], n_tx = buf_q[20];
  wire [7:0]  n_cl = n_tx ? (dec8(n_d) | (n_diff ? dec8(n_n) : 8'd0)) : 8'd0;
`ifdef FORMAL
  // the definition, which the registered terms below must reproduce (cfg_pre)
  wire        n_valid = (cfg_x & (w3[2:0] != 3'd0)) ? (w1[11:0] >= 12'd2)
                      : (w1[11:0] >= 12'd8) & (w1[31:20] >= 12'd4) & (w1[31:20] < w1[11:0]);
`endif
  // For timing, the fault terms are registered at the edge before they are used.
  // Every input is final by then: W0's fields (buf_q) from el 1 of the CONFIG (registered from el 2); owns all
  // CONFIG long (the owner is fixed at its start and pin ownership is static in a run, the
  // LI rule `owns_cfg`); w1 from el 5 and w3 from el 13, against completion at el 8 or 16.
  // So the registered terms equal the definitions at every completing edge (formal:
  // cfg_pre) and the faults are the same cycle for cycle, with the ownership mux and the
  // pin compare off the paths from completion to fault, release and kill.
  wire        own_bad = n_tx & (~owns[n_d] | (n_diff & (~owns[n_n] | (n_d == n_n))));
  wire        v_norm  = (w1[11:0] >= 12'd8) & (w1[31:20] >= 12'd4) & (w1[31:20] < w1[11:0]);
  // full speed's own settings: diff, nrzi, two cells of two ticks, no clock pattern
  wire        n_fs    = cfg_x & (rdata[22:21] == 2'd3);
  wire        v_fs    = n_diff & buf_q[10] & (w1 == 32'h0020_0002) & (w3[2:0] == 3'd1) & ~w3[19];
  reg         own_bad_q, v_norm_q, v_ext_q, v_fs_q, w3x_q;
  wire        n_valid_p = (cfg_x & w3x_q) ? v_ext_q : v_norm_q;
  assign flt_owner  = cfg_done & own_bad_q;
  assign flt_config = cfg_done & ~flt_owner & ~(n_valid_p & (~n_fs | v_fs_q));
  wire [31:0] n_m    = pfx(cfg_x ? {rdata[15:0], w2[15:0]} : {rdata[15:0], 16'd0});
  wire        n_init = cfg_x ? w2[16] : rdata[16];
  // the new configuration's idle levels: d = L (0 with ilow), n = not L, or cidle with clk
  wire        n_idl  = ~(cfg_x & rdata[20]);
  wire        n_idn  = (cfg_x & w3[19]) ? w3[28] : ~n_idl;

  // ------------------------------------------------------------------ CRC job
  wire        crc_on   = (mode == CRCM);
  wire [7:0]  nbits    = cmd[15:8];
  wire        crc_last = crc_on & (el_inc[7:0] == nbits);
  wire        crc_rd   = crc_on & (el[4:0] == 5'd31) & (el_inc[7:0] < nbits);
  wire [31:0] crc_b    = crc_nx(crc, sbit, c_poly);
  wire [15:0] crc_xw   = crc_on ? crc_b[31:16] : crc_start[31:16];
  wire [31:0] crc_w    = xf(crc_xw, c_inv, m_c[31:16]);                // wire-flag result

  // ------------------------------------------------------------------ transmit
  wire        tx_start = (mode == PEND) & line_ret;
  // A symbol lasts cells timed boundaries; a symbol boundary starts the next one
  wire        lastc    = (cel == c_cells);
  wire        tx_bnd   = tx_start | ((mode == TX) & tb_hit & lastc);
  wire        tx_cb    = (mode == TX) & tb_hit & ~lastc;     // the next cell of a symbol
  wire [12:0] nb       = {c_ext ? cmd[29:24] : 6'd0, cmd[14:8]};
  wire [5:0]  sen = {1'b1, c_diff & (c_eop != 2'd0), cmd[15] & m_c[31], nb != 13'd0, c_hdr,
                     c_pre != 8'd0};
  wire [1:0]  eopn = c_eop - {1'b0, c_eopl};            // the last EOP symbol's index
  // first enabled segment at or after a segment
  function [2:0] first_seg(input [2:0] from, input [5:0] en);
    integer si;
    begin
      first_seg = 3'd5;
      for (si = 4; si >= 0; si = si - 1)
        if (si[2:0] >= from && en[si]) first_seg = si[2:0];
    end
  endfunction
  // The line bit of a boundary starts from flip-flops. The packet bit, its
  // last-of-segment flag and its segment depend on seg, pos, the stream buffer and crc,
  // which change only at a boundary, at a SEND, and when a stream word loads, at least
  // three cycles before the next boundary (sec. 6.6: usable from u + 1 <= B + 5, and
  // P_int >= 8). So they are registered in every cycle (pb_q, sl_q, es_q), and in every
  // boundary cycle but the first they hold that cycle's values (asserted below). The first
  // boundary has seg = pos = 0 (set by the SEND) and uses direct values, which select
  // fixed bits only.
  wire [2:0]  es_c   = first_seg(seg, sen);              // registered as es_q
  wire [7:0]  fbyte  = (es_c == 3'd0) ? c_pre : cmd[23:16];
  wire        b_byte = fbyte[pos[2:0] ^ {3{~c_lsb}}];
  wire [31:0] crcx   = c_inv ? ~crc : crc;
  wire        b_crc  = crcx[~pos[4:0]];
  wire        pb_c   = (es_c[2:1] == 2'b00) ? b_byte : (es_c == 3'd2) ? sbit : b_crc;
  wire        sl_c   = (es_c == 3'd0) ? (pos[5:0] == {c_prep, 3'd7})
                     : (es_c == 3'd1) ? (pos[2:0] == 3'd7)
                     : (es_c == 3'd2) ? (pos + 13'd1 == nb)
                     : (es_c == 3'd3) ? lsbm[~pos[4:0]]
                     : (pos[1:0] == eopn);
  reg  [2:0]  es_q;
  reg         pb_q, sl_q;
  wire [2:0]  es0    = first_seg(3'd0, sen);             // the first boundary: seg = pos = 0
  wire        crcx0  = c_inv ? ~crc_start[31] : crc_start[31];   // first CRC bit
  wire        sb0    = ld ? (c_lsb ? rdata[0] : rdata[31]) : (c_lsb ? buf_q[0] : buf_q[31]);
  wire        pb0    = (es0 == 3'd0) ? (c_lsb ? c_pre[0] : c_pre[7])
                     : (es0 == 3'd1) ? (c_lsb ? cmd[16] : cmd[23])
                     : (es0 == 3'd2) ? sb0 : crcx0;
  wire        sl0    = (es0[2:1] == 2'b00) ? 1'b0
                     : (es0 == 3'd2) ? (nb == 13'd1)
                     : (es0 == 3'd3) ? lsbm[31]
                     : (eopn == 2'd0);
  wire [2:0]  eseg   = tx_start ? es0 : es_q;
  wire        pbit   = tx_start ? pb0 : pb_q;
  wire        s_last = tx_start ? sl0 : sl_q;
  wire        t_line = ~abt & (due | (eseg <= 3'd3));      // a line bit at this boundary
  wire        t_end  = abt | (~due & (eseg == 3'd5));
  wire        t_pkt  = ~due & (eseg <= 3'd3);                // ... and it is a packet bit
  wire        lb     = due ? sb : pbit;
  wire        lv_nx  = c_nrzi ? (lb ? lv : ~lv) : lb;
  wire [1:0]  k_s    = t_line ? 2'd0 : (c_eopl | (pos[1:0] == c_eop)) ? 2'd2 : 2'd1;  // its kind
  wire        tx_mon = (mode == TX) & mon & ~tb_hit & (el == c_S);
  wire        tx_rd  = (mode == TX) & req & own_cyc;

  // ------------------------------------------------------------------ receive
  wire        arm_on = (mode == ARM);
  wire        cel_rx = (c_rxs == 2'd1), clk_rx = (c_rxs == 2'd2);   // receive strobes
  // Full-speed USB (rxs 3): four ticks a bit, sent as two cells of two ticks. A CONFIG with any
  // other settings is invalid (n_fs below), so this mode's receive period and samples are fixed.
  wire        fast_rx = (c_rxs == 2'd3);
  wire [11:0] rx_P    = fast_rx ? 12'd4 : c_P;
  wire        rx_bnd  = fast_rx ? (el == 12'd4) : tb_hit;
  // An isolated SE0 or SE1 during a crossover is not a differential symbol.
  // Read the preceding sample with one tick of lookahead to distinguish it
  // from sustained SE0. The end of an established SE0 uses the current pins.
  wire [1:0]  pair_raw = {view[c_n], view[c_d]};
  wire        pair_glitch = ~^pair_prev & (pair_prev != pair_old) & (pair_prev != pair_raw);
  wire [1:0]  pair_rx = pair_glitch ? pair_old : pair_prev;
  wire        rx_x   = fast_rx ? pair_rx[0] : x;
  wire        rx_se0 = fast_rx ? (pair_rx == 2'd0) : se0;
  wire        idle_t = rx_x & ~rx_se0;
  wire        idle_ok = (c_imin == 4'd0) ? ((rn != 4'd0) | (el != 12'd1)) : (rn >= c_imin);
  // An external-clock receive starts at once (a clocked bus has no start bit; the
  // firmware arms at the frame's start, on its select); the others after idle, on x low
  wire        arm_go = arm_on & (clk_rx | (~rx_x & idle_ok));
  wire        rx_on  = (mode == RX);
  wire        rx_wr  = rx_on & req & own_cyc;
  wire        rx_go  = rx_on & ~fin;
  wire        rs     = (rx_x != xp) & (~c_fall | ~rx_x);       // a resync boundary
  // Cell decoder (rxs 1): el counts from the last accepted mid-bit edge (in half
  // ticks with both-edge sampling); an edge at or after the mask point S is the next mid-bit
  // edge and the bit is the level after it; earlier edges are cell boundaries. External
  // clock (rxs 2): an edge of n of the chosen polarity is the strobe. Both end a packet
  // after 1.5 bit times (P) with no strobe.
  wire        xh     = c_diff ? view_h[c_d] : view_h[c_r];     // half a tick earlier
  wire        e1     = c_both & (xh != xp);                    // an edge in the first half
  wire        e2     = c_both ? (x != xh) : (x != xp);         // ... in the second, or the only
  // (13 bits: el can be 4,095, from S at t0, or 4,094 with both, and el + 1 or + 2 must
  // not wrap)
  wire [12:0] t_edge = {1'b0, el} + ((e1 | ~c_both) ? 13'd1 : 13'd2);  // since the last mid-bit edge
  wire        c_acc  = cel_rx & (e1 | e2) & (t_edge >= {1'b0, c_S});
  wire        lvl    = e1 ? xh : x;                            // the level after the edge
  wire        k_ev   = clk_rx & (c_rxpol ? (nkp & ~view[c_n]) : (~nkp & view[c_n]));
  wire [12:0] sil    = {1'b0, c_P} + {2'b0, c_P[11:1]};       // 1.5 P, 13 bits (no wrap)
  // (or at el's saturation, 4,093: 1.5 P passes it when P > 2,728)
  wire        e_sil  = rx_go & ~eopw & (cel_rx | clk_rx) & ~(c_acc | k_ev) & dec
                     & (({1'b0, el} >= sil) | (el >= 12'hFFD));
  wire        rx_smp = rx_go & ~eopw & (cel_rx ? c_acc : clk_rx ? k_ev
                                        : (~(rs | rx_bnd) & (el == c_S)));
  wire        db     = cel_rx ? (lvl ^ c_rxpol) : c_nrzi ? (rx_x == lv) : rx_x;
  wire        s_dec  = rx_smp & ~rx_se0 & stor;                // steps 2.. run
  wire        s_viol = s_dec & due & (db != sb);
  wire        s_push = s_dec & ~s_viol;
  wire        s_store = s_dec & ~due & ~hunt;
  wire [13:0] cnt1   = count + 14'd1;
  wire [4:0]  lim    = cmd[12:8];
  wire        s_full = s_store & (c_long ? (cnt1 == {lim == 5'd0, lim, 8'd0})
                                         : (cnt1 == {5'd0, lim == 5'd0, lim, 3'b000}));
  wire        e_eop  = (rx_go & eopw & (~se0 | (el == 12'd255))) | e_sil;
  wire        f_viol = s_viol & ~c_diff;
  wire        f_full = s_full & ~c_diff;
  wire        bad_eop = fast_rx & (~x | view[c_n]);
  wire [2:0]  eop_cause = (hunt & ~dec) ? SE0 : hunt ? NOSYNC
                        : (noted == 2'd1) ? STUFF : (noted == 2'd2) ? FULL : bad_eop ? VIOL : OK;
  wire [13:0] eop_count = (hunt & ~dec) ? {6'd0, kc[7:0]} : hunt ? 14'd0 : count;
  wire        rx_fin = f_viol | f_full | e_eop;
  wire        rx_lastw = f_full | ((f_viol | (e_eop & ~hunt)) & (count[4:0] != 5'd0));
  // A word is handed over when it completes (or the packet ends with part of one): the
  // word with this edge's bit goes to nxt_q (unused while receiving) and its tape index to
  // wa_q, and buf_q starts the next word. The write in the owner's slot takes nxt_q, so a bit
  // that arrives first (the cell decoder and the external clock can strobe every 2 ticks)
  // lands in the next word. The next completed word needs 32 more bits, so it never meets an
  // unwritten one. The end can (D-80): a receive may end within three
  // ticks of a word's last bit, before the owner's slot writes it (rx_wt). Then the unit stays
  // in RX (fin) until that write, and a part word stays in buf_q (prt) and is handed over at
  // that write, to the next tape word, and written in the owner's next slot.
  wire        rx_wt  = req & ~rx_wr;                           // a word still waits after this cycle
  wire [4:0]  bidx   = count[4:0] ^ {5{~c_lsb}};
  wire [31:0] buf_b  = s_store ? ((buf_q & ~(32'd1 << bidx)) | ({31'd0, db} << bidx)) : buf_q;
  wire        rx_hand = step & rx_go & ((s_store & (cnt1[4:0] == 5'd0)) | (rx_fin & rx_lastw & ~rx_wt));
  wire        rx_part = step & rx_wr & prt;                    // the part word follows
  // the tape index of the word holding the last stored bit, (count - 1) / 32 after this edge
  wire [13:0] n_aft  = s_store ? cnt1 : count;
  wire [8:0]  rx_wi9 = n_aft[13:5] - {8'd0, n_aft[4:0] == 5'd0};
  wire        _unused_wi = &{1'b0, rx_wi9[8]};      // count <= 8192: the index is <= 255

  // ------------------------------------------------------------------ tape port
  assign port       = cfg_rd | crc_rd | tx_rd | rx_wr;
  assign port_we    = rx_wr;
  assign port_nx    = (cfg_on & ((el == 12'd2) | (el == 12'd6) | (w2[25] & ((el == 12'd10) | (el == 12'd14)))))
                    | (crc_on & (el[4:0] == 5'd30) & (el[7:0] + 8'd2 < nbits))
                    | (((mode == TX) | rx_on) & req & own_k);
  // CONFIG words 1..4 at el = 3, 7, 11, 15; a TX read: the word of pos, or with ext the one
  // after it (requested mid-word, while pos is still in the current word)
  wire [7:0] off    = cfg_on ? {6'd0, el[3:2]} + 8'd1 : crc_on ? {5'd0, el_inc[7:5]}
                    : (mode == TX) ? (pos[12:5] + {7'd0, c_ext}) : wa_q;
  assign port_addr  = cmd[7:0] + off;
  assign port_wdata = rx_on ? nxt_q : buf_q;
  wire rd_now = cfg_rd | crc_rd | tx_rd;
  assign send_rd = (op_v[14:8] != 7'd0) | (c_ext & (op_v[29:24] != 6'd0));
  wire rd_commit = op_cfg | (op_crc & (op_v[15:8] != 8'd0)) | (op_send & send_rd);

  // ------------------------------------------------------------------ banks
  wire tx_endev = step & tx_bnd & t_end;
  // The cell decoder and the four-tick bit timer can also receive with two cells.
  wire rx_none = op_recv & (c_cells != 3'd0) & ~(cel_rx & (c_cells == 3'd1)) & ~fast_rx;
  wire e_ev = (step & (cfg_done | crc_last | tx_endev | rx_fin))
            | (~start & ~kill & ((op_crc & (op_v[15:8] == 8'd0)) | rx_none));
  assign e_ld = e_ev;                    // (the core: e <= start ? 0 : now, enabled by start | e_ld)
  // W0 is a latch bank (D-40): the buffer holds still at the CONFIG's last edge, so it is
  // its own dq. A path from a latch starts when the latch opens, so the fields that reach the
  // receive and drive logic are flip-flops, written at the same edge: the low 12 (pins, diff,
  // NRZI, LSB first) and the TX pin claim c_txp, w0[20] (claimed -> pins -> receiver -> nxt_q).
  esc_lreg #(16) g_w0 (.clk(clk), .rst_n(rst_n), .en(cfg_done), .d({buf_q[31:24], buf_q[19:12]}),
                       .dq({buf_q[31:24], buf_q[19:12]}), .q({w0[28:21], w0[19:12]}));
  esc_greg #(13) g_w0f (.clk(clk), .rst_n(rst_n), .en(cfg_done), .d({buf_q[20], buf_q[11:0]}), .q({w0[20], w0[11:0]}));
  esc_greg #(32) g_w1 (.clk(clk), .rst_n(rst_n), .en(cfg_on & ld & (el == 12'd4)),
                       .d(rdata), .q(w1));
  // W2 is written when it arrives (its ext decides whether W3 and W4 follow); the
  // unit is in CFG, so nothing uses the configuration until the CONFIG completes
  esc_greg #(26) g_w2 (.clk(clk), .rst_n(rst_n), .en(cfg_on & ld & (el == 12'd8)),
                       .d(rdata[25:0]), .q(w2));
  esc_greg #(29) g_w3 (.clk(clk), .rst_n(rst_n), .en(cfg_on & ld & (el == 12'd12)),
                       .d(rdata[28:0]), .q(w3));
  esc_greg #(27) g_w4 (.clk(clk), .rst_n(rst_n), .en(cfg_x), .d(rdata[26:0]), .q(w4));
  esc_greg #(30) g_cmd (.clk(clk), .rst_n(rst_n),
                        .en(op_send | op_recv | op_crc | op_cfg), .d(op_v), .q(cmd));

  // ------------------------------------------------------------------ pin writes
  // A transmit write is decided in the cycle before its edge and registered (dq_*),
  // so the pins are a few gates from flip-flops. Everything it depends on is known a cycle
  // ahead: the next timed boundary from el, acc and ext (a cell lasts at least 2 ticks, so
  // a boundary never follows a boundary); at a cell boundary the symbol's level, kind and
  // cell, which change only at symbol boundaries; at a symbol boundary the packet bit,
  // segment and last flag (pb_c, es_c, sl_c, registered as pb_q, es_q, sl_q), the stuffing
  // run and the line level, which change only at boundaries, and the monitor's mismatch,
  // seen at the latest in the cycle before. Asserted equal to the definitions (below).
  // the levels of cell c of a symbol: a line bit L shows its pattern's bit c on d; with
  // diff n shows not d, or with clk the clock pattern's bit c
  function [1:0] levels(input [1:0] k, input l, input [2:0] c,
                        input [7:0] p0, input [7:0] p1, input ck, input [7:0] pc);
    reg dl;
    begin
      dl = (k == 2'd0) ? (l ? p1[c] : p0[c]) : (k == 2'd2);
      levels = {dl, (k == 2'd1) ? 1'b0 : ck ? pc[c] : ~dl};
    end
  endfunction
  // (an op holds el and ext, so a boundary due under one comes in the cycle after)
  wire       tb_n   = (mode == TX) & (anyop ? tb_hit : c_txs ? tk_n : ~tb_hit
                    & (((el_inc == c_P) & ~acc[8]) | ((el == c_P) & acc[8])));
  wire       abt_n  = abt | (tx_mon & (view[c_r] != lv));
  wire       lb_n   = due ? sb : pb_c;
  wire       lvn    = c_nrzi ? (lb_n ? lv : ~lv) : lb_n;
  wire       tln    = ~abt_n & (due | (es_c <= 3'd3));
  wire       ten    = abt_n | (~due & (es_c == 3'd5));
  wire [1:0] kn     = tln ? 2'd0 : k_s;
  wire [1:0] lc_n   = levels(sk, lv, cel + 3'd1, c_p0, c_p1, c_clk, c_pc);   // the next cell
  wire [1:0] ls_n   = levels(kn, lvn, 3'd0, c_p0, c_p1, c_clk, c_pc);        // the next symbol
  wire [7:0] idle_v = pins2(c_d, c_n, c_diff, ~c_ilow, c_clk ? c_cidle : c_ilow) & claimed;
  wire       sym_n  = (cel == c_cells);
  wire [7:0] dq_vn  = (sym_n & ten) ? idle_v
                    : pins2(c_d, c_n, c_diff, sym_n ? ls_n[1] : lc_n[1], sym_n ? ls_n[0] : lc_n[0])
                      & claimed;
  wire       dq_on  = ~(sym_n & ten) | c_idrv;
  reg        dq_go, dq_oe;
  reg  [7:0] dq_val;
  // A packet's first boundary: its segment and its first bit when that is not a stream bit
  // are registered at the SEND (the configuration cannot change while the unit is engaged);
  // a first stream bit comes from the buffer, or from the tape in the cycle it arrives.
  wire [12:0] nb_v  = {c_ext ? op_v[29:24] : 6'd0, op_v[14:8]};
  wire [5:0]  sen_v = {1'b1, c_diff & (c_eop != 2'd0), op_v[15] & m_c[31], nb_v != 13'd0, c_hdr,
                       c_pre != 8'd0};
  wire [2:0]  es0_v = first_seg(3'd0, sen_v);
  wire        pbx_v = (es0_v == 3'd0) ? (c_lsb ? c_pre[0] : c_pre[7])
                    : (es0_v == 3'd1) ? (c_lsb ? op_v[16] : op_v[23]) : crcx0;
  reg  [2:0]  es0_q;
  reg         pbx_q;
  wire        b0    = (es0_q == 3'd2) ? sb0 : pbx_q;      // the first packet bit (L = it)
  wire [1:0]  k0    = (es0_q <= 3'd3) ? 2'd0 : c_eopl ? 2'd2 : 2'd1;
  wire [1:0]  l0    = levels(k0, b0, 3'd0, c_p0, c_p1, c_clk, c_pc);
  wire [7:0]  v0    = (es0_q == 3'd5) ? idle_v : pins2(c_d, c_n, c_diff, l0[1], l0[0]) & claimed;
  always @(*) begin
    rel_m = 8'd0; drv_m = 8'd0; drv_val = 8'd0; drv_oe = 1'b0;
    if (!start && !kill) begin
      if (op_off) rel_m = claimed;
      else if (!anyop && cfg_done) begin
        rel_m = claimed & ~n_cl;
        drv_m = n_cl; drv_val = pins2(n_d, n_n, n_diff, n_idl, n_idn) & n_cl; drv_oe = buf_q[18];
      end else if (!anyop && tx_start) begin
        drv_m = claimed; drv_val = v0; drv_oe = (es0_q != 3'd5) | c_idrv;
      end else if (!anyop && mode == TX && dq_go) begin
        drv_m = claimed; drv_val = dq_val; drv_oe = dq_oe;
      end
    end
  end
`ifdef ESC_LINE_CHECK
  // cycles from this one to the unit's next tape cycle: the owner's slot, or for a pair the one after a slot of
  // the lead's in which the access was booked
  wire [2:0] f_wait = pair ? (acc_q ? 3'd0 : {1'b0, owner - 2'd1 - now[1:0]} + 3'd1) : {1'b0, owner - 2'd1 - now[1:0]};
  always @(*) if (rst_n && pair && port) booked: assert (acc_q);
  always @(*) if (rst_n && acc_q && mode != IDLE) book_slot: assert (pair && (now[0] == owner[0]));
  // The registered values and the lemmas they need are proved by k-induction in
  // formal/esc_line.sby (esc_line_env.v), from the input rules esc_core proves (its
  // LI assertions); esc_core's proofs leave them out (D-44).
  // the definitions the registered writes replace (section 6.6)
  wire [2:0] f_cn  = tx_cb ? cel + 3'd1 : 3'd0;
  wire       f_bl  = tx_cb ? lv : lv_nx;
  wire [1:0] f_ks  = tx_cb ? sk : k_s;
  wire [1:0] f_lv  = levels(f_ks, f_bl, f_cn, c_p0, c_p1, c_clk, c_pc);
  wire [7:0] f_val = (tx_bnd & t_end) ? idle_v : pins2(c_d, c_n, c_diff, f_lv[1], f_lv[0]) & claimed;
  wire       f_oe  = ~(tx_bnd & t_end) | c_idrv;
  always @(*) if (rst_n && !start && !kill && !anyop) begin
    assert (((mode == TX) & dq_go) == ((mode == TX) & tb_hit));
    if ((tx_bnd || tx_cb) && claimed != 8'd0) assert (drv_val == f_val && drv_oe == f_oe);
  end
`endif

  // ------------------------------------------------------------------ registers
  // Idle with nothing arriving, no register below can change, so they share one clock
  // gate (D-29: a bank that is not written does not see the clock).
  wire lu_en = busy | anyop | start | kill | ld;
  wire lclk, lge;
  wire lu_hold = ~lge;
  esc_cg cg_lu (.clk(clk), .en(lu_en), .gclk(lclk), .ge(lge));
  // A cancelled SEND leaves its LINE entry in the owner's FIFO (section 6.6, OFF). Nothing in
  // the entry says which packet it was for, so the next SEND waits until it has retired. There
  // is at most one (a SEND waits while the unit is engaged, and while cxl). A fault or a stop
  // of the owner flushes the FIFO. The entry can retire while the unit idles, so this flop is
  // outside the unit's clock gate.
  always @(posedge clk or negedge rst_n)
    if (!rst_n)                        cxl <= 1'b0;
    else if (start | kill | line_ret)  cxl <= 1'b0;
    else if (op_off & (mode == PEND))  cxl <= 1'b1;

  // The peer's clock for a transmit (tk_n above). An op in the same cycle holds a due boundary, as it
  // holds el; only OFF can meet a transmit, and it ends it.
  always @(posedge lclk or negedge rst_n)
    if (!rst_n)        begin nt <= 1'b0; txk <= 1'b0; end
    else if (!lu_hold) begin nt <= view[c_n]; txk <= (anyop & txk) | tk_n; end

  // The next stream word loads outside the start/kill/op priority below, from
  // flip-flops only (mode, ld, ldn): a start never finds the unit in PEND or TX (a stop
  // kills it first), and a word loaded at a kill or OFF is never read, since the next
  // packet's prefetch refills nxt_q before its first word ends.
  wire nx_we = (mode == PEND || mode == TX) & ld & ldn;
  always @(posedge lclk or negedge rst_n) begin
    if (!rst_n)                  nxt_q <= 32'd0;
    else if (!lu_hold && nx_we)  nxt_q <= rdata;
    else if (!lu_hold && rx_hand) nxt_q <= buf_b;
    else if (!lu_hold && rx_part) nxt_q <= buf_q;
  end
  always @(posedge lclk or negedge rst_n)
    if (!rst_n)        {own_bad_q, v_norm_q, v_ext_q, v_fs_q, w3x_q} <= 5'd0;
    else if (!lu_hold) {own_bad_q, v_norm_q, v_ext_q, v_fs_q, w3x_q} <=
                         {own_bad, v_norm, w1[11:0] >= 12'd2, v_fs, w3[2:0] != 3'd0};
  always @(posedge lclk or negedge rst_n) begin
    if (!rst_n) begin
      owned <= 1'b0; owner <= 2'd0; sel <= 4'd0; conf <= 1'b0; mode <= IDLE;
      buf_q <= 32'd0; ld <= 1'b0; ldn <= 1'b0; crc <= 32'd0;
      job <= 3'd0; cause <= 3'd0; count <= 14'd0;
      el <= 12'd0; acc <= 9'd0; xtick <= 1'b0; rn <= 4'd0; rb <= 1'b0; kc <= 9'd0;
      pos <= 13'd0; cel <= 3'd0; sk <= 2'd0; seg <= 3'd0; lv <= 1'b1; xp <= 1'b1;
      req <= 1'b0; reqn <= 1'b0; fin <= 1'b0; prt <= 1'b0;
      eopw <= 1'b0; hunt <= 1'b0; dec <= 1'b0; stor <= 1'b0; noted <= 2'd0;
      nkp <= 1'b0; pb <= 1'b0; wa_q <= 8'd0;
      pair_prev <= 2'd0; pair_old <= 2'd0;
      mon <= 1'b0; abt <= 1'b0; es_q <= 3'd5; pb_q <= 1'b0; sl_q <= 1'b0;
      dq_go <= 1'b0; dq_oe <= 1'b0; dq_val <= 8'd0; es0_q <= 3'd5; pbx_q <= 1'b0;
    end else if (lu_hold) begin
    end else if (start) begin
      owned <= 1'b0; owner <= 2'd0; sel <= 4'd0; conf <= 1'b0; mode <= IDLE; ld <= 1'b0; ldn <= 1'b0;
      req <= 1'b0; reqn <= 1'b0; fin <= 1'b0; crc <= 32'd0; job <= 3'd0; cause <= 3'd0;
      count <= 14'd0;
    end else if (kill) begin                             // as OFF; fault and stop release pins
      mode <= IDLE; req <= 1'b0; reqn <= 1'b0; fin <= 1'b0; conf <= 1'b0; ld <= 1'b0;
      ldn <= 1'b0;
    end else begin
      es_q <= es_c; pb_q <= pb_c; sl_q <= sl_c;
      dq_go <= tb_n; dq_val <= dq_vn; dq_oe <= dq_on;
      if (op_send) begin es0_q <= es0_v; pbx_q <= pbx_v; end
      ld <= rd_now | rd_commit;
      ldn <= tx_rd & reqn;
      if (halt_done && arm_on) mode <= IDLE;
      if (fast_rx && (op_recv || arm_on || rx_on)) begin
        pair_prev <= pair_raw;
        pair_old <= op_recv ? pair_raw : pair_prev;
      end
      if (op_send) begin
        mode <= PEND; seg <= 3'd0; pos <= 13'd0; rn <= 4'd0; rb <= 1'b0; lv <= 1'b1;
        kc <= 9'd0; abt <= 1'b0; mon <= 1'b0; req <= 1'b0; reqn <= 1'b0; fin <= 1'b0;
        eopw <= 1'b0; cel <= 3'd0;
      end
      if (op_off) begin
        mode <= IDLE; conf <= 1'b0; req <= 1'b0; fin <= 1'b0; eopw <= 1'b0;
      end
      if (op_recv && !rx_none) begin
        mode <= ARM; el <= 12'd1; rn <= 4'd0;
      end
      if (rx_none) begin
        mode <= IDLE; job <= 3'd1; cause <= VIOL; count <= 14'd0;
      end
      if (op_crc) begin
        job <= 3'd2; cause <= OK; count <= 14'd0; el <= 12'd0;
        if (op_v[15:8] == 8'd0) begin
          mode <= IDLE; crc <= op_v[16] ? crc_w : crc_start;
        end else begin
          mode <= CRCM; crc <= crc_start;
        end
      end
      if (op_cfg) begin
        if (!owned) begin owned <= 1'b1; owner <= op_ctx; sel <= 4'd1 << op_ctx; end
        mode <= CFG; job <= 3'd3; cause <= OK; count <= 14'd0; el <= 12'd0;
      end
      if (!anyop) begin
        // ---------------------------------------------------------- CONFIG
        if (cfg_on) begin
          el <= el_inc;
          if (ld && el == 12'd0) buf_q <= rdata;         // W0 waits in the buffer
          if (cfg_done) begin
            conf <= 1'b1; mode <= IDLE; cause <= OK; count <= 14'd0;
            crc <= n_init ? n_m : 32'd0;
          end
        end
        // ---------------------------------------------------------- CRC job
        if (crc_on) begin
          el <= el_inc;
          if (ld) buf_q <= rdata;
          crc <= crc_b;
          if (crc_last) begin
            mode <= IDLE; count <= {6'd0, nbits};
            if (cmd[16]) crc <= crc_w;
          end
        end
        // ---------------------------------------------------------- PEND, TX
        if ((mode == PEND || mode == TX) && ld && !ldn) buf_q <= rdata;
        if (tx_start) begin
          mode <= TX; job <= 3'd4; cause <= OK; count <= 14'd0; crc <= crc_start;
        end
        if (tx_cb) begin                                 // the next cell
          el <= 12'd1; xtick <= 1'b0; acc <= acc_nx;
          cel <= cel + 3'd1;
        end
        if (tx_bnd) begin
          el <= 12'd1; xtick <= 1'b0;
          acc <= tx_start ? acc_go : acc_nx;
          cel <= 3'd0; sk <= k_s;
          if (t_end) begin
            mode <= IDLE; req <= 1'b0; reqn <= 1'b0; mon <= 1'b0;
            if (abt) begin cause <= MISMATCH; count <= {5'd0, kc}; end
            else begin cause <= OK; count <= 14'd0; end
          end else if (t_line) begin
            {rn, rb} <= push(rn, rb, lb, c_any);
            lv <= lv_nx;
            mon <= c_abort & ~c_diff & (c_cells == 3'd0) & ~c_txs;
            if (t_pkt) begin
              if (s_last) begin seg <= eseg + 3'd1; pos <= 13'd0; end
              else pos <= pos + 13'd1;
              if (eseg == 3'd2) begin
                crc <= crc_nx(tx_start ? crc_start : crc, pbit, c_poly);
                if (!c_ext && pos[4:0] == 5'd31 && !s_last) req <= 1'b1;
                // ext: the next word is fetched mid-word, and used from bit 0 on
                // (14 bits: for nb of 8,176 or more, pos + 17 reaches 8,192)
                if (c_ext && pos[4:0] == 5'd15 && {1'b0, pos} + 14'd17 < {1'b0, nb}) begin
                  req <= 1'b1; reqn <= 1'b1;
                end
                if (c_ext && pos[4:0] == 5'd31 && !s_last) buf_q <= nxt_q;
              end
            end
          end else begin                                 // EOP symbol
            if (s_last) begin seg <= eseg + 3'd1; pos <= 13'd0; end
            else pos <= pos + 13'd1;
          end
        end else if (mode == TX && !tx_cb) begin
          el <= el_inc;
          xtick <= (el == c_P) & acc[8] & ~c_txs;
        end
        if (tx_mon) begin
          mon <= 1'b0;
          if (view[c_r] != lv) abt <= 1'b1;
          // (saturating: the count is min(k, 511), sec. 6.6; D-85)
          else if (kc != 9'h1FF) kc <= kc + 9'd1;
        end
        if (tx_rd) begin req <= 1'b0; reqn <= 1'b0; end
        // ---------------------------------------------------------- ARM
        if (arm_on && !halt_done) begin
          if (arm_go) begin
            mode <= RX; job <= 3'd1; cause <= OK; count <= 14'd0; crc <= crc_start;
            el <= cel_rx ? c_S : 12'd1; acc <= acc_go; xtick <= 1'b0; xp <= rx_x; lv <= 1'b1;
            nkp <= view[c_n]; pb <= 1'b0;
            rn <= 4'd0; rb <= 1'b0; hunt <= c_skip; dec <= 1'b0; stor <= 1'b1;
            noted <= 2'd0; eopw <= 1'b0; fin <= 1'b0; prt <= 1'b0; req <= 1'b0; buf_q <= 32'd0;
            kc <= 9'd1;
          end else if (idle_t) begin
            if (el == rx_P) begin el <= 12'd1; if (rn != 4'hF) rn <= rn + 4'd1; end
            else el <= el_inc;
          end else begin
            el <= 12'd1; rn <= 4'd0;
          end
        end
        // ---------------------------------------------------------- RX
        if (rx_wr) begin
          if (prt) begin                               // the part word, next
            prt <= 1'b0; wa_q <= wa_q + 8'd1;
          end else begin
            req <= 1'b0;                               // (buf_q was cleared at the handover)
            if (fin) begin mode <= IDLE; fin <= 1'b0; end
          end
        end
        if (rx_go) begin
          if (kc[7:0] != 8'hFF) kc <= kc + 9'd1;
          xp <= rx_x; nkp <= view[c_n];
          if (eopw) begin
            el <= el_inc;
          end else if (cel_rx | clk_rx) begin
            if (c_acc) el <= (e1 | ~c_both) ? {11'd0, e1} : 12'd0;
            else if (k_ev) el <= 12'd0;
            else if (el < 12'hFFD) el <= el + ((cel_rx & c_both) ? 12'd2 : 12'd1);
          end else if (rs | rx_bnd) begin
            el <= 12'd1; xtick <= 1'b0;
            acc <= rs ? acc_go : acc_nx;
          end else begin
            el <= el_inc;
            xtick <= (el == rx_P) & acc[8];
          end
          if (rx_smp && rx_se0) begin eopw <= 1'b1; el <= 12'd1; end
          if (s_dec) begin
            dec <= 1'b1;
            if (c_nrzi) lv <= rx_x;
          end
          if (s_viol && c_diff) begin noted <= 2'd1; stor <= 1'b0; end
          if (s_push) {rn, rb} <= push(rn, rb, db, c_any);
          if (s_push && !due && hunt && db && (!cel_rx || pb)) hunt <= 1'b0;
          if (s_dec) pb <= db;
          if (s_store) begin
            buf_q[bidx] <= db;
            if (!c_hdr || count[13:3] != 11'd0) crc <= crc_nx(crc, db, c_poly);
            count <= cnt1;
            if (cnt1[4:0] == 5'd0) req <= 1'b1;
            if (s_full && c_diff) begin noted <= 2'd2; stor <= 1'b0; end
          end
          if (rx_fin) begin
            eopw <= 1'b0;
            if (f_viol)      begin cause <= VIOL; count <= count; end
            else if (f_full) begin cause <= FULL; count <= cnt1; end
            else             begin cause <= eop_cause; count <= eop_count; end
            // the last word, or a word still waiting, then a part word after it
            if (rx_lastw | rx_wt) begin req <= 1'b1; fin <= 1'b1; prt <= rx_lastw & rx_wt; end
            else mode <= IDLE;
          end
          if (rx_hand) begin buf_q <= 32'd0; wa_q <= rx_wi9[7:0]; end
        end
      end
    end
  end
`ifdef ESC_LINE_CHECK
  // A transmit boundary other than the first uses registered values equal to the
  // values of its own cycle (the timing argument above).
  always @(*) if (rst_n && mode == TX && tb_hit && lastc && !kill && !start && !anyop)
    assert (es_q == es_c && pb_q == pb_c && sl_q == sl_c);
  // The transmit timer, as lemmas for the registered writes: a valid configuration has
  // P >= 2 (n_valid); a cell runs el = 1..P, and one tick more (ext) when it carries.
  always @(*) if (rst_n && (conf || mode != IDLE)) assert (owned);
  // view_h's two registers in the core are clocked only while the unit has an owner (docs/15), so
  // they are fresh from the second edge on; a configuration in force, which every read of them needs, is older
  reg [1:0] f_ownq;
  always @(posedge clk or negedge rst_n) if (!rst_n) f_ownq <= 2'd0; else f_ownq <= {f_ownq[0], owned};
  always @(*) if (rst_n) begin
    if (conf || mode == ARM || mode == RX) fresh_h: assert (f_ownq == 2'b11);
    if (mode == CFG && el >= 12'd2) fresh_cfg: assert (f_ownq == 2'b11);
  end
  always @(*) if (rst_n && conf && mode != CFG)
    assert ((c_cells != 3'd0) ? (c_P >= 12'd2) : (c_P >= 12'd8 && c_S >= 12'd4 && c_S < c_P));
  always @(*) if (rst_n && conf && mode != CFG && fast_rx)
    assert (c_diff && c_nrzi && w1 == 32'h0020_0002 && c_cells == 3'd1 && !c_clk);
  // a word read for the stream (not the next-word buffer) arrives while its bit 0 is next
  always @(*) if (rst_n && mode == TX && ld && !ldn) assert (pos[4:0] == 5'd0);
  // (a read without ext, requested at a boundary, is served at the owner's next commit
  // cycle, within 4 cycles, so before the next boundary: P >= 8 without cells)
  always @(*) if (rst_n && mode == TX && req && !reqn)
    assert (!c_ext && es_c == 3'd2 && pos[4:0] == 5'd0
            && {1'b0, el} + {10'd0, f_wait} <= (pair ? 13'd5 : 13'd4));
  always @(*) if (rst_n && (mode == PEND || mode == TX || mode == ARM || mode == RX)) assert (conf);
  // (el is 12 bits: with P = 4095 the extra tick has el = 0)
  always @(*) if (rst_n && mode == TX)
    if (!c_txs) assert (xtick ? (el == c_P + 12'd1 && acc[8]) : (el >= 12'd1 && el <= c_P));
    else        assert (!xtick);
  // ... and for the first boundary: until it, a packet keeps the state its SEND set, and
  // the segment and bit registered at the SEND equal their definitions on that state.
  always @(*) if (rst_n && mode == PEND) begin
    assert (seg == 3'd0 && pos == 13'd0 && rn == 4'd0 && !rb && lv && cel == 3'd0 && !abt
            && !req && !reqn);
    assert (es0_q == es0);
    if (es0_q != 3'd2) assert (pbx_q == pb0);
  end
  // T1: every timed transmit boundary falls on the tick section 6.6 gives it, and on
  // no other. A reference model that knows only the specification: the job's first boundary
  // is the edge its LINE entry retires at (tx_start, tick d) with alpha = 0, and a boundary B
  // with alpha is followed by B + P_int + carry, carry = (alpha + P_frac >= 256), with alpha
  // (alpha + P_frac) mod 256. It counts ticks itself and keeps the next boundary as a tick,
  // where the unit counts el up from 1 and carries in acc and ext. A transmit job runs only
  // during a run (a stop kills it), so one cycle is one tick. With the registered pin writes
  // (dq_go == tb_hit, above), every pin write of a packet is at E_(B_k), as section 6.6 says.
  reg  [31:0] f_t, f_nb;              // the tick count; the next boundary's tick
  reg  [7:0]  f_al;                   // the next boundary's alpha
  reg         f_on;                   // a transmit job the model follows
  wire [8:0]  f_sum = {1'b0, f_al} + {1'b0, c_F};
  // With txs (section 6.6, "A transmit on another device's clock"): a cycle after d, in TX, in which n
  // is 1 and was 0 the cycle before (or 0 and was 1, with rxpol) makes the edge after it a boundary
  wire        f_txs = w2[25] & w4[26] & ~w0[9];
  reg         f_n, f_k;               // n in the cycle before; a clock edge in the cycle before
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin f_n <= 1'b0; f_k <= 1'b0; end
    else begin
      f_n <= view[w0[5:3]];
      f_k <= f_on & (mode == TX) & (view[w0[5:3]] != f_n) & (f_n == w4[23]);
    end
  wire        f_bd  = f_on & (f_txs ? f_k : (f_t == f_nb));
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      f_t <= 32'd0; f_nb <= 32'd0; f_al <= 8'd0; f_on <= 1'b0;
    end else begin
      f_t <= f_t + 32'd1;
      if (start | kill | anyop) f_on <= 1'b0;
      else if (tx_start) begin
        f_on <= 1'b1; f_nb <= f_t + {20'd0, c_P}; f_al <= c_F;     // alpha 0: no carry
      end else if (f_bd) begin
        f_nb <= f_t + {20'd0, c_P} + {31'd0, f_sum[8]}; f_al <= f_sum[7:0];
      end
      if (!start && !kill && !anyop && !tx_start && mode != TX) f_on <= 1'b0;
    end
  always @(*) if (rst_n && mode == TX) begin
    assert (f_on);
    if (!start && !kill && !anyop) assert (tb_hit == f_bd);                      // T1
    // the unit's timer against the model: el counts 1 .. P_int + carry, carry in acc[8]
    assert (f_al == acc[7:0]);
    if (!f_txs) assert (f_nb - f_t == {20'd0, c_P} + {31'd0, acc[8]}
                                      - (xtick ? {20'd0, c_P} + 32'd1 : {20'd0, el}));
    assert (nt == f_n && (!f_txs || txk == f_k));
    assert (!(txk && tk_n));                    // two edges of one polarity are two cycles apart
    if (f_txs) assert (!mon);                   // (abort has no effect on a peer's clock)
  end

  // T2: what a packet puts on the pins, against a reference model written from
  // section 6.6 alone. The model reads the configuration fields straight from W0 to W4 as
  // the specification's table lists them, numbers the packet bits (the prefix prep + 1
  // times, the header, the nb stream bits, the CRC) and works out bit p from p, keeps its
  // own CRC register, stuffing run, NRZI level and end-of-packet count, and takes stream
  // word m from the unit's read of tape address a + m (asserted to come in order, and in
  // time). At every boundary of T1 it decides the symbol and cell as section 6.6 does and
  // the levels and enable each claimed pin must take; the unit's pin write at that edge
  // must be exactly that, and between boundaries the unit writes no pin.
  // -- the configuration, from the specification's field table (legacy values without ext)
  wire [31:0] g_W0 = {w0[28:21], 3'd0, w0[20:0]};
  wire        g_ext = w2[25];
  wire [2:0]  g_d = g_W0[2:0], g_n = g_W0[5:3], g_r = g_W0[8:6];
  wire        g_diff = g_W0[9], g_nrzi = g_W0[10], g_lsb = g_W0[11], g_any = g_W0[15];
  wire [2:0]  g_N = g_W0[14:12];
  wire [1:0]  g_eop = g_W0[17:16];
  wire        g_idrv = g_W0[18], g_txp = g_W0[20];
  wire [7:0]  g_pre = g_W0[31:24];
  wire [11:0] g_S = w1[31:20];
  wire        g_init = w2[16], g_inv = w2[17], g_hdr = w2[18], g_abort = w2[20];
  wire [2:0]  g_cells = g_ext ? w3[2:0] : 3'd0;
  wire [7:0]  g_p0 = g_ext ? w3[10:3] : 8'd0, g_p1 = g_ext ? w3[18:11] : 8'd1;
  wire        g_clk = g_ext & w3[19], g_cidle = w3[28];
  wire [7:0]  g_pc = w3[27:20];
  wire [31:0] g_poly = g_ext ? {w4[15:0], w2[15:0]} : {w2[15:0], 16'd0};
  wire [2:0]  g_prep = g_ext ? w4[18:16] : 3'd0;
  wire        g_eopl = g_ext & w4[19], g_ilow = g_ext & w4[20];
  // width mask M = -(poly32 & -poly32) mod 2^32; the width w = 32 - ctz(poly32)
  wire [31:0] g_M = 32'd0 - (g_poly & (32'd0 - g_poly));
  function [5:0] g_width(input [31:0] p);
    integer i;
    begin
      g_width = 6'd0;
      for (i = 31; i >= 0; i = i - 1) if (p[i]) g_width = 6'd32 - i[5:0];
    end
  endfunction
  wire [7:0]  g_claim = g_txp ? ((8'd1 << g_d) | (g_diff ? (8'd1 << g_n) : 8'd0)) : 8'd0;
  // -- the packet, from the SEND's operand v
  reg  [29:0] g_v;                    // v[29:0] of the SEND
  wire [12:0] g_nb  = {g_ext ? g_v[29:24] : 6'd0, g_v[14:8]};
  wire [6:0]  g_P0  = (g_pre != 8'd0) ? {1'b0, g_prep, 3'd0} + 7'd8 : 7'd0;
  wire [3:0]  g_H   = g_hdr ? 4'd8 : 4'd0;
  wire [5:0]  g_W   = (g_v[15] && g_poly != 32'd0) ? g_width(g_poly) : 6'd0;
  wire [13:0] g_s1  = {7'd0, g_P0} + {10'd0, g_H};          // first stream bit
  wire [13:0] g_s2  = g_s1 + {1'b0, g_nb};                   // first CRC bit
  wire [13:0] g_tot = g_s2 + {8'd0, g_W};                    // packet bits
  wire [2:0]  g_neop = (g_diff && g_eop != 2'd0) ? (g_eopl ? {1'b0, g_eop} : {1'b0, g_eop} + 3'd1) : 3'd0;
  // -- model state
  reg  [13:0] g_p;                    // packet bits sent
  reg  [2:0]  g_e;                    // end-of-packet symbols sent
  reg  [3:0]  g_run;                  // the stuffing run and its bit
  reg         g_rb, g_L;              // ... and the NRZI line level (from L = 1)
  reg  [31:0] g_crc;
  reg  [2:0]  g_cel;                  // cell of the current symbol
  reg  [1:0]  g_sk;                   // the current symbol: 0 a line bit, 1 SE0, 2 L = 1
  reg         g_abt, g_mon;           // a monitor mismatch seen; the monitor armed
  reg  [14:0] g_mk;                   // line bits the monitor matched: the k of a mismatch
                                      //   (saturating, far above any packet's line bit count)
  reg  [31:0] g_B;                    // the last boundary's tick
  reg         g_on;                   // a packet the model follows (SEND to its end)
  // stream words, as section 6.6 keeps them: the buffer word, and with ext a second buffer
  // that takes the first one's place at the edge that drives stream bit 32m + 31. Each holds
  // the data of a read with its word index, (address - a) mod 256; a read's data arrives in
  // the next cycle. Word 0 is the SEND's own read, of address a.
  reg  [31:0] g_buf, g_nxt;
  reg  [7:0]  g_bufi, g_nxti, g_rdi;
  reg         g_bufv, g_nxtv, g_rdq, g_rd0;                       // g_rd0: the read is the SEND's
  wire        g_into = g_rdq & (~g_ext | g_rd0);                    // arriving into the buffer
  // packet bit p; the CRC register is its start value until the first boundary
  wire [31:0] g_crc0 = g_M & {32{g_init}};
  wire [31:0] g_crcc = (mode == PEND) ? g_crc0 : g_crc;
  reg  [13:0] g_q;
  reg  [31:0] g_wq, g_crcx;
  reg         g_pbit, g_pok;
  always @* begin
    g_pok = 1'b1; g_wq = 32'd0;
    g_crcx = g_inv ? ~g_crcc : g_crcc;
    if (g_p < {7'd0, g_P0}) begin
      g_q = g_p; g_pbit = g_lsb ? g_pre[g_q[2:0]] : g_pre[3'd7 - g_q[2:0]];
    end else if (g_p < g_s1) begin
      g_q = g_p - {7'd0, g_P0}; g_pbit = g_lsb ? g_v[16 + g_q[2:0]] : g_v[23 - g_q[2:0]];
    end else if (g_p < g_s2) begin
      g_q = g_p - g_s1;
      g_pok = g_into ? (g_rdi == g_q[12:5]) : (g_bufv && g_bufi == g_q[12:5]);
      g_wq = g_into ? rdata : g_buf;
      g_pbit = g_lsb ? g_wq[g_q[4:0]] : g_wq[5'd31 - g_q[4:0]];
    end else begin
      g_q = g_p - g_s2; g_pbit = g_crcx[5'd31 - g_q[4:0]];
    end
  end
  // the symbol at a boundary
  wire        g_bnd  = (mode == PEND & line_ret) | (mode == TX & f_bd);  // a boundary at this edge
  wire        g_symb = (mode == PEND) | (g_cel == g_cells);             // ... that starts a symbol
  wire        g_due  = (g_N != 3'd0) && (g_run >= {1'b0, g_N});
  wire        g_sbit = g_any ? ~g_rb : 1'b0;
  wire        g_end  = g_abt | (~g_due & (g_p == g_tot) & (g_e == g_neop));
  wire        g_lb   = g_due ? g_sbit : g_pbit;                           // a line bit
  wire        g_isl  = ~g_abt & (g_due | (g_p != g_tot));
  wire        g_Ln   = g_nrzi ? (g_lb ? g_L : ~g_L) : g_lb;
  wire [1:0]  g_skn  = g_isl ? 2'd0 : (g_eopl | (g_e == g_neop - 3'd1)) ? 2'd2 : 2'd1;
  // the stuffing run after line bit b (section 6.6: any = 0 counts 1s, any = 1 equal bits)
  wire [3:0]  g_runn = g_any ? ((g_run != 4'd0 && g_lb == g_rb) ? g_run + 4'd1 : 4'd1)
                             : (g_lb ? g_run + 4'd1 : 4'd0);
  wire        g_rbn  = g_any ? g_lb : 1'b0;
  // the cell and the levels it shows: line bit L shows p1/p0's bit c on d, and on n not d
  // or, with clk, pc's bit c; SE0 both low; L = 1 a 1 on d; the idle state L = !ilow
  wire [2:0]  g_c    = g_symb ? 3'd0 : g_cel + 3'd1;
  wire [1:0]  g_k    = g_symb ? g_skn : g_sk;
  wire        g_lev  = g_symb ? g_Ln : g_L;
  wire        g_dl   = (g_k == 2'd0) ? (g_lev ? g_p1[g_c] : g_p0[g_c]) : (g_k == 2'd2);
  wire        g_nl   = (g_k == 2'd1) ? 1'b0 : g_clk ? g_pc[g_c] : ~g_dl;
  wire        g_idle = g_symb & g_end;
  wire        g_dI   = ~g_ilow, g_nI = g_clk ? g_cidle : g_ilow;
  wire [7:0]  g_val  = (((g_idle ? g_dI : g_dl) ? (8'd1 << g_d) : 8'd0)
                     | ((g_diff & (g_idle ? g_nI : g_nl)) ? (8'd1 << g_n) : 8'd0)) & g_claim;
  wire        g_oe   = g_idle ? g_idrv : 1'b1;
  wire        g_tx_rd = port & ~port_we & (mode == TX);
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      g_v <= 30'd0; g_p <= 14'd0; g_e <= 3'd0; g_run <= 4'd0; g_rb <= 1'b0; g_L <= 1'b1;
      g_crc <= 32'd0; g_cel <= 3'd0; g_sk <= 2'd0; g_abt <= 1'b0; g_mon <= 1'b0; g_B <= 32'd0;
      g_mk <= 15'd0;
      g_on <= 1'b0; g_bufv <= 1'b0; g_nxtv <= 1'b0; g_rdq <= 1'b0; g_rd0 <= 1'b0;
      g_buf <= 32'd0; g_nxt <= 32'd0; g_bufi <= 8'd0; g_nxti <= 8'd0; g_rdi <= 8'd0;
    end else begin
      // the data of a read arrives in the next cycle
      g_rdq <= 1'b0;
      if (g_into) begin g_buf <= rdata; g_bufi <= g_rdi; g_bufv <= 1'b1; end
      else if (g_rdq) begin g_nxt <= rdata; g_nxti <= g_rdi; g_nxtv <= 1'b1; end
      if (start | kill | op_off) begin
        g_on <= 1'b0;
      end else if (op_send) begin                 // SEND: a new packet; word 0 in this cycle
        g_on <= 1'b1; g_v <= op_v; g_p <= 14'd0; g_e <= 3'd0; g_run <= 4'd0; g_rb <= 1'b0;
        g_L <= 1'b1; g_cel <= 3'd0; g_abt <= 1'b0; g_mon <= 1'b0; g_bufv <= 1'b0; g_nxtv <= 1'b0;
        g_mk <= 15'd0;
        g_rdq <= ({g_ext ? op_v[29:24] : 6'd0, op_v[14:8]} != 13'd0); g_rdi <= 8'd0; g_rd0 <= 1'b1;
      end else if (!anyop) begin
        if (g_tx_rd) begin g_rdq <= 1'b1; g_rdi <= port_addr - g_v[7:0]; g_rd0 <= 1'b0; end
        // ext: the second buffer takes the first one's place as stream bit 32m + 31 goes out
        if (g_ext && g_bnd && g_symb && g_isl && !g_due && g_p >= g_s1 && g_p < g_s2
            && g_q[4:0] == 5'd31 && g_q + 14'd1 < {1'b0, g_nb}) begin
          g_buf <= g_nxt; g_bufi <= g_nxti; g_bufv <= g_nxtv; g_nxtv <= 1'b0;
        end
        if (mode == PEND && line_ret) g_crc <= g_crc0;
        if (g_bnd) begin
          g_B <= f_t;
          if (g_symb) begin
            g_cel <= 3'd0;
            if (g_end) g_on <= 1'b0;
            else if (g_isl) begin
              g_run <= g_runn; g_rb <= g_rbn; g_L <= g_Ln; g_sk <= 2'd0;
              g_mon <= g_abort & ~g_diff & (g_cells == 3'd0) & ~f_txs;
              if (!g_due) begin
                g_p <= g_p + 14'd1;
                if (g_p >= g_s1 && g_p < g_s2)      // crc <= (crc << 1) ^ ((crc[31] ^ b) ? poly32 : 0)
                  g_crc <= (g_crcc << 1) ^ ((g_crcc[31] ^ g_pbit) ? g_poly : 32'd0);
              end
            end else begin
              g_e <= g_e + 3'd1; g_sk <= g_skn;
            end
          end else g_cel <= g_cel + 3'd1;
        end else if (g_mon && mode == TX && f_t == g_B + {20'd0, g_S}) begin
          g_mon <= 1'b0;
          if (view[g_r] != g_L) g_abt <= 1'b1;
          else if (g_mk != 15'h7FFF) g_mk <= g_mk + 15'd1;
        end
      end
    end
  always @(*) if (rst_n && !start && !kill && !anyop) begin
    if (mode == PEND || mode == TX) assert (g_on);
    if (g_on && g_bnd) begin
      assert (drv_m == g_claim && drv_val == g_val && drv_oe == g_oe);              // T2
      if (g_symb && g_isl && !g_due && g_p >= g_s1 && g_p < g_s2) assert (g_pok);    // in time
    end
    if ((mode == TX || mode == PEND) && !g_bnd) assert (drv_m == 8'd0 && rel_m == 8'd0);
  end
  // T2: a mismatch ends the job with count = min(k, 511), k the mismatched line bit,
  // which is the number of line bits the monitor matched before it (the unit writes kc to the
  // count at that end, and status shows it)
  always @(*) if (rst_n && g_on && (mode == PEND || mode == TX))
    assert (kc == ((g_mk > 15'd511) ? 9'd511 : g_mk[8:0]));                       // T2 count
  // T2's lemmas, for the induction: the model's state is the unit's, read the unit's way
  // (its effective segment es_c and position pos for the model's packet bit p, its run, NRZI
  // level, CRC, cell and symbol, its stream buffers and the read in flight)
  always @(*) if (rst_n && g_on && (mode == PEND || mode == TX)) begin
    assert (g_v == cmd && g_run == rn && g_rb == rb && g_L == lv && g_cel == cel
            && g_abt == abt && g_mon == mon);
    assert (ld == g_rdq && ldn == (g_rdq & ~g_into));
    if (!g_ext) assert (!g_nxtv && !reqn);
    if (mode == TX) assert (cel <= c_cells);
    if (reqn) assert (req);
    if (mode == TX && es_c <= 3'd1) assert (!g_nxtv && !(g_rdq && ldn) && !reqn);
    if (mode == TX && es_c <= 3'd1 && g_nb != 13'd0)
      assert ((g_rdq && g_rdi == 8'd0 && !ldn) || (g_bufv && g_bufi == 8'd0));
    // ext: a prefetch is requested as stream bit 15 of a word goes out and served before the
    // next symbol (which lasts 4 ticks or more), so a request or its data in flight belongs
    // to position 16, and from there on, while words remain, the next word is on its way
    // (pos + 17 < nb needs 14 bits: in 13 a stream of 8,176 bits or more would read a word past its end)
    // (on a peer's clock bits may come faster, at most one a cycle, and the request waits at most
    // three cycles for the owner's slot, so the word is in long before position 31)
    if (req && reqn) assert (mode == TX && g_ext && es_c == 3'd2 && pos[4:0] >= 5'd16
        && pos[4:0] <= (f_txs ? 5'd19 + {4'd0, pair} - {2'd0, f_wait} : 5'd16 + {4'd0, pair}));
    if (g_rdq && ldn) assert (mode == TX && es_c == 3'd2 && pos[4:0] >= 5'd16 && pos[4:0] <= (f_txs ? 5'd20 : 5'd17) + {4'd0, pair});
    if (mode == TX && g_ext && es_c == 3'd2 && pos[4:0] >= 5'd16 && {1'b0, pos[12:5], 5'd0} + 14'd32 < {1'b0, g_nb})
      assert (g_nxtv || (g_rdq && ldn) || (req && reqn));
    if (g_bufv) assert (buf_q == g_buf);
    if (g_nxtv) assert (nxt_q == g_nxt);
    if (mode == PEND) begin
      assert (g_p == 14'd0 && g_e == 3'd0 && (!g_rdq || g_rdi == 8'd0) && !g_nxtv);
      if (g_nb != 13'd0) assert (g_rdq || (g_bufv && g_bufi == 8'd0));
    end
    if (mode == TX) begin
      assert (g_sk == sk && g_crc == crc);
      if (!f_txs) assert (f_t - g_B == (xtick ? {20'd0, c_P} + 32'd1 : {20'd0, el}));
      else assert (el == f_t[11:0] - g_B[11:0]);          // (el wraps while a peer's clock stands still)
      if (g_rdq && es_c == 3'd2) assert (g_rdi == pos[12:5] + {7'd0, ldn});
      if (es_c <= 3'd3) assert (g_e == 3'd0);
      case (es_c)
        3'd0: assert (g_p == pos && pos < {6'd0, g_P0});
        3'd1: assert (g_p == {7'd0, g_P0} + pos && pos < 13'd8 && g_H != 4'd0);
        3'd2: begin
          assert (g_p == g_s1 + pos && pos < g_nb);
          if (!req && !g_into) assert (g_bufv && g_bufi == pos[12:5]);
          if (g_nxtv) assert (g_nxti == pos[12:5] + 8'd1);
        end
        3'd3: assert (g_p == g_s2 + pos && pos < {7'd0, g_W});
        3'd4: assert (g_p == g_tot && {11'd0, g_e} == pos && g_e < g_neop);
        default: assert (g_p == g_tot && g_e == g_neop);
      endcase
    end
  end

  // T3: when a receive starts, when it samples and what bit it decodes, against a
  // reference model of section 6.6's receive rules. Start: in ARM, at the first tick t0
  // with x = 0 after K = max(1, idle_min * P_int) idle cycles, all after the RECV; with
  // rxs = 2 at once. Bit timer (rxs 0, 3): t0 is a boundary with alpha 0; a tick is a
  // boundary at a resync edge (x changes, and not fall or x = 0; alpha 0) or else at the next
  // timed boundary; the sample is at B + S unless another boundary comes first. Cell decoder
  // (rxs 1) and external clock (rxs 2): the strobes of the specification's list, with its
  // timer el (S, or 1, at t0; 1 after an early-edge strobe, 0 after another; else up by 2
  // with both, by 1 otherwise, while below 4,093). Decoded bit: with rxs 1 the level after
  // the edge XOR rxpol; with nrzi, x equal to the reference (1 at t0, then x at each sample
  // while storing); else x. Asserted while the unit receives (RX, before an end of packet).
  wire        h_xh   = g_diff ? view_h[g_d] : view_h[g_r];
  wire        h_raw_x = g_diff ? view[g_d] : view[g_r];
  wire        h_raw_se0 = g_diff & ~view[g_d] & ~view[g_n];
  wire [1:0]  h_rxs  = g_ext ? w4[22:21] : 2'd0;
  wire        h_pol  = g_ext & w4[23], h_both = g_ext & w4[24], h_fall = w2[19];
  wire        h_fast = (h_rxs == 2'd3);      // (its settings: an invalid CONFIG otherwise, T8)
  wire [1:0]  h_pair = {view[g_n], view[g_d]};
  reg  [1:0]  h_prev_pair, h_old_pair;
  // A single SE0 or SE1 flanked by other samples is a crossover. The
  // sample used at t is from t-1, or from t-2 at such a crossover.
  wire        h_keep_prev = (h_prev_pair == 2'd1 || h_prev_pair == 2'd2)
                         || h_prev_pair == h_old_pair || h_prev_pair == h_pair;
  wire [1:0]  h_sample_pair = h_keep_prev ? h_prev_pair : h_old_pair;
  wire        h_x    = h_fast ? h_sample_pair[0] : h_raw_x;
  wire        h_se0  = h_fast ? (h_sample_pair == 2'd0) : h_raw_se0;
  wire [11:0] h_P    = h_fast ? 12'd4 : w1[11:0];
  wire [3:0]  h_imin = w2[24:21];
  wire [15:0] h_K0   = {12'd0, h_imin} * {4'd0, h_P};
  wire [15:0] h_K    = (h_K0 == 16'd0) ? 16'd1 : h_K0;
  reg         h_xp, h_np, h_ref;
  reg  [15:0] h_idl;                  // idle cycles in a row since the RECV
  reg  [31:0] h_B, h_nb;              // bit timer: the last boundary's tick, the next timed one
  reg  [7:0]  h_al;
  reg  [11:0] h_el;                   // strobe timer
  // (the strobe test el + 1 or + 2 >= S needs 13 bits: the timer can be past 4,093)
  // the start
  wire        h_idle = h_x & ~h_se0;
  wire        h_go   = (h_rxs == 2'd2) | (~h_x & (h_idl >= h_K));
  // bit timer
  wire        h_rs   = (h_x != h_xp) & (~h_fall | ~h_x);
  wire        h_tb   = (f_t == h_nb);
  wire [8:0]  h_sum  = {1'b0, h_al} + {1'b0, w1[19:12]};
  wire        h_smp0 = ~(h_rs | h_tb) & (f_t == h_B + {20'd0, w1[31:20]});
  // cell decoder and external clock
  wire        h_e1   = h_both & (h_xh != h_xp);
  wire        h_e2   = h_both ? (h_x != h_xh) : (h_x != h_xp);
  wire        h_stc  = h_e1 ? ({1'b0, h_el} + 13'd1 >= {1'b0, w1[31:20]})
                     : h_e2 ? ({1'b0, h_el} + (h_both ? 13'd2 : 13'd1) >= {1'b0, w1[31:20]}) : 1'b0;
  wire        h_stk  = h_pol ? (h_np & ~view[g_n]) : (~h_np & view[g_n]);
  wire        h_smp  = (h_rxs == 2'd1) ? h_stc : (h_rxs == 2'd2) ? h_stk : h_smp0;
  wire        h_lvl  = (h_rxs == 2'd1 && h_e1) ? h_xh : h_x;
  wire        h_b    = (h_rxs == 2'd1) ? (h_lvl ^ h_pol) : g_nrzi ? (h_x == h_ref) : h_x;
  wire [12:0] h_elup = {1'b0, h_el} + ((h_rxs == 2'd1 && h_both) ? 13'd2 : 13'd1);
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      h_prev_pair <= 2'd0; h_old_pair <= 2'd0;
    end else if (!start && !kill && h_fast && (op_recv || mode == ARM || mode == RX)) begin
      h_prev_pair <= h_pair;
      h_old_pair <= op_recv ? h_pair : h_prev_pair;
    end
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      h_xp <= 1'b0; h_np <= 1'b0; h_ref <= 1'b1; h_idl <= 16'd0; h_B <= 32'd0; h_nb <= 32'd0;
      h_al <= 8'd0; h_el <= 12'd0;
    end else begin
      h_xp <= h_x; h_np <= view[g_n];
      if (op_recv) h_idl <= 16'd0;
      else if (mode == ARM) h_idl <= h_idle ? ((h_idl == 16'hFFFF) ? h_idl : h_idl + 16'd1) : 16'd0;
      if (step && arm_on && !halt_done && h_go) begin       // t0: a boundary with alpha 0
        h_B <= f_t; h_nb <= f_t + {20'd0, h_P}; h_al <= w1[19:12];
        h_el <= (h_rxs == 2'd1) ? w1[31:20] : 12'd1; h_ref <= 1'b1;
      end else if (mode == RX) begin
        if (h_rs) begin
          h_B <= f_t; h_nb <= f_t + {20'd0, h_P}; h_al <= w1[19:12];
        end else if (h_tb) begin
          h_B <= f_t; h_nb <= f_t + {20'd0, h_P} + {31'd0, h_sum[8]}; h_al <= h_sum[7:0];
        end
        if ((h_rxs == 2'd1 && h_stc) || (h_rxs == 2'd2 && h_stk)) h_el <= (h_rxs == 2'd1 && h_e1) ? 12'd1 : 12'd0;
        else if (h_el < 12'd4093) h_el <= h_elup[11:0];   // counts while below 4,093
        if (rx_smp && !h_se0 && stor && g_nrzi) h_ref <= h_x;
      end
    end
  always @(*) if (rst_n && step) begin
    if (arm_on && !halt_done) assert (arm_go == h_go);                                 // T3 start
    if (rx_go && !eopw) begin
      assert (rx_smp == h_smp);                                                        // T3 sample
      if (rx_smp && !h_se0) assert (db == h_b);                                        // T3 bit
    end
  end
  // T3's lemmas: the model's idle count is the unit's bit times and ticks in ARM; while it
  // receives, the model's last x and n, NRZI reference, boundary tick and alpha, and strobe
  // timer are the unit's xp, nkp, lv, el (with acc and ext) and el
  wire [15:0] h_rnP = {12'd0, rn} * {4'd0, h_P};
  always @(*) if (rst_n) begin
    if (h_fast && (mode == ARM || mode == RX))
      assert (pair_prev == h_prev_pair && pair_old == h_old_pair);
    if (mode == ARM) begin
      assert (el >= 12'd1 && el <= h_P);
      if (rn != 4'hF) assert (h_idl == h_rnP + {4'd0, el} - 16'd1);
      else assert (h_idl >= h_rnP + {4'd0, el} - 16'd1 || h_idl == 16'hFFFF);
    end
    if (mode == RX || mode == ARM)
      assert (c_cells == 3'd0 || (h_rxs == 2'd1 && c_cells == 3'd1) || h_fast);
    if (mode == RX && rx_go && !eopw && h_rxs != 2'd1 && h_rxs != 2'd2)
      assert (xtick ? (!h_fast && el == h_P + 12'd1 && acc[8]) : (el >= 12'd1 && el <= h_P));
    if (mode == RX && rx_go && !eopw) begin
      assert (h_xp == xp && h_np == nkp && h_ref == lv);
      if (h_rxs == 2'd1 || h_rxs == 2'd2) assert (h_el == el);
      else begin
        assert (h_al == acc[7:0]);
        if (h_fast) assert (acc == 9'd0);
        assert (f_t - h_B == (xtick ? {20'd0, h_P} + 32'd1 : {20'd0, el}));
        assert (h_nb - f_t == {20'd0, h_P} + {31'd0, acc[8]}
                              - (xtick ? {20'd0, h_P} + 32'd1 : {20'd0, el}));
      end
    end
  end

  // T4, T5, T6: what the receiver does with a decoded bit, against a reference model
  // written from section 6.6 alone (formal/esc_line_rx_ref.v, written before this file was
  // read). The model starts where T3's stops: it takes T3's sample strobe and decoded bit
  // (h_smp, h_b), the early-edge flag and the spec's se0, the configuration from the field
  // table, the RECV operand, the start t0 (T3's h_go), the owner's commit cycles and the job
  // events, and says what follows: T4 destuffing and the sync hunt, T5 the bits stored, the
  // count and the tape writes (cycle, address, word), T6 the CRC register and the job's end
  // (its edge, cause and count, and the mode until the last write).
  wire        j_rx, j_act, j_ended, j_own, j_ocrc, j_hunt, j_stopd, j_dec, j_prev1, j_runb;
  wire        j_pend, j_fin, j_sw, j_wr, j_eedge, j_store, j_viol;
  wire [2:0]  j_cause, j_run, j_noted;
  wire [13:0] j_count, j_cnt;
  wire [31:0] j_crc, j_buf, j_pend_w, j_fin_w, j_wdata;
  wire [7:0]  j_pend_a, j_fin_a, j_swc, j_tk, j_ra, j_waddr;
  wire [11:0] j_el;
  wire [4:0]  j_rlim;
  wire [13:0] j_lmax;
  wire        j_t0   = step & arm_on & ~halt_done & h_go;
  esc_line_rx_ref j_ref (
      .clk(clk), .rst(~rst_n | start), .abort(kill | op_off), .recv(op_recv),
      .v({2'd0, op_v}), .start(j_t0), .other_job(op_send | op_crc | op_cfg),
      .w0(g_W0), .w1(w1), .w2({6'd0, w2}), .w3({3'd0, w3}), .w4({6'd0, w4}),
      .oslot(pair ? (now[1:0] == owner) & f_jp : owned & (now[1:0] == owner + 2'd3)),
      .smp(h_smp), .early(h_e1 & (h_rxs == 2'd1)), .b(h_b), .se0(h_se0),
      .end_se0(h_raw_se0), .eop_j(h_raw_x & ~view[g_n]),
      .wr(j_wr), .waddr(j_waddr), .wdata(j_wdata),
      .rx(j_rx), .act(j_act), .ended(j_ended), .st_cause(j_cause), .st_count(j_count),
      .crc(j_crc), .own(j_own), .own_crc(j_ocrc), .hunt(j_hunt), .stopd(j_stopd), .dec_any(j_dec),
      .prev1(j_prev1), .run(j_run), .runb(j_runb), .cnt(j_cnt), .buf_w(j_buf),
      .pend(j_pend), .pend_w(j_pend_w), .pend_a(j_pend_a), .fin(j_fin), .fin_w(j_fin_w),
      .fin_a(j_fin_a), .noted(j_noted), .sw(j_sw), .swc(j_swc), .tk(j_tk), .el(j_el),
      .ra(j_ra), .rlim(j_rlim), .e_edge(j_eedge),
      .store_ev(j_store), .viol_ev(j_viol), .lmax(j_lmax));
  // (9.1: a pair's word goes in its understudy's first cycle after a lead's in which it waited)
  reg         f_jp;
  always @(posedge clk or negedge rst_n) if (!rst_n) f_jp <= 1'b0; else f_jp <= ~start & (j_pend | j_fin);
  always @(*) if (rst_n && pair && now[1:0] == owner && (j_pend || j_fin)) assert (acc_q == f_jp);
  wire        j_strobed = (h_rxs == 2'd1) | (h_rxs == 2'd2);
  always @(*) if (rst_n && !start) begin
    // T4: the bits destuffing drops and the violations it finds, and the sync hunt
    if (j_act && !kill && !op_off) assert (s_store == j_store && s_viol == j_viol);  // T4
    if (j_act) assert (hunt == j_hunt);                                                // T4
    // T5: the tape writes (cycle, address, word) and the stored bit count
    assert (port_we == j_wr);                                                          // T5
    if (j_wr) assert (port_addr == j_waddr && port_wdata == j_wdata);                  // T5
    if (j_own) assert (count == j_count);                                              // T5
    // T6: the CRC register, the end edge, the cause, and the mode until the last write
    if (j_own) assert (cause == j_cause);                                              // T6
    if (j_ocrc) assert (crc == j_crc);                                                 // T6
    if ((j_act && !op_crc) || op_recv) assert (e_ld == j_eedge);       // T6 (a CRC that ends a reception, 9.1: its edge is T9's)
    assert ((mode == RX) == j_rx);                                                     // T6
  end
  // T4-T6 lemmas: the model's state is the unit's
  always @(*) if (rst_n) begin
    // the model's own consistency: it samples, or waits for its last write, only in RX
    assert (!(j_act && j_fin) && (j_rx == (j_act || j_fin || j_pend)));
    if (j_sw) assert (j_act);
    if (j_act && j_stopd) assert (c_diff);
    // the model's status is the last job's: no other job has started since
    if (j_own) assert (mode == IDLE || mode == RX);
    if (j_ocrc) assert (j_own);
    if (j_rx) assert (j_act == ~fin);
    // after the end: a write requested for each word the model still holds, and prt
    // when a part word waits behind a full one
    if (j_act) assert (!prt);
    if (j_rx && !j_act) assert (req == (j_pend || j_fin) && prt == (j_pend && j_fin));
    if (j_act) begin
      assert (eopw == j_sw && stor == ~j_stopd && dec == j_dec && pb == j_prev1);
      assert (count == j_cnt && buf_q == j_buf && req == j_pend && kc == {1'b0, j_tk});
      // the count stays within the limit, and reaches it only once storing has stopped
      assert (j_cnt < j_lmax || (j_cnt == j_lmax && j_stopd));
      // the buffer word's bits not yet stored are 0
      assert ((j_buf & ~(c_lsb ? (32'd1 << count[4:0]) - 32'd1
                               : ~(32'hFFFFFFFF >> count[4:0]))) == 32'd0);
      assert (noted == ((j_noted == 3'd3) ? 2'd1 : (j_noted == 3'd4) ? 2'd2 : 2'd0));
      assert (j_noted == 3'd0 || j_noted == 3'd3 || j_noted == 3'd4);
      if (c_stf != 3'd0) assert (rn == {1'b0, j_run} && j_run <= c_stf && (!c_any || rb == j_runb));
      if (j_sw) assert (el == {4'd0, j_swc} + 12'd1);
      else if (j_strobed) assert (el == j_el);
    end
    if (j_pend) assert (nxt_q == j_pend_w && cmd[7:0] + wa_q == j_pend_a);
    // a handed-over word is written within 4 cycles (at the owner's next commit cycle), and
    // a bit takes a cycle at least, so at most 3 bits follow it, fewer the later the cycle
    if (j_pend) assert (count[13:5] != 9'd0 && {1'b0, count[4:0]} + {3'd0, f_wait} <= (pair ? 6'd4 : 6'd3));
    if (j_fin && !j_pend) assert (req && nxt_q == j_fin_w && cmd[7:0] + wa_q == j_fin_a);
    if (j_fin && j_pend) assert (buf_q == j_fin_w && cmd[7:0] + wa_q + 8'd1 == j_fin_a);
    if (mode == ARM || j_rx) assert (j_ra == cmd[7:0] && j_rlim == cmd[12:8]);
  end

  // T7, T8, T9: the CONFIG and CRC jobs, against a reference model written from
  // section 6.6 (formal/esc_line_job_ref.v; the rules it uses are listed in its header). It
  // takes the job commits, the tape data the unit (or the core, in the commit cycle) read in
  // the previous cycle, and the owner's pins, and says: T7 the owner, mode CFG and the CONFIG's
  // reads and completion; T8 the faults, the configuration in force, the claimed pins and the
  // completion's pin writes, crc and the status; T9 the CRC job's reads, CRC register, end and
  // wire-flag result.
  wire        k_owned, k_conf, k_cfg, k_crc, k_rd, k_done, k_fown, k_fcfg, k_eedge, k_poe;
  wire        k_own, k_ocrc, k_kw;
  wire [1:0]  k_owner;
  wire [7:0]  k_claimed, k_rdaddr, k_prel, k_pdrv, k_pval, k_ca, k_kj, k_knb, k_ka;
  wire [31:0] k_c0, k_c1, k_c2, k_c3, k_c4, k_crcv, k_n0, k_n1, k_n2, k_n3, k_kb;
  wire [2:0]  k_job, k_cause;
  wire [13:0] k_count;
  wire [4:0]  k_cc;
  esc_line_job_ref k_ref (
      .clk(clk), .rst(~rst_n | start), .abort(kill | op_off), .op_cfg(op_cfg), .op_crc(op_crc),
      .op_other(op_send | op_recv), .op_ctx(op_ctx), .v(op_v), .rdata(rdata), .owns(owns),
      .owned(k_owned), .owner(k_owner), .conf(k_conf), .c0(k_c0), .c1(k_c1), .c2(k_c2),
      .c3(k_c3), .c4(k_c4), .claimed(k_claimed), .cfg_on(k_cfg), .crc_on(k_crc), .rd(k_rd),
      .rd_addr(k_rdaddr), .done_cfg(k_done), .f_owner(k_fown), .f_config(k_fcfg),
      .e_edge(k_eedge), .p_rel(k_prel), .p_drv(k_pdrv), .p_val(k_pval), .p_oe(k_poe),
      .own(k_own), .own_crc(k_ocrc), .st_job(k_job), .st_cause(k_cause), .st_count(k_count),
      .crc(k_crcv), .cc(k_cc), .ca(k_ca), .n0(k_n0), .n1(k_n1), .n2(k_n2), .n3(k_n3),
      .kj(k_kj), .knb(k_knb), .ka(k_ka), .kw(k_kw), .kb(k_kb));
  always @(*) if (rst_n && !start) begin
    // T7: the owner, mode CFG, the CONFIG's reads and its completion
    assert (owned == k_owned && (!owned || owner == k_owner));                       // T7
    assert ((mode == CFG) == k_cfg);                                                 // T7
    if (k_cfg) assert (port == k_rd && !port_we && (!k_rd || port_addr == k_rdaddr)); // T7
    if (k_cfg) assert (cfg_done == k_done);                                          // T7
    // T8: the faults, the configuration in force, the claimed pins, the pin writes
    assert (flt_owner == k_fown && flt_config == k_fcfg);                            // T8
    assert (conf == k_conf && claimed == k_claimed);                                 // T8
    if (k_conf) assert (w0 == {k_c0[31:24], k_c0[20:0]});                            // T8
    if (k_conf && !k_cfg) begin
      assert (w1 == k_c1 && w2 == k_c2[25:0]);                                       // T8
      if (k_c2[25]) assert (w3 == k_c3[28:0] && w4 == k_c4[26:0]);                   // T8
    end
    if (k_cfg && !kill && !anyop)
      assert (rel_m == k_prel && drv_m == k_pdrv
              && (k_pdrv == 8'd0 || ((drv_val & drv_m) == k_pval && drv_oe == k_poe)));  // T8
    if (k_own) assert (job == k_job && cause == k_cause && count == k_count);       // T8, T9
    if (k_ocrc) assert (crc == k_crcv);                                              // T8, T9
    if (k_cfg || k_crc || op_crc) assert (e_ld == k_eedge);                          // T7, T9
    // T9: the CRC job's mode and reads
    assert ((mode == CRCM) == k_crc);                                                // T9
    if (k_crc) assert (port == k_rd && !port_we && (!k_rd || port_addr == k_rdaddr)); // T9
  end
  // T7-T9 lemmas: the model's job state is the unit's
  always @(*) if (rst_n) begin
    if (k_cfg) begin
      assert ({7'd0, k_cc} == el + 12'd1 && k_ca == cmd[7:0] && k_cc >= 5'd1 && k_cc <= 5'd17);
      assert (ld == (k_cc == 5'd1 || k_cc == 5'd5 || k_cc == 5'd9
                     || (k_n2[25] && (k_cc == 5'd13 || k_cc == 5'd17))) && !ldn);
      if (k_cc >= 5'd2)  assert (buf_q == k_n0);
      if (k_cc >= 5'd6)  assert (w1 == k_n1);
      if (k_cc >= 5'd10) assert (w2 == k_n2[25:0] && k_n2[25]);
      if (k_cc >= 5'd14) assert (w3 == k_n3[28:0]);
      assert (owned && k_own && k_job == 3'd3);
    end
    if (k_crc) begin
      assert (el[7:0] == k_kj && el[11:8] == 4'd0 && k_kj < k_knb);
      assert (cmd[15:8] == k_knb && cmd[7:0] == k_ka && cmd[16] == k_kw);
      assert (ld == (k_kj[4:0] == 5'd0) && !ldn);
      if (k_kj[4:0] != 5'd0) assert (buf_q == k_kb);
      assert (k_conf && k_own && k_ocrc && k_job == 3'd2);
    end
    assert (!(k_cfg && k_crc));
    if (k_cfg || k_crc) assert (k_cause == 3'd0 && k_count == 14'd0);
    if (k_conf) assert (owned);
    if (k_ocrc) assert (k_own);
    if (k_own) assert (mode == IDLE || mode == CFG || mode == CRCM);    // (a RECV or SEND ends it)
  end
`endif
`ifdef FORMAL
  // A CONFIG keeps its phase: it commits in an owner cycle c (now = owner - 1 mod 4, or in
  // pair mode owner ^ 2 - 1, the same parity) and during cycle c+1+k it has el = k, so
  // it completes at E_(c+9) (or E_(c+17)), of the other parity, never at one of the owner's
  // commit edges (the lemma for esc_core's P8 clause).
  // (a pair's CONFIG starts in its understudy's cycle, so the phase is the other one)
  always @(*) if (rst_n && mode == CFG) assert ((now[0] ^ el[0]) == owner[0] ^ pair);  // lemma-group: commit
  always @(*) if (rst_n && mode == CRCM) assert ((now[0] ^ el[0]) == owner[0] ^ pair);  // lemma-group: commit
  // D-40, W0's latch contract: the buffer does not change at the edge W0 is written
  reg f_pv = 1'b0;
  always @(posedge clk) f_pv <= 1'b1;
  always @(posedge clk)
    if (f_pv && rst_n && $past(rst_n) && $past(cfg_done)) assert ($stable(buf_q));
  // The one-hot owner copy (sel_def), and the CONFIG fault terms registered a
  // cycle early. sel_def is proved in the core's commit group, whose "no fault at a commit"
  // reads lu_sel: alone, that group's PDR did not converge in 3 h (10 s with sel_def).
  always @(*) if (rst_n) assert (sel == (owned ? 4'd1 << owner : 4'd0));  // lemma-group: commit (sel_def)
  always @(*)
    if (rst_n && cfg_on && el >= 12'd2) begin  // lemma-group: cfg_pre (W0 is in buf_q from el 1)
      assert (own_bad_q == own_bad);
      if (el >= 12'd6)  assert (v_norm_q == v_norm && v_ext_q == (w1[11:0] >= 12'd2));
      if (el >= 12'd14) assert (w3x_q == (w3[2:0] != 3'd0) && v_fs_q == v_fs);
    end
  always @(*) if (rst_n && cfg_done) assert (flt_owner == (cfg_done & own_bad)
      && flt_config == (cfg_done & ~own_bad & ~(n_valid & (~n_fs | v_fs))));  // lemma-group: cfg_pre
`endif
`ifdef ESC_ISA_CHECK
  assign f_aux = {crc, count};
`endif
endmodule

/* verilator lint_off DECLFILENAME */
// The line unit of a pair with an understudy (docs/11 9.1). The unit runs on the understudy's tick, so
// both contexts ask the same of it at the same edge: the understudy as it commits, the lead through a
// register one edge later. At each edge the unit takes the requests of the context that drives after it,
// so the end of one context changes nothing on the wire. For the understudy, which must see what the lead
// saw a tick before, the state that can change in between is kept from the lead's commit cycle.
// Power: the requests' registers are clocked when the lead asks something and once after, the kept state
// only in the lead's commit cycles while the unit is busy, and nothing here without an understudy.
module esc_lpair (
    input  wire        clk, rst_n,
    input  wire        rst,            // the unit is reset at this edge
    input  wire [1:0]  und,            // pair p has an understudy
    input  wire [1:0]  drv_n, drv_s,   // u drives pair p after this edge; ... unless a context ends at it
    input  wire [1:0]  surv,           // a context of pair p goes on after this edge
    input  wire        halt,           // the run starts or stops at this edge
    // this cycle's commit
    input  wire [1:0]  cctx,
    input  wire [4:0]  ops_c,          // {CONFIG, CRC, RECV, OFF, SEND}
    input  wire [29:0] opv_c,
    input  wire        rd_c,           // it reads the tape
    input  wire        halt_c,         // a HALT completes
    input  wire        cut,            // ... but a refused CONFIG of its pair takes the commit back (a lead's: cut_lead)
    input  wire [3:0]  lret,           // a LINE entry of context k retires
    // the unit
    input  wire        owned,
    input  wire [1:0]  owner,          // of a pair: its lead
    input  wire [3:0]  sel,
    input  wire        busy, engaged, cxl, conf,
    input  wire [7:0]  claimed,
    input  wire [5:0]  jc,             // {last job, cause}
    input  wire [31:0] crc,
    input  wire [13:0] count,
    input  wire        port_nx,        // of a pair: the unit uses the tape port in the next cycle
    input  wire        srd,            // a SEND of opv reads a word
    output wire        pair,           // the owner's pair has an understudy
    output wire [3:0]  mine,           // the contexts that own the unit
    // what the unit is asked at this edge
    output wire [4:0]  ops,
    output wire [29:0] opv,
    output wire [1:0]  op_ctx,
    output wire        line_ret, halt_done,
    output wire        rd,             // ... and the word it reads for it
    output wire        ev_op,          // a request of a lead is in the register
    output wire        ev_wait,        // ... and its pair's lead drives: the tape port is its
    output wire        ev_use,         // ... the unit takes it at this edge
    // the unit as the understudy sees it
    output wire        acc_q,          // the unit has the port in this cycle
    output wire        busy_u, engaged_u, cxl_u,
    output wire        conf_u,
    output wire [7:0]  claimed_u,
    output wire [31:0] status_u, crc_u,
    output wire [13:0] count_u,
    output wire [1:0]  unlike          // the two contexts of pair p asked different things
);
  assign pair = owned & und[owner[1]];
  wire   w    = owner[1];
  assign mine = sel | (pair ? {sel[2], 1'b0, sel[0], 1'b0} : 4'd0);

  // the lead's requests, a tick later
  wire        k_c  = und[cctx[1]] & ~cctx[0];              // a lead's commit
  wire        u_c  = und[cctx[1]] & cctx[0];               // an understudy's
  wire [4:0]  ev_ops;
  wire [29:0] ev_v;
  wire        ev_hlt, ev_p, ev_ret;
  wire [4:0]  k_ops = ops_c & {5{k_c & ~cut}};
  wire        k_hlt = halt_c & k_c & ~cut;
  wire        k_ret = pair & lret[{w, 1'b0}];
  wire        k_any = (|k_ops) | k_hlt | k_ret;
  esc_greg #(8) g_ev (.clk(clk), .rst_n(rst_n), .en(k_any | (|ev_ops) | ev_hlt | ev_ret),
                      .d({k_ops, k_hlt, k_ret, cctx[1]}), .q({ev_ops, ev_hlt, ev_ret, ev_p}));
  esc_greg #(30) g_ev_v (.clk(clk), .rst_n(rst_n), .en(|k_ops), .d(opv_c), .q(ev_v));

  assign ev_op   = |ev_ops;
  assign ev_wait = ev_op & ~drv_s[ev_p];
  wire   ev_sel  = ev_op & ~drv_n[ev_p];
  assign ev_use  = ev_sel & surv[ev_p] & ~halt;
  wire   c_use   = ~ev_sel & (~und[cctx[1]] | (u_c & drv_n[cctx[1]]));
  assign ops     = ev_use ? ev_ops : (ops_c & {5{c_use}});
  assign opv     = ev_sel ? ev_v : opv_c;
  assign op_ctx  = ev_sel ? {ev_p, 1'b0} : {cctx[1], cctx[0] & ~und[cctx[1]]};
  assign rd      = ev_use ? (ev_ops[4] | (ev_ops[3] & (ev_v[15:8] != 8'd0)) | (ev_ops[0] & srd)) : (rd_c & c_use);
  assign line_ret  = pair ? (drv_n[w] ? lret[{w, 1'b1}] : ev_ret) : (|(lret & sel));
  assign halt_done = pair ? (drv_n[w] ? (halt_c & (cctx == {w, 1'b1})) : (ev_hlt & (ev_p == w)))
                          : (halt_c & sel[cctx]);

  // the difference flag: the understudy asks the same as the lead did a tick before
  genvar p;
  generate
    for (p = 0; p < 2; p = p + 1) begin : g_p
      wire       e = ev_p == p[0];
      wire [4:0] ku = ops_c & {5{u_c & (cctx[1] == p[0])}};
      assign unlike[p] = und[p] & (((ev_ops & {5{e}}) != ku) | ((|ku) & (ev_v != opv_c))
                                   | ((ev_hlt & e) != (halt_c & u_c & (cctx[1] == p[0])))
                                   | ((pair & (w == p[0])) & (ev_ret != lret[2*p + 1])));
    end
  endgenerate

  // the unit during the cycle before, for the understudy. While it is idle only a request changes
  // it, and those come at the edges of the understudy's commit cycles.
  reg         acc;
  wire [2:0]  b_q;
  wire [51:0] s_q;
  wire        kc   = pair & (cctx == owner);
  always @(posedge clk or negedge rst_n)
    if (!rst_n) acc <= 1'b0;
    else        acc <= pair & port_nx & ~rst & ~halt;      // (nothing is used, nor held, after a stop)
  assign acc_q = acc;
  esc_greg #(3)  g_b (.clk(clk), .rst_n(rst_n), .en(rst | (kc & ({busy, engaged, cxl} != b_q))),
                      .d(rst ? 3'd0 : {busy, engaged, cxl}), .q(b_q));
  esc_greg #(52) g_s (.clk(clk), .rst_n(rst_n), .en(kc & busy), .d({jc, count, crc}), .q(s_q));
  esc_greg #(9)  g_c (.clk(clk), .rst_n(rst_n), .en(rst | (pair & ({conf, claimed} != {conf_u, claimed_u}))),
                      .d(rst ? 9'd0 : {conf, claimed}), .q({conf_u, claimed_u}));
  assign {busy_u, engaged_u, cxl_u} = b_q;
  assign crc_u    = busy_u ? s_q[31:0] : crc;
  assign count_u  = busy_u ? s_q[45:32] : count;
  assign status_u = {busy_u, busy_u ? s_q[51:46] : jc, count_u[8:0], crc_u[31:16]};
`ifdef FORMAL
  // a lead's request waits in the register during its understudy's commit cycle, and only then
  always @(*) if (rst_n && (ev_op | ev_hlt)) ev_slot: assert (und[ev_p] && cctx == {ev_p, 1'b1});  // lemma-group: book
`endif
endmodule
/* verilator lint_on DECLFILENAME */
`default_nettype wire
