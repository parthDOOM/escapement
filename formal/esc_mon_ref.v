// esc_mon_ref.v - reference model of the bus timing monitor (formal only).
//
// Written from docs/11-SEMANTICS.md section 6.7 (and 7.8 for the reads) alone, before
// src/esc_mon.v was read. It is a second statement of the spec, not a copy of the RTL:
// it shares nothing with esc_mon.v but the port meanings it is bound to. Each piece
// below quotes the spec sentence it implements. Any change to it must cite a sentence
// of section 6.7, 7.8 or 9.
//
// Ports, in the spec's terms:
//   start  - a start pulse during this cycle: the run is initialised at this edge (9)
//   stop   - a stop pulse during this cycle: the monitor does not evaluate at this edge (9)
//   run    - this cycle is a run cycle
//   psync  - the synchronised pins during this cycle (5)
//   now    - the tick counter during this cycle (2)
//   wr     - a MON that writes the monitor commits at this edge, with a = R[rd], b = R[rs]
//
// Everything is per edge: a register here holds "the value during cycle t+1" after E_t.

`default_nettype none

module esc_mon_ref (
    input  wire        clk,
    input  wire        start,
    input  wire        stop,
    input  wire        run,
    input  wire [12:0] psync,
    input  wire [31:0] now,
    input  wire        wr,
    input  wire [31:0] wa,
    input  wire [31:0] wb,

    // State (6.7 "Rules", "Edges"): packed four rules wide, rule k in slice k.
    output reg  [12:0] prev,
    output reg  [3:0]  en,
    output reg  [15:0] fp,      // 4 bits per rule
    output reg  [7:0]  fe,      // 2 bits per rule
    output reg  [15:0] tp,
    output reg  [7:0]  te,
    output reg  [63:0] mn,      // MIN, 16 bits per rule
    output reg  [63:0] mx,      // MAX
    output reg  [3:0]  armed,
    output reg  [63:0] cnt,
    output reg  [31:0] nv,      // 8 bits per rule
    output reg         rv,      // record: valid
    output reg  [1:0]  rrule,
    output reg         rlate,
    output reg  [31:0] rtick,
    output reg  [15:0] rint,

    // Combinational, for the cycle in progress (what is evaluated at its edge).
    output wire [12:0] rise,
    output wire [12:0] fall,
    output wire [3:0]  from_e,
    output wire [3:0]  to_e,
    output wire [3:0]  early,
    output wire [3:0]  late,
    output wire [3:0]  viol,
    output wire        eval,
    output wire        take,    // the record is taken at this edge

    // 7.8 / 6.7 "Reads": what GETM sel 0, 1, 2 return to the owner during this cycle.
    output wire [31:0] rd0,
    output wire [31:0] rd1,
    output wire [31:0] rd2
);

    // "At E_t a pin p has a rise if psync[p] = 1 and prev[p] = 0 during cycle t, and a
    // fall if the reverse."
    assign rise = psync & ~prev;
    assign fall = ~psync & prev;

    // "Pins are physical pin numbers p = 0..12; 13 to 15 name no pin, and never have an
    // edge. An edge kind is 1 rise, 2 fall, 3 either, 0 none."
    wire [15:0] rise16 = {3'b000, rise};
    wire [15:0] fall16 = {3'b000, fall};

    function has_edge;
        input [3:0] p;
        input [1:0] kind;
        input [15:0] r16;
        input [15:0] f16;
        begin
            has_edge = (kind[0] & r16[p]) | (kind[1] & f16[p]);
        end
    endfunction

    // "Evaluation at every edge E_t of a run, except the stop edge (9)". A start edge
    // initialises the run instead (9 "Start", 6.7 "Start").
    assign eval = run & ~stop & ~start;

    wire [3:0] zero;
    genvar k;
    generate
        for (k = 0; k < 4; k = k + 1) begin : g_rule
            wire [3:0]  fpk  = fp[4*k +: 4];
            wire [1:0]  fek  = fe[2*k +: 2];
            wire [3:0]  tpk  = tp[4*k +: 4];
            wire [1:0]  tek  = te[2*k +: 2];
            wire [15:0] mnk  = mn[16*k +: 16];
            wire [15:0] mxk  = mx[16*k +: 16];
            wire [15:0] cntk = cnt[16*k +: 16];

            // "Rule k sees a from-edge if en and pin fp has an edge of kind fe, and a
            // to-edge likewise with tp and te."
            assign from_e[k] = en[k] & has_edge(fpk, fek, rise16, fall16);
            assign to_e[k]   = en[k] & has_edge(tpk, tek, rise16, fall16);

            // "Early: a to-edge, MIN != 0, and either armed with cnt < MIN, or a from-edge at
            //  the same E_t on another pin (fp != tp), a zero interval.
            //  Late: armed, no to-edge, MAX != 0 and cnt = MAX."
            assign zero[k]  = to_e[k] & (mnk != 16'd0) & from_e[k] & (fpk != tpk);
            assign early[k] = (to_e[k] & (mnk != 16'd0) & armed[k] & (cntk < mnk)) | zero[k];
            assign late[k]  = armed[k] & ~to_e[k] & (mxk != 16'd0) & (cntk == mxk);
            // "Either is a violation of rule k"
            assign viol[k]  = early[k] | late[k];
        end
    endgenerate

    // Step 3: "the lowest-numbered such rule"
    wire [1:0] low = viol[0] ? 2'd0 : viol[1] ? 2'd1 : viol[2] ? 2'd2 : 2'd3;

    // MON fields (6.7 table)
    wire        w_en   = wa[31];
    wire [1:0]  w_rule = wa[30:29];
    wire [3:0]  w_fp   = wa[28:25];
    wire [1:0]  w_fe   = wa[24:23];
    wire [3:0]  w_tp   = wa[22:19];
    wire [1:0]  w_te   = wa[18:17];
    wire        w_keep = wa[16];
    wire [15:0] w_min  = wa[15:0];
    wire        w_clr  = wb[31];
    wire [15:0] w_max  = wb[15:0];

    // Step 3's record is taken at this edge (see the clear rule below)
    assign take = eval & ~rv & (viol != 4'b0) & ~(wr & w_clr);

    integer j;
    always @(posedge clk) begin
        // "prev follows psync at every edge, stop edges included." At start: "prev is
        // psync during the start cycle", the same assignment.
        prev <= psync;

        if (start) begin
            // 6.7 "Start": "every rule has en = 0, armed = 0, cnt = 0, every nv is 0, the
            // record is not valid". The other fields are not named: they keep whatever
            // they held and matter only once a MON has written the rule.
            en    <= 4'b0;
            armed <= 4'b0;
            cnt   <= 64'b0;
            nv    <= 32'b0;
            rv    <= 1'b0;
        end else begin
            if (eval) begin
                for (j = 0; j < 4; j = j + 1) begin
                    // Step 1: "nv[k] grows by 1 unless it is 255."
                    if (viol[j] && nv[8*j +: 8] != 8'd255)
                        nv[8*j +: 8] <= nv[8*j +: 8] + 8'd1;
                    // Step 2: "on a from-edge, armed = 1 and cnt = 1; otherwise, if armed
                    // and there is a to-edge or a late violation, armed = 0; otherwise, if
                    // armed, cnt grows by 1 and stops at 65,535."
                    if (from_e[j]) begin
                        armed[j]        <= 1'b1;
                        cnt[16*j +: 16] <= 16'd1;
                    end else if (armed[j] && (to_e[j] || late[j])) begin
                        armed[j] <= 1'b0;
                    end else if (armed[j]) begin
                        if (cnt[16*j +: 16] != 16'hFFFF)
                            cnt[16*j +: 16] <= cnt[16*j +: 16] + 16'd1;
                    end
                end
                // Step 3: "if the record is not valid and any rule has a violation, the
                // record takes the lowest-numbered such rule: valid = 1, rule, late (1
                // for a late violation), tick = now during cycle t, and interval = that
                // rule's cnt during cycle t, or 0 for a zero interval."
                // A clear at this edge leaves the record not valid (below), and 6.7 "Reads":
                // "The record's late, rule, interval and tick are those of the last record
                // taken since reset (0 if none), valid now or not: start and clear change
                // only valid." So none is taken at a clear edge.
                if (take) begin
                    rv    <= 1'b1;
                    rrule <= low;
                    rlate <= late[low];
                    rtick <= now;
                    rint  <= zero[low] ? 16'd0 : cnt[16*low +: 16];
                end
            end

            // "MON at E_c ... applied after the evaluation above". "Unless keep, rule
            // a[30:29] takes the new fields, with armed = 0 and cnt = 0. With clear,
            // every nv is 0 and the record is not valid after E_c, including a violation
            // counted or recorded at E_c. Other bits are ignored."
            if (wr) begin
                if (!w_keep) begin
                    en[w_rule]          <= w_en;
                    fp[4*w_rule +: 4]   <= w_fp;
                    fe[2*w_rule +: 2]   <= w_fe;
                    tp[4*w_rule +: 4]   <= w_tp;
                    te[2*w_rule +: 2]   <= w_te;
                    mn[16*w_rule +: 16] <= w_min;
                    mx[16*w_rule +: 16] <= w_max;
                    armed[w_rule]       <= 1'b0;
                    cnt[16*w_rule +: 16] <= 16'd0;
                end
                if (w_clr) begin
                    nv <= 32'b0;
                    rv <= 1'b0;
                end
            end
        end
    end

    // 6.7 "Reads": "sel 0, the four counts, nv[k] in bits [8k+7:8k]; 1, the record
    // {[31] valid, [30] late, [17:16] rule, [15:0] interval}; 2, the record's tick."
    assign rd0 = nv;
    assign rd1 = {rv, rlate, 12'b0, rrule, rint};
    assign rd2 = rtick;

endmodule

`default_nettype wire
