// Escapement line unit: reference model of the receive path after a bit is
// decoded (properties T4, T5, T6).
//
// Written from docs/11-SEMANTICS.md section 6.6 alone (RECV and reception,
// steps 3 to 5 of "A sample", "End of packet", "Finish", the CRC paragraph,
// the status word and the stream bit order), without reference to
// src/esc_line.v. It starts where the T3 model stops: its inputs are the
// sample strobe of step 0 and the bit decoded by step 2, the line's SE0 state,
// the configuration in force and the job events; its outputs are what the
// specification says the unit does with them.
//
//   T4  destuffing (step 3) and the sync hunt (step 4)
//   T5  storing (step 5): the buffer word, the hand-over, the tape writes
//       (address, word, cycle) and the count
//   T6  the CRC register (the CRC paragraph and step 5) and the end of the
//       job: its edge, its cause and its count (step 3, step 5, "End of
//       packet", "Finish")
//
// Timing convention: the inputs describe cycle t; the registers change at
// E_t (the clock edge that ends cycle t), as the specification's state does.
// The tape write outputs describe the access in cycle u ("a write in cycle u
// sets T[a] <= v at E_u").
//
// Revised for v3.4 (D-80): the Finish follows section 6.6's new text, a full word
// still waiting is written first and a part word after it (the change and its
// spec sentences are those of section 6.6, Finish).
//
// Not modelled here (other proofs): the strobes and the decode itself (T3),
// the receiver's start (T3), CONFIG (cfg teeth), SEND (T1, T2).

