// Escapement line unit: reference model of the CONFIG and CRC jobs (properties T7, T8, T9).
//
// Written from docs/11-SEMANTICS.md section 6.6 (Owner, Configuration, CRC, The stream,
// Claimed pins, Tape access, Status, CONFIG, CRC job, OFF/faults), section 7.7 and section 8,
// with docs/19 for context; each rule it uses is listed below with its section.
// (Disclosure: the AI session that drafted it had read src/esc_line.v on 2026-11-29 for T4-T6; this
// model was written from the specification text, before those RTL parts were reopened.)
//
//   T7  a CONFIG's timing and ownership: the owner taken by the first CONFIG; the reads of
//       T[a+1..a+4] in cycles c+4, c+8 (and c+12, c+16 with the new W2's ext); completion at
//       E_(c+9) or E_(c+17); mode CFG until then
//   T8  what a CONFIG writes: its faults (ADMIT/OWNER, then ADMIT/CONFIG), and on success the
//       configuration in force (the bits section 6.6 lists), the claimed pins, the release and
//       idle-state pin writes at completion, crc = the new start value, cause OK, count 0, e
//   T9  the CRC job: crc from the start value, stream bit j a CRC bit at E_(c+1+j), the reads
//       of stream word m in cycle c+32m, the end at E_(c+nb) with count nb and the wire flag's
//       result, and when it is readable (mode CRC until then)
//
// Timing: inputs describe cycle t, registers change at E_t. rdata during cycle u+1 is the
// word the unit (or the core, for the commit-cycle read) read in cycle u ("A read in cycle u
// returns T during cycle u, and the LU can use it from cycle u+1").

`default_nettype none

module esc_line_job_ref (
    input  wire        clk,
    input  wire        rst,        // start or stop (section 9)
    input  wire        abort,      // LINE OFF or the owner's fault/stop at this edge: ends any
                                   // job at once, unconfigured, the owner stays
    input  wire        op_cfg,     // a CONFIG commits at E_c (COMPLETE)
    input  wire        op_crc,     // a CRC job commits at E_c
    input  wire        op_other,   // a SEND or RECV commits at E_c (another job)
    input  wire [1:0]  op_ctx,
    input  wire [29:0] v,          // R[rs][29:0]
    input  wire [31:0] rdata,      // the word read in the previous cycle
    input  wire [7:0]  owns,       // the owner's logical pins (section 5)
    // ownership and configuration
    output reg         owned,
    output reg  [1:0]  owner,
    output reg         conf,
    output reg  [31:0] c0, c1, c2, c3, c4,   // the configuration in force (W0..W4)
    output wire [7:0]  claimed,
    // jobs
    output reg         cfg_on,     // mode CFG
    output reg         crc_on,     // mode CRC
    output wire        rd,         // a scheduled tape read in this cycle
    output wire [7:0]  rd_addr,
    output wire        done_cfg,   // a CONFIG completes at this edge
    output wire        f_owner,    // ... and faults ADMIT/OWNER
    output wire        f_config,   // ... or ADMIT/CONFIG
    output wire        e_edge,     // a job ends at this edge (e is set)
    // pin writes at a successful completion (this edge)
    output wire [7:0]  p_rel,      // oe <= 0
    output wire [7:0]  p_drv,      // val <= p_val, oe <= p_oe
    output wire [7:0]  p_val,
    output wire        p_oe,
    // status
    output reg         own,        // the status fields below are this job's
    output reg         own_crc,    // crc is known: set by a CONFIG's completion or a CRC job
    output reg  [2:0]  st_job,
    output reg  [2:0]  st_cause,
    output reg  [13:0] st_count,
    output reg  [31:0] crc,
    // internal, for lemmas
    output reg  [4:0]  cc,         // CONFIG: cycles since its commit (1 during c+1)
    output reg  [7:0]  ca,         // CONFIG: block address a
    output reg  [31:0] n0, n1, n2, n3,   // CONFIG: the words read so far
    output reg  [7:0]  kj,         // CRC: the next stream bit j
    output reg  [7:0]  knb,        // CRC: nb
    output reg  [7:0]  ka,         // CRC: stream word address a
    output reg         kw,         // CRC: the wire flag
    output reg  [31:0] kb          // CRC: the current stream word
);
    // ---- the configuration in force: fields of the table, legacy values without ext ----
    wire        ext     = c2[25];
    wire        lsb     = c0[11];
    wire [15:0] poly    = c2[15:0];
    wire        init1   = c2[16];
    wire        inv     = c2[17];
    wire [31:0] poly32  = ext ? {c4[15:0], poly} : {poly, 16'd0};
    function [31:0] start_of(input [31:0] p, input i1);
        reg [31:0] lowbit;
        begin
            lowbit   = p & (~p + 32'd1);
            start_of = (p != 32'd0 && i1) ? (~lowbit + 32'd1) : 32'd0;   // M = -(p & -p)
        end
    endfunction
    function [31:0] crc_step(input [31:0] c, input b, input [31:0] p);
        crc_step = {c[30:0], 1'b0} ^ ((c[31] ^ b) ? p : 32'd0);
    endfunction
    // the wire flag: bit 16 + i, for i < min(w, 16), is bit 31 - i of inv ? ~crc : crc
    // (w = 32 - ctz(poly32), 0 for poly32 = 0); every other bit 0
    function [31:0] wire_of(input [31:0] c, input iv, input [31:0] p);
        integer i;
        reg [31:0] x;
        reg [5:0]  w;
        begin
            x = iv ? ~c : c;
            w = 6'd0;
            for (i = 31; i >= 0; i = i - 1) if (p[i]) w = 6'd32 - i[5:0];
            wire_of = 32'd0;
            for (i = 0; i < 16; i = i + 1)
                if (i < w) wire_of[16 + i] = x[31 - i];
        end
    endfunction
    function [7:0] claim_of(input [31:0] w0, input cf);
        claim_of = (cf && w0[20]) ? ((8'd1 << w0[2:0]) | (w0[9] ? (8'd1 << w0[5:3]) : 8'd0))
                                  : 8'd0;
    endfunction
    assign claimed = claim_of(c0, conf);

    // ---- CONFIG ----
    // reads T[a+1] at c+4, T[a+2] at c+8, and with the new W2's ext T[a+3] at c+12, T[a+4] at
    // c+16; the word read in cycle u is rdata in cycle u+1
    wire        n_ext   = n2[25];
    wire        cfg_rd  = cfg_on && (cc == 5'd4 || cc == 5'd8
                                     || (n_ext && (cc == 5'd12 || cc == 5'd16)));
    // completes at E_(c+9), or E_(c+17) if the new W2 has ext (W2 arrives in cycle c+9)
    wire        cfg_end = cfg_on && ((cc == 5'd9 && !rdata[25]) || (cc == 5'd17 && n_ext));
    // the new configuration at its completion
    wire [31:0] m0 = n0, m1 = n1;
    wire [31:0] m2 = (cc == 5'd9) ? rdata : n2;
    wire        mx = m2[25];
    wire [31:0] m3 = n3;
    wire [31:0] m4 = rdata;              // (used only with ext, at cc = 17)
    wire [2:0]  md = m0[2:0], mn = m0[5:3];
    wire        mdiff = m0[9], mtx = m0[20];
    wire [2:0]  mcells = mx ? m3[2:0] : 3'd0;
    wire [11:0] mP = m1[11:0], mS = m1[31:20];
    // 1. tx_pins with d, or with diff n, not owned, or diff and d == n: ADMIT/OWNER; else an
    // invalid configuration (more than one cell and P_int < 2; one cell and P_int < 8, S < 4
    // or S >= P_int; or rxs 3 without full speed's settings: two cells, diff, nrzi, no clk, P_int 2,
    // P_frac 0, S 2): ADMIT/CONFIG
    wire        bad_own = mtx && (!owns[md] || (mdiff && (!owns[mn] || md == mn)));
    wire        not_fs  = !(mcells == 3'd1 && mdiff && m0[10] && !m3[19] && mP == 12'd2 && m1[19:12] == 8'd0 && mS == 12'd2);
    wire        invalid = ((mcells != 3'd0) ? (mP < 12'd2)
                                            : (mP < 12'd8 || mS < 12'd4 || mS >= mP))
                        || (mx && m4[22:21] == 2'd3 && not_fs);
    // (the faults are the completion's own outcome: the core's kill follows from them at
    // this edge, so they are not gated by abort; what takes effect is)
    assign done_cfg = !rst && cfg_end;
    assign f_owner  = done_cfg && bad_own;
    assign f_config = done_cfg && !bad_own && invalid;
    wire        cfg_ok  = done_cfg && !abort && !bad_own && !invalid;
    // 2. pins claimed before and not claimed now are released; the claimed pins are set to
    // the idle state: L = 1 (L = 0 with ilow) on d, with diff not L on n (with clk, cidle),
    // oe = idle_drive
    wire [7:0]  ncl   = claim_of(m0, 1'b1);
    wire        ilow  = mx & m4[20];
    wire        mclk  = mx & m3[19];
    wire        Li    = ~ilow;
    wire        nlev  = mclk ? m3[28] : ~Li;
    assign p_rel = cfg_ok ? (claimed & ~ncl) : 8'd0;
    assign p_drv = cfg_ok ? ncl : 8'd0;
    assign p_val = cfg_ok ? (((Li ? (8'd1 << md) : 8'd0) | ((mdiff && nlev) ? (8'd1 << mn) : 8'd0))
                             & ncl) : 8'd0;
    assign p_oe  = m0[18];

    // ---- CRC job ----
    wire [7:0]  nb_v   = v[15:8];
    wire        crc_0  = op_crc && nb_v == 8'd0;         // ends at E_c, reads nothing
    // stream bit j: bit j mod 32 of T[a + j/32] with lsb, bit 31 - (j mod 32) without; word
    // m = j/32 arrives in the cycle whose edge takes bit 32m
    wire [31:0] kword  = (kj[4:0] == 5'd0) ? rdata : kb;
    wire        kbit   = lsb ? kword[kj[4:0]] : kword[5'd31 - kj[4:0]];
    wire [31:0] kcrc   = crc_step(crc, kbit, poly32);
    wire        k_last = crc_on && (kj + 8'd1 == knb);
    // stream word m (m >= 1, 32m < nb) is read in cycle c + 32m, the cycle of bit 32m - 1
    wire        k_rd   = crc_on && kj[4:0] == 5'd31 && ({1'b0, kj} + 9'd1 < {1'b0, knb});
    assign rd      = cfg_rd || k_rd;
    assign rd_addr = cfg_rd ? ca + {5'd0, cc[4:2]} : ka + kj[7:5] + 8'd1;

    assign e_edge = !rst && !abort && (cfg_ok || (k_last && !op_cfg && !op_crc && !op_other)
                                       || crc_0);

    always @(posedge clk) begin
        if (rst) begin
            owned <= 0; owner <= 0; conf <= 0; cfg_on <= 0; crc_on <= 0; own <= 0; own_crc <= 0;
            st_job <= 0; st_cause <= 0; st_count <= 0; crc <= 0;
            c0 <= 0; c1 <= 0; c2 <= 0; c3 <= 0; c4 <= 0;
            cc <= 0; ca <= 0; n0 <= 0; n1 <= 0; n2 <= 0; n3 <= 0;
            kj <= 0; knb <= 0; ka <= 0; kw <= 0; kb <= 0;
        end else if (abort) begin
            // "A job ended this way sets no cause or count: the status keeps the last job,
            // cause, count and crc it had" (section 6.6, 3.4.1 text), so own and own_crc
            // stay; until the 3.4.1 review this model stopped comparing them here.
            cfg_on <= 0; crc_on <= 0; conf <= 0;
        end else if (op_cfg) begin
            if (!owned) begin owned <= 1; owner <= op_ctx; end
            cfg_on <= 1; cc <= 5'd1; ca <= v[7:0];
            own <= 1; st_job <= 3'd3; st_cause <= 0; st_count <= 0;
            // (crc keeps its value until the completion: known only if it was known)
        end else if (op_crc) begin
            own <= 1; own_crc <= 1; st_job <= 3'd2; st_cause <= 0; st_count <= 0;
            if (crc_0) begin
                crc <= v[16] ? wire_of(start_of(poly32, init1), inv, poly32)
                             : start_of(poly32, init1);
            end else begin
                crc <= start_of(poly32, init1);
                crc_on <= 1; kj <= 0; knb <= nb_v; ka <= v[7:0]; kw <= v[16];
            end
        end else if (op_other) begin
            own <= 0; own_crc <= 0;
        end else begin
            if (cfg_on) begin
                cc <= cc + 5'd1;
                if (cc == 5'd1)  n0 <= rdata;
                if (cc == 5'd5)  n1 <= rdata;
                if (cc == 5'd9)  n2 <= rdata;
                if (cc == 5'd13) n3 <= rdata;
                if (cfg_end) begin
                    cfg_on <= 0;
                    if (bad_own || invalid) begin conf <= 0; own_crc <= 0; end  // a fault
                    else begin
                        conf <= 1; own_crc <= 1;
                        c0 <= m0; c1 <= m1; c2 <= m2; c3 <= m3;
                        if (mx) c4 <= m4;
                        crc <= start_of(mx ? {m4[15:0], m2[15:0]} : {m2[15:0], 16'd0}, m2[16]);
                        st_cause <= 0; st_count <= 0;
                    end
                end
            end
            if (crc_on) begin
                if (kj[4:0] == 5'd0) kb <= rdata;
                kj <= kj + 8'd1;
                crc <= kcrc;
                if (k_last) begin
                    crc_on <= 0; st_cause <= 0; st_count <= {6'd0, knb};
                    if (kw) crc <= wire_of(kcrc, inv, poly32);
                end
            end
        end
    end
endmodule