`default_nettype none

module esc_line_rx_ref (
    input  wire        clk,
    input  wire        rst,        // start or stop of the chip (section 9)
    // job events, at E_t
    input  wire        abort,      // LINE OFF, the owner faults, or any other
                                   // end "at once" (section 6.6, OFF): no
                                   // access after this cycle's
    input  wire        recv,       // a RECV completes at E_t with v
    input  wire [31:0] v,
    input  wire        start,      // the armed receiver starts: E_t0
    input  wire        other_job,  // a CONFIG, CRC or SEND job starts at E_t
    // configuration in force (stable while the unit is engaged)
    input  wire [31:0] w0,
    input  wire [31:0] w1,
    input  wire [31:0] w2,
    input  wire [31:0] w3,
    input  wire [31:0] w4,
    // cycle t is a tape cycle of the unit: an owner commit cycle
    input  wire        oslot,
    // the receiver, during cycle t
    input  wire        smp,        // a sample at tick t (bit timer or strobe)
    input  wire        early,      // that strobe was an early edge (rxs 1, both)
    input  wire        b,          // the bit step 2 decodes at that sample
    input  wire        se0,        // SE0 at the sample, after the crossover rule
    input  wire        end_se0,    // SE0 during an established SE0 wait
    input  wire        eop_j,      // the four-tick receiver's idle line state
    // the tape access in cycle t
    output wire        wr,
    output wire [7:0]  waddr,
    output wire [31:0] wdata,
    // the unit, during cycle t
    output reg         rx,         // mode RX (until the last tape write)
    output reg         act,        // the receiver is taking samples
    output reg         ended,      // E_(t-1) was the job's end edge e
    output reg  [2:0]  st_cause,   // status cause
    output reg  [13:0] st_count,   // status count, all 14 bits
    output reg  [31:0] crc,
    output reg         own,        // the status cause and count are this job's
    output reg         own_crc,    // crc is this job's (from t0: an immediate end
                                   // leaves it as it was, a value not modelled)
    // internal state, exposed for lemmas
    output reg         hunt,
    output reg         stopd,
    output reg         dec_any,
    output reg         prev1,
    output reg  [2:0]  run,
    output reg         runb,
    output reg  [13:0] cnt,
    output reg  [31:0] buf_w,
    output reg         pend,
    output reg  [31:0] pend_w,
    output reg  [7:0]  pend_a,
    output reg         fin,
    output reg  [31:0] fin_w,
    output reg  [7:0]  fin_a,
    output reg  [2:0]  noted,
    output reg         sw,
    output reg  [7:0]  swc,
    output reg  [7:0]  tk,
    output reg  [11:0] el,
    output reg  [7:0]  ra,         // RECV: buffer word a
    output reg  [4:0]  rlim,       // RECV: v[12:8]
    output wire        e_edge,     // E_t is the job's end edge e
    output wire        store_ev,   // step 5 stores the bit of this sample
    output wire        viol_ev,    // step 3 finds a stuffing violation
    output wire [13:0] lmax        // L_max
);
    // causes (status [27:25])
    localparam [2:0] C_OK = 3'd0, C_VIOL = 3'd1, C_SE0 = 3'd2, C_STUFF = 3'd3,
                     C_FULL = 3'd4, C_NOSYNC = 3'd5;

    // ---- configuration fields (table of section 6.6) ----
    wire        diff     = w0[9];
    wire        lsb      = w0[11];
    wire [2:0]  N        = w0[14:12];
    wire        any      = w0[15];
    wire        sync_skip = w0[19];
    wire [11:0] P_int    = w1[11:0];
    wire [11:0] S        = w1[31:20];
    wire [15:0] poly     = w2[15:0];
    wire        init_ones = w2[16];
    wire        hdr      = w2[18];
    wire        ext      = w2[25];
    // without ext, W3 and W4 take their legacy values
    wire [2:0]  cells    = ext ? w3[2:0] : 3'd0;
    wire [15:0] poly_hi  = w4[15:0];
    wire [1:0]  rxs_f    = ext ? w4[22:21] : 2'd0;
    wire [1:0]  rxs      = (rxs_f == 2'd3) ? 2'd0 : rxs_f;  // 3 is a bit timer too (fast_rx below)
    wire        both     = ext ? w4[24] : 1'b0;
    wire        long_f   = ext ? w4[25] : 1'b0;

    // ---- CRC ----
    wire [31:0] poly32 = ext ? {poly_hi, poly} : {poly, 16'd0};
    wire [31:0] lowbit = poly32 & (~poly32 + 32'd1);
    wire [31:0] M      = ~lowbit + 32'd1;               // -(poly32 & -poly32)
    wire [31:0] crc_start = (poly32 != 32'd0 && init_ones) ? M : 32'd0;
    function [31:0] crc_step(input [31:0] c, input bit_in);
        crc_step = {c[30:0], 1'b0} ^ ((c[31] ^ bit_in) ? poly32 : 32'd0);
    endfunction

    // ---- RECV limit: L_max = 8 * v[12:8], 256 * with long, 0 counts as 32 ----
    wire [5:0]  lim6  = (rlim == 5'd0) ? 6'd32 : {1'b0, rlim};
    wire [13:0] L_max = long_f ? {lim6, 8'd0} : {5'd0, lim6, 3'd0};
    assign lmax = L_max;

    // ---- the tape access in this cycle ----
    // A scheduled access in cycle u happens even if the job ends at E_u.
    assign wr    = (pend || fin) && oslot;
    // (v3.4 Finish) a full word still waiting goes first, the part word after it
    assign waddr = pend ? pend_a : fin_a;
    assign wdata = pend ? pend_w : fin_w;

    // ---- one sample: steps 3 to 5 ----
    // stream bit `count` of the buffer word: bit count mod 32 with lsb,
    // bit 31 - (count mod 32) without
    wire [4:0]  pos     = lsb ? cnt[4:0] : (5'd31 - cnt[4:0]);
    wire [31:0] buf_b   = buf_w | ({31'd0, b} << pos);
    wire [13:0] cnt1    = cnt + 14'd1;
    wire        word_done = (cnt1[4:0] == 5'd0);
    wire [7:0]  word_a  = ra + cnt1[12:5] - 8'd1;        // a + count/32 - 1
    wire        full    = (cnt1 == L_max);

    // step 3
    wire        chk      = (N != 3'd0) && (run == N);
    wire        stuff_b  = any ? ~runb : 1'b0;
    wire        drop     = chk && (b == stuff_b);
    wire        viol     = chk && (b != stuff_b);
    wire [2:0]  run_sat  = (run == 3'd7) ? 3'd7 : run + 3'd1;
    // "the run continues as in transmission": any = 0, a stuff 0 ends the
    // run; any = 1, the stuff bit starts a run of 1
    // "any other bit extends or restarts the run": any = 0 counts 1s;
    // any = 1 counts equal bits
    wire [2:0]  run_n  = drop ? (any ? 3'd1 : 3'd0)
                       : any ? ((run != 3'd0 && b == runb) ? run_sat : 3'd1)
                             : (b ? run_sat : 3'd0);
    // step 4: a 1 ends the sync; with rxs = 1, a 1 after a decoded 1
    wire        sync_end = b && (rxs != 2'd1 || prev1);

    // ---- silence (rxs 1 or 2) ----
    wire        strobed  = (rxs == 2'd1 || rxs == 2'd2);
    wire [12:0] P_15     = {1'b0, P_int} + {2'd0, P_int[11:1]};
    wire        quiet    = ({1'b0, el} >= P_15) || (el >= 12'd4093);
    wire        silence  = strobed && !smp && dec_any && quiet;
    wire [1:0]  el_step  = (both && rxs == 2'd1) ? 2'd2 : 2'd1;

    // end of packet's cause and count
    function [2:0] eop_cause(input h, input d, input [2:0] n, input bad_eop);
        eop_cause = (h && !d) ? C_SE0 : h ? C_NOSYNC
                  : (n == C_OK && bad_eop) ? C_VIOL : n;
    endfunction

    // Two cells may use the cell decoder or full speed's bit timer (whose settings a valid
    // configuration has).
    wire fast_rx = rxs_f == 2'd3;
    wire recv_now = cells != 3'd0 && !(cells == 3'd1 && rxs == 2'd1) && !fast_rx;

    // ---- the state ----
    // e is the end edge; at it the cause and count are set, and the finish
    // write is decided.
    reg        e_now;          // this edge ends the job
    reg [2:0]  e_cause;
    reg [13:0] e_count;
    reg        n_pend;         // pending hand-over after this edge
    reg [31:0] n_pend_w, n_buf;
    reg [7:0]  n_pend_a;
    reg [13:0] n_cnt;
    reg [31:0] n_crc;

    always @(*) begin
        e_now = 1'b0; e_cause = C_OK; e_count = cnt;
        // the write in this cycle completes the hand-over
        n_pend = pend && !oslot; n_pend_w = pend_w; n_pend_a = pend_a;
        n_buf = buf_w; n_cnt = cnt; n_crc = crc;
        if (act && !sw) begin
            if (silence) begin
                e_now = 1'b1;
                e_cause = eop_cause(hunt, dec_any, noted, 1'b0);
            end else if (smp && !se0 && !stopd) begin
                if (viol && !diff) begin
                    e_now = 1'b1; e_cause = C_VIOL;
                end else if (!viol && !drop && !hunt) begin
                    n_cnt = cnt1;
                    if (!hdr || cnt >= 14'd8) n_crc = crc_step(crc, b);
                    if (word_done) begin
                        n_pend = 1'b1; n_pend_w = buf_b; n_pend_a = word_a;
                        n_buf = 32'd0;
                    end else
                        n_buf = buf_b;
                    if (full && !diff) begin
                        e_now = 1'b1; e_cause = C_FULL;
                    end
                end
            end
            e_count = n_cnt;
        end else if (act && sw) begin
            // the SE0 wait: the first tick after s without SE0, or s + 255
            if (!end_se0 || swc == 8'd254) begin
                e_now = 1'b1;
                e_cause = eop_cause(hunt, dec_any, noted, fast_rx && !eop_j);
            end
            e_count = cnt;
        end
        if (e_cause == C_SE0) e_count = {6'd0, tk};
        else if (e_cause == C_NOSYNC) e_count = 14'd0;
    end

    // the finish (v3.4 text): first a full word still waiting (pend, at its own
    // address, in the first owner commit cycle after e); then, unless SE0 or
    // NOSYNC, the part word to T[a + floor((count - 1)/32)] (fin), in the first
    // owner commit cycle after that write, or after e if no word was waiting
    wire        part    = (e_count[4:0] != 5'd0) && e_cause != C_SE0
                          && e_cause != C_NOSYNC;
    wire [13:0] cm1     = n_cnt - 14'd1;
    wire [7:0]  fin_adr = ra + cm1[12:5];
    wire   steps  = act && !sw && smp && !se0 && !stopd;
    assign store_ev = steps && !viol && !drop && !hunt;
    assign viol_ev  = steps && viol;
    assign e_edge = !rst && !abort && !other_job
                    && (recv ? recv_now : !start && act && e_now);

    always @(posedge clk) begin
        ended <= 1'b0;
        if (rst) begin
            rx <= 0; act <= 0; own <= 0; own_crc <= 0; st_cause <= 0; st_count <= 0;
            crc <= 0; hunt <= 0; stopd <= 0; dec_any <= 0; prev1 <= 0;
            run <= 0; runb <= 0; cnt <= 0; buf_w <= 0; pend <= 0;
            pend_w <= 0; pend_a <= 0; fin <= 0; fin_w <= 0; fin_a <= 0;
            noted <= 0; sw <= 0; swc <= 0; tk <= 0; el <= 0; ra <= 0;
            rlim <= 0;
        end else if (abort) begin
            // ends any job at once; no access after this cycle's. "A job ended this way
            // sets no cause or count: the status keeps the last job, cause, count and crc
            // it had" (3.4.1 text), so own and own_crc stay: until the 3.4.1 review this
            // model stopped comparing them here.
            rx <= 0; act <= 0; pend <= 0; fin <= 0; sw <= 0;
        end else if (other_job) begin
            // (it may end a reception in its first tick, before any access: a pair's request comes a tick late, 9.1)
            own <= 0; own_crc <= 0; rx <= 0; act <= 0;
        end else if (recv) begin
            rx <= 0; act <= 0;
            ra <= v[7:0]; rlim <= v[12:8];
            // The specification starts the job's status at t0 (or here, for
            // the immediate end); in ARM the status is not checked.
            own <= recv_now; own_crc <= 0;
            if (recv_now) begin
                st_cause <= C_VIOL; st_count <= 0; ended <= 1;
            end
        end else if (start) begin
            rx <= 1; act <= 1; own <= 1; own_crc <= 1; st_cause <= C_OK; st_count <= 0;
            crc <= crc_start; hunt <= sync_skip; stopd <= 0; dec_any <= 0;
            prev1 <= 0; run <= 0; runb <= 0; cnt <= 0; buf_w <= 0;
            pend <= 0; fin <= 0; noted <= 0; sw <= 0; swc <= 0;
            tk <= 8'd1;                       // t - t0 during cycle t0 + 1
            el <= (rxs == 2'd1) ? S : 12'd1;
        end else if (act) begin
            tk <= (tk == 8'd255) ? 8'd255 : tk + 8'd1;
            cnt <= n_cnt; crc <= n_crc; buf_w <= n_buf;
            pend <= n_pend; pend_w <= n_pend_w; pend_a <= n_pend_a;
            if (n_cnt != cnt) st_count <= n_cnt;
            // the strobe timer (rxs 1 or 2)
            if (strobed && !sw) begin
                if (smp) el <= early ? 12'd1 : 12'd0;
                else if (el < 12'd4093) el <= el + {10'd0, el_step};
            end
            if (sw) begin
                swc <= swc + 8'd1;
            end else if (smp && se0) begin
                sw <= 1; swc <= 0;                     // step 1
            end else if (smp && !stopd && !silence) begin
                dec_any <= 1; prev1 <= b;              // step 2 happened
                if (viol) begin                        // step 3
                    if (diff) begin noted <= C_STUFF; stopd <= 1; end
                end else begin
                    run <= run_n; runb <= b;
                    if (!drop && hunt && sync_end) hunt <= 0;   // step 4
                    if (!drop && !hunt && full && diff) begin  // step 5
                        noted <= C_FULL; stopd <= 1;
                    end
                end
            end
            if (e_now) begin
                act <= 0; sw <= 0; ended <= 1;
                st_cause <= e_cause; st_count <= e_count;
                // pend keeps n_pend (above): a word still waiting is written first
                if (part) begin
                    fin <= 1; fin_w <= n_buf; fin_a <= fin_adr;
                end
                if (!n_pend && !part) rx <= 0;
            end
        end else if ((pend || fin) && oslot) begin
            // one write in each owner commit cycle; IDLE at the edge of the last
            if (pend) begin
                pend <= 0;
                if (!fin) rx <= 0;
            end else begin
                fin <= 0; rx <= 0;
            end
        end
    end
endmodule
