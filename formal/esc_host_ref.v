// esc_host_ref.v -- reference model of the Escapement host interface, written from
// docs/12-HOST-PROTOCOL.md (and the parts of docs/11-SEMANTICS.md it points to) alone,
// before src/escapement_host.v was read (Phase 1, 2026-11-30). Every block quotes the
// spec sentence it implements. The changes made after Phase 1 are marked M1..M7 (timing
// and ambiguities the spec leaves open, resolved as the RTL has them) and H1, H2 (places
// where the RTL differs from the spec's text, selected by the two parameters); each is
// noted with its spec sentence where it is used. Formal/verification only.
//
// Timing convention (the spec fixes the effects, not the pipeline):
//   * The pins pass through 2-flop synchronisers ("The chip oversamples CS_n, SCK and
//     MOSI through 2-flop synchronisers in the core clock domain"); a third flop of SCK
//     and CS_n gives the edge. A bit is sampled in the cycle its synchronised SCK rise
//     is seen.
//   * "The end of a byte" is the edge E_e that ends the cycle e in which its eighth bit
//     is sampled. Every effect of a byte is a register update at E_e, so a one-cycle core
//     strobe is high during cycle e+1, and decisions use the inputs during cycle e.
//   * Outputs that the spec leaves undefined carry a *_def = 0 flag; the binding does not
//     compare them.
`default_nettype none

module esc_host_ref #(
    // 0 is the spec as written (Phase 1); 1 follows the RTL, so that the rest of the
    // interface is still proved. formal/esc_host_check.sby runs both.
    parameter integer DBG_AT_DUMMY   = 1, // H2: READ_DBG's word captured at the end of the
                                          //     dummy byte (docs/12 since 3.4; 0 = the
                                          //     earlier text, "at the end of the select byte")
    parameter integer REFUSED_WRITES = 0  // H1: 0 = docs/12, a refused command's frame is
                                          //     ignored (the v3.4 RTL); 1 = the RTL before
                                          //     the fix, whose later words were still written
) (
    input  wire         clk,
    input  wire         rst_n,
    // SPI pins (raw, asynchronous to clk)
    input  wire         cs_n,
    input  wire         sck,
    input  wire         mosi,
    output wire         miso,
    output wire         miso_def,      // the MISO bit is defined by the spec
    output wire         irq_pin,
    output wire         run_pin,
    // core status (core-side inputs)
    input  wire         running,
    input  wire [7:0]   ctx_state,     // 2 bits per context, 1 = RUNNING
    input  wire [3:0]   irq_pending,
    input  wire         fault_valid,
    input  wire [3:0]   rx_full,
    input  wire [3:0]   tx_empty,
    input  wire [127:0] tx_data,       // TX mailbox heads, ctx k at [32k+31:32k]
    input  wire         slot_free,     // this cycle's fetch slot belongs to a context that is not RUNNING
    input  wire         tape_busy,
    // strobes to the core
    output reg          start,
    output reg          stop,
    output reg  [3:0]   ctx_stop,
    output reg  [3:0]   ctx_start,
    output reg  [3:0]   irq_clear,
    output reg  [3:0]   rx_push,
    output reg  [31:0]  rx_data,
    output reg  [3:0]   tx_pop,
    output reg          tape_ack,
    output reg  [7:0]   tape_ack_v,
    // configuration
    output reg  [3:0]   ctx_enable,
    output reg  [31:0]  entry_pcs,
    output reg  [12:0]  pin_owned,
    output reg  [25:0]  pin_owner,
    output reg  [7:0]   pin_od,
    output reg  [3:0]   ctx_bank,
    output reg  [3:0]   ctx_pair,
    output reg  [7:0]   ctx_page,
    output reg  [3:0]   ctx_span,
    output wire [3:0]   cfg_def,       // [0] bytes 1-9, [1] bytes 10-13, [2] byte 14, [3] byte 15
    // RTL configuration, adopted while a group is undefined (so that later decisions are
    // checked against what the core actually sees)
    input  wire [3:0]   rtl_ctx_enable,
    input  wire [31:0]  rtl_entry_pcs,
    input  wire [12:0]  rtl_pin_owned,
    input  wire [25:0]  rtl_pin_owner,
    input  wire [7:0]   rtl_pin_od,
    input  wire [3:0]   rtl_ctx_bank,
    input  wire [3:0]   rtl_ctx_pair,
    input  wire [7:0]   rtl_ctx_page,
    input  wire [3:0]   rtl_ctx_span,
    // program store port
    output wire         imem_we,
    output wire [9:0]   imem_waddr,
    output wire [31:0]  imem_wdata,
    output wire         imem_waddr_def,
    output wire         imem_re,
    output wire [9:0]   imem_raddr,
    input  wire [31:0]  imem_rdata,    // valid the cycle after imem_re
    // tape port
    output reg          tape_we,
    output reg  [7:0]   tape_waddr,
    output reg  [31:0]  tape_wdata,
    output wire         tape_re,
    output wire [7:0]   tape_raddr,
    input  wire [31:0]  tape_rdata,    // valid the cycle after tape_re
    // debug read port
    output reg  [4:0]   dbg_sel,
    output reg  [1:0]   dbg_ctx,
    input  wire [31:0]  dbg_rdata,
    // host error
    output reg          host_err,
    output reg          host_err_def,
    // the live word waiting (for the binding's checks)
    output reg          live_wait
`ifdef ESC_HOST_CHECK
    ,
    // the induction lemmas (formal/esc_host_lemmas.vh) only: the RTL state and the
    // harness's memories, matched against this model's state
    input  wire [113:0] rtl_st,
    input  wire         h_run,
    input  wire         h_wpend,
    input  wire         h_mem_we,
    input  wire         h_mem_space,
    input  wire [1:0]   h_mem_page,
    input  wire [7:0]   h_mem_addr,
    input  wire [31:0]  h_mem_wdata,
    input  wire         h_tape_req,
    input  wire [4:0]   h_dbg_sel,
    input  wire [1:0]   h_dbg_ctx,
    input  wire         h_st_v,
    input  wire [9:0]   h_st_a,
    input  wire         h_tp_v,
    input  wire [7:0]   h_tp_a,
    input  wire         h_mm_iv,
    input  wire [9:0]   h_mm_ia,
    input  wire         h_mm_tv,
    input  wire [7:0]   h_mm_ta,
    input  wire [31:0]  h_mi_k,
    input  wire [31:0]  h_mt_k,
    input  wire         h_old         // two cycles past reset
`endif
);

    // ------------------------------------------------------------------------------------
    // Command codes. "The chip reports protocol version 11."
    localparam [7:0] C_STATUS = 8'h00, C_WIMEM = 8'h10, C_RIMEM = 8'h11, C_WCFG = 8'h12,
                     C_WTAPE = 8'h13, C_RTAPE = 8'h14, C_TACK = 8'h15, C_START = 8'h20,
                     C_STOP = 8'h21, C_CSTOP = 8'h22, C_CSTART = 8'h23, C_PAGE = 8'h24,
                     C_RDBG = 8'h30, C_PUSH = 8'h40, C_POP = 8'h41, C_IRQC = 8'h50,
                     C_CLRE = 8'h51, C_NONE = 8'hFF;
    localparam [3:0] VERSION = 4'hB;

    function known_cmd(input [7:0] c);
        known_cmd = (c == C_STATUS) || (c == C_WIMEM) || (c == C_RIMEM) || (c == C_WCFG) ||
                    (c == C_WTAPE) || (c == C_RTAPE) || (c == C_TACK) || (c == C_START) ||
                    (c == C_STOP) || (c == C_CSTOP) || (c == C_CSTART) || (c == C_PAGE) ||
                    (c == C_RDBG) || (c == C_PUSH) || (c == C_POP) || (c == C_IRQC) ||
                    (c == C_CLRE);
    endfunction

    // ------------------------------------------------------------------------------------
    // Physical layer.
    // "The chip oversamples CS_n, SCK and MOSI through 2-flop synchronisers in the core
    //  clock domain (no second clock domain)."
    // "SPI mode 0 (CPOL 0, CPHA 0): MSB first; the host samples MISO and the chip samples
    //  MOSI on SCK rising edges."
    reg cs1, cs2, cs3, sk1, sk2, sk3, mo1, mo2;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            cs1 <= 1'b1; cs2 <= 1'b1; cs3 <= 1'b1;
            sk1 <= 1'b0; sk2 <= 1'b0; sk3 <= 1'b0;
            mo1 <= 1'b0; mo2 <= 1'b0;
        end else begin
            cs1 <= cs_n; cs2 <= cs1; cs3 <= cs2;
            sk1 <= sck;  sk2 <= sk1; sk3 <= sk2;
            mo1 <= mosi; mo2 <= mo1;
        end

    // "A frame is CS_n low, then one command byte, then command-specific bytes."
    wire in_frame = !cs2;
    wire rise     = in_frame && sk2 && !sk3;  // a bit is sampled
    wire bitv     = mo2;

    // "IRQ: any context IRQ pending, or a fault recorded"; "RUN: the core is running"
    assign irq_pin = (|irq_pending) | fault_valid;
    assign run_pin = running;

    // ------------------------------------------------------------------------------------
    // Frame state.
    reg [6:0] shin;          // MOSI bits of the byte in progress
    reg [2:0] nbit;          // bits of the byte in progress
    reg [4:0] nbyte;         // complete bytes of this frame (saturates at 31)
    reg [7:0] cmd;
    reg       ign;           // "an unknown command ... ignores the rest of the frame"; also
                             // a command that "is not carried out"
    reg       ign_x;         // a refused read: the rest of the frame's responses are undefined
    reg [7:0] sh_out;        // MISO byte in flight
    reg [7:0] sh_dm;         // which of its bits the spec defines
    reg [7:0] arg;           // ctx byte of MBX_PUSH
    reg [31:0] wacc;         // word being assembled (MOSI)
    reg [1:0] wph;           // bytes of the word assembled / sent so far
    reg [31:0] wout;         // word being sent (MISO)
    reg       wout_def;
    reg [3:0] cfg_n;         // WRITE_CFG bytes received this frame (saturates at 15)
    reg       wcfg_ref;      // this WRITE_CFG frame was refused at its command byte (M5)

    wire       byte_end = rise && (nbit == 3'd7);
    wire [7:0] b        = {shin, bitv};
    wire [4:0] n        = nbyte;   // index of the byte that ends (0 = command byte)

    // ------------------------------------------------------------------------------------
    // Address and page.
    // "IMEM_PAGE (0x24) selects the page that WRITE_IMEM and READ_IMEM address (0 after
    //  reset)."  "Writes addr, addr+1, ... in the host's page (v2, IMEM_PAGE; the address
    //  wraps inside the page)."
    reg [1:0] page;
    reg [7:0] addr;          // write address (WRITE_IMEM / WRITE_TAPE)
    reg       addr_def;

    // Live word: "During a run a completed word waits in the host interface and is written
    //  in the next cycle whose fetch slot belongs to a context that is not RUNNING."
    //  "the waiting word is still written where it was aimed."
    reg [9:0]  lw_addr;
    reg [31:0] lw_data;
    reg        lw_def;
    // "While stopped as in v1.6": written without waiting (a stopped core serves no fetch).
    wire lw_go = live_wait && (!running || slot_free);
    assign imem_we        = lw_go;
    assign imem_waddr     = lw_addr;
    assign imem_wdata     = lw_data;
    assign imem_waddr_def = lw_def;

    // ------------------------------------------------------------------------------------
    // Reads (READ_IMEM, READ_TAPE).
    // "A word's fetch is requested when its address is set (the address byte, then each
    //  prefetch) and must happen before the word is sent, at least one SPI byte later."
    // "READ_TAPE fetches each word in a cycle in which none of the core, the line unit and
    //  the capture unit uses the tape port (tape_busy)."
    reg       rd_tape;       // this frame reads the tape (else the program store)
    reg [7:0] raddr;
    reg       rq;            // fetch requested, not yet issued
    reg       rfly;          // fetch issued last cycle, data this cycle
    reg       rhave;         // fetched word held
    reg [31:0] rbuf;
    reg       rbuf_def;
    reg       rfly_def;
    reg       rd_bad;        // the frame's words are undefined from here on

    // "READ_IMEM ... while stopped (during a run the words read are undefined)": an IMEM
    // read is issued in any cycle, but its word is defined only when the core is stopped.
    wire r_issue = rq && (rd_tape ? !tape_busy : 1'b1);
    assign tape_re    = r_issue && rd_tape;
    assign tape_raddr = raddr;
    assign imem_re    = r_issue && !rd_tape;
    assign imem_raddr = {page, raddr};
    wire [31:0] r_data = rd_tape ? tape_rdata : imem_rdata;

    // ------------------------------------------------------------------------------------
    // MISO. "Byte n of the MISO stream is the response to byte n-1 of the MOSI stream;
    //  byte 0 of every response is the status byte."
    // "Its first bit is valid 4T after CS_n falls." "MISO changes within 4T after the SCK
    //  rising edge that ends a bit."
    assign miso     = sh_out[7];
    assign miso_def = sh_dm[7];

    // Status byte: "7 running, 6 IRQ pending on any context, 5 first-fault register valid,
    //  4 host error (sticky; see CLEAR_ERR), 3:0 protocol version: 0xB"
    wire [7:0] status = {running, |irq_pending, fault_valid, host_err, VERSION};

    wire [1:0] bctx = b[1:0];
    function [31:0] tx_word(input [127:0] d, input [1:0] k);
        tx_word = d[32*k +: 32];
    endfunction
    function is_run(input [7:0] st, input [1:0] k);
        is_run = (st[2*k +: 2] == 2'd1);
    endfunction

    // CTX_START: "during a run only, and each masked context enabled and not RUNNING,
    //  else host error and none starts"
    wire [3:0] st_run = {is_run(ctx_state, 2'd3), is_run(ctx_state, 2'd2),
                         is_run(ctx_state, 2'd1), is_run(ctx_state, 2'd0)};
    wire cstart_ok = running && ((b[3:0] & ~ctx_enable) == 4'd0) && ((b[3:0] & st_run) == 4'd0);

    reg       dbg_cap;       // capture dbg_rdata this cycle (DBG_AT_DUMMY = 0)
    reg [31:0] dbg_word;

    // cfg definedness: [0] bytes 1-9, [1] bytes 10-13, [2] byte 14, [3] byte 15
    reg [3:0] cdef;
    assign cfg_def = cdef;

    // ------------------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            shin <= 7'd0; nbit <= 3'd0; nbyte <= 5'd0; cmd <= C_NONE; ign <= 1'b0;
            ign_x <= 1'b0;
            sh_out <= 8'd0; sh_dm <= 8'd0; arg <= 8'd0; wacc <= 32'd0; wph <= 2'd0;
            wout <= 32'd0; wout_def <= 1'b0; cfg_n <= 4'd0; wcfg_ref <= 1'b0;
            page <= 2'd0; addr <= 8'd0; addr_def <= 1'b0;
            live_wait <= 1'b0; lw_addr <= 10'd0; lw_data <= 32'd0; lw_def <= 1'b0;
            rd_tape <= 1'b0; raddr <= 8'd0; rq <= 1'b0; rfly <= 1'b0; rhave <= 1'b0;
            rbuf <= 32'd0; rbuf_def <= 1'b0; rfly_def <= 1'b0; rd_bad <= 1'b0;
            dbg_cap <= 1'b0; dbg_word <= 32'd0;
            start <= 1'b0; stop <= 1'b0; ctx_stop <= 4'd0; ctx_start <= 4'd0;
            irq_clear <= 4'd0; rx_push <= 4'd0; rx_data <= 32'd0; tx_pop <= 4'd0;
            tape_ack <= 1'b0; tape_ack_v <= 8'd0;
            tape_we <= 1'b0; tape_waddr <= 8'd0; tape_wdata <= 32'd0;
            dbg_sel <= 5'd0; dbg_ctx <= 2'd0;
            host_err <= 1'b0; host_err_def <= 1'b1;
            // "Bytes 10-13 ... (0 after reset)", "Byte 14 ... (0 after reset ...)",
            // "Byte 15 ... (0 after reset)". Bytes 1-9 have no reset value in the spec.
            ctx_enable <= 4'd0; entry_pcs <= 32'd0; pin_owned <= 13'd0; pin_owner <= 26'd0;
            pin_od <= 8'd0; ctx_bank <= 4'd0; ctx_pair <= 4'd0; ctx_page <= 8'd0;
            ctx_span <= 4'd0;
            cdef <= 4'b1110;
        end else begin
            // one-cycle strobes
            start <= 1'b0; stop <= 1'b0; ctx_stop <= 4'd0; ctx_start <= 4'd0;
            irq_clear <= 4'd0; rx_push <= 4'd0; tx_pop <= 4'd0; tape_ack <= 1'b0;
            tape_we <= 1'b0;
            dbg_cap <= 1'b0;

            // undefined configuration follows the RTL's (not during a WRITE_CFG frame,
            // whose bytes the model writes itself)
            if (!cdef[0] && cmd != C_WCFG) begin
                ctx_enable <= rtl_ctx_enable; entry_pcs <= rtl_entry_pcs;
                pin_owned[7:0] <= rtl_pin_owned[7:0]; pin_owner[15:0] <= rtl_pin_owner[15:0];
                pin_od <= rtl_pin_od;
            end
            if (!cdef[1] && cmd != C_WCFG) begin
                ctx_bank <= rtl_ctx_bank; ctx_pair <= rtl_ctx_pair;
                pin_owned[12:8] <= rtl_pin_owned[12:8]; pin_owner[25:16] <= rtl_pin_owner[25:16];
            end
            if (!cdef[2] && cmd != C_WCFG) ctx_page <= rtl_ctx_page;
            if (!cdef[3] && cmd != C_WCFG) ctx_span <= rtl_ctx_span;

            // live word written
            if (lw_go) live_wait <= 1'b0;

            // read port
            if (r_issue) begin
                rq <= 1'b0; rfly <= 1'b1;
                rfly_def <= rd_tape ? 1'b1 : !running;
            end else begin
                rfly <= 1'b0;
            end
            if (rfly) begin
                rhave <= 1'b1; rbuf <= r_data; rbuf_def <= rfly_def;
            end

            // READ_DBG capture (DBG_AT_DUMMY = 0): the cycle after the select byte, for the
            // select registered at its end
            if (dbg_cap) dbg_word <= dbg_rdata;

            if (!in_frame) begin
                // "Raising CS_n ends the frame at any point; a partial word is discarded."
                nbit <= 3'd0; nbyte <= 5'd0; ign <= 1'b0; ign_x <= 1'b0; wph <= 2'd0;
                rq <= 1'b0; rhave <= 1'b0; rd_bad <= 1'b0;
                // WRITE_CFG frame lengths: "Each byte is stored as it arrives, so a frame of
                // another length writes the bytes it delivers and leaves the rest" (the bytes
                // are stored below as they end). So every group keeps its definedness: bytes
                // 10-15 have reset values, and bytes 1-9, which have none, are defined once a
                // frame has delivered all nine. "during a run: host error at the command byte,
                // nothing written" (M5): such a frame defines nothing.
                if (cmd == C_WCFG && !ign && !wcfg_ref && cs2 && !cs3 && cfg_n >= 4'd9)
                    cdef[0] <= 1'b1;
                if (cs2 && !cs3) cmd <= C_NONE;   // frame over
                cfg_n <= 4'd0;
                // the status byte, the first response byte of every frame (M1: as it is in
                // the last cycle before the frame begins)
                sh_out <= status; sh_dm <= {3'b111, host_err_def, 4'hF};
            end else if (rise) begin
                shin <= b[6:0];
                nbit <= nbit + 3'd1;
                sh_out <= {sh_out[6:0], 1'b0};
                sh_dm  <= {sh_dm[6:0], 1'b0};
                if (byte_end) begin
                    if (nbyte != 5'd31) nbyte <= nbyte + 5'd1;
                    // default: "Bytes after the end of a command's payload are ignored
                    // (response 0x00)"; "'dummy' ... its response is 0x00."
                    sh_out <= 8'h00; sh_dm <= ign_x ? 8'h00 : 8'hFF;
                    if (n == 5'd0) begin
                        // ---------------------------------------------------- command byte
                        // M6: an unknown command is held as "no command" (it is ignored)
                        cmd <= known_cmd(b) ? b : C_NONE;
                        if (!known_cmd(b)) begin
                            // "An unknown command sets host error and ignores the rest of
                            //  the frame."
                            host_err <= 1'b1; ign <= 1'b1;
                        end
                        case (b)
                        C_STATUS:
                            // "ctx_state, {rx_full[3:0], tx_empty[3:0]}, irq_pending[3:0]"
                            sh_out <= ctx_state;
                        C_START: begin
                            // "One-cycle core start pulse at the end of the command byte;
                            //  ignored (host error) while running"
                            if (running) host_err <= 1'b1;
                            else         start <= 1'b1;
                        end
                        C_STOP:
                            // "One-cycle core stop pulse"
                            stop <= 1'b1;
                        C_CLRE:
                            // "Clears host error"
                            begin host_err <= 1'b0; host_err_def <= 1'b1; end
                        C_WCFG, C_WTAPE: begin
                            // M5: "only while stopped" -- refused (host error) at the command
                            // byte during a run, as WRITE_TAPE's "else host error and no write"
                            if (running) host_err <= 1'b1;
                            wcfg_ref <= running;
                        end
                        default: ;
                        endcase
                    end else if (!ign) begin
                        // ---------------------------------------------------- payload
                        case (cmd)
                        C_STATUS: begin
                            if (n == 5'd1) sh_out <= {rx_full, tx_empty};
                            if (n == 5'd2) sh_out <= {4'd0, irq_pending};
                        end
                        C_WIMEM, C_WTAPE: begin
                            if (n == 5'd1) begin
                                // "addr, then words (4 bytes each)"
                                if (cmd == C_WIMEM && live_wait && !lw_go) begin
                                    // "a command that moves the address (READ_TAPE,
                                    //  another WRITE_IMEM), sets host error and is not
                                    //  carried out"
                                    //  ... "and the rest of its frame is ignored" (M7)
                                    host_err <= 1'b1;
                                    if (REFUSED_WRITES == 0) begin cmd <= C_NONE; ign <= 1'b1; end
                                    else addr_def <= 1'b0;   // H1: later words go elsewhere
                                end else if (cmd == C_WTAPE && live_wait && !lw_go) begin
                                    // the same rule for WRITE_TAPE, refused anyway during a
                                    // run (M5): the address does not move
                                    host_err <= 1'b1;
                                    if (REFUSED_WRITES == 0) begin cmd <= C_NONE; ign <= 1'b1; end
                                    else addr_def <= 1'b0;
                                end else begin
                                    addr <= b; addr_def <= 1'b1; wph <= 2'd0;
                                end
                            end else begin
                                // "Multi-byte values are big-endian."
                                wacc <= {wacc[23:0], b};
                                wph <= wph + 2'd1;
                                if (wph == 2'd3) begin
                                    if (cmd == C_WIMEM) begin
                                        if (live_wait && !lw_go) begin
                                            // "then a second word ... sets host error and
                                            //  is not carried out", and the rest of its
                                            //  frame is ignored (M7)
                                            host_err <= 1'b1;
                                            if (REFUSED_WRITES == 0) begin
                                                cmd <= C_NONE; ign <= 1'b1;
                                            end else addr_def <= 1'b0;
                                        end else begin
                                            live_wait <= 1'b1;
                                            lw_addr <= {page, addr};
                                            lw_data <= {wacc[23:0], b};
                                            lw_def <= addr_def;
                                        end
                                    end else begin
                                        // WRITE_TAPE: "only while stopped, else host error
                                        //  and no write"
                                        // (M7: a refused word ends the frame)
                                        if (running) begin
                                            host_err <= 1'b1;
                                            if (REFUSED_WRITES == 0) begin
                                                cmd <= C_NONE; ign <= 1'b1;
                                            end
                                        end else begin
                                            tape_we <= 1'b1; tape_waddr <= addr;
                                            tape_wdata <= {wacc[23:0], b};
                                        end
                                    end
                                    addr <= addr + 8'd1;
                                end
                            end
                        end
                        C_RIMEM, C_RTAPE: begin
                            if (n == 5'd1) begin
                                // "addr, dummy, then 4 dummy bytes per word"
                                if (live_wait && !lw_go) begin
                                    // READ_TAPE (and, by the same rule, READ_IMEM) moves the
                                    // address: host error, and the rest of the frame is
                                    // ignored, response 0x00 (M7). Before the fix what it sent
                                    // was not specified (M3)
                                    host_err <= 1'b1; ign <= 1'b1;
                                    if (REFUSED_WRITES == 0) cmd <= C_NONE;
                                    else begin ign_x <= 1'b1; sh_dm <= 8'h00; end
                                end else begin
                                    raddr <= b; rq <= 1'b1; rhave <= 1'b0;
                                    rd_tape <= (cmd == C_RTAPE); rd_bad <= 1'b0;
                                end
                            end else if (n >= 5'd2 && wph == 2'd0) begin
                                // a word is sent: the next four response bytes.
                                // M4: the word counts as fetched once it is held (data
                                // arriving in the send cycle is too late)
                                if (rhave) begin
                                    wout <= rbuf;
                                    wout_def <= rbuf_def && !rd_bad;
                                    sh_out <= rbuf[31:24];
                                    sh_dm <= {8{rbuf_def && !rd_bad}};
                                end else begin
                                    // "If a word was not fetched in time, host error is set
                                    //  and the word sent is undefined"
                                    if (cmd == C_RTAPE) host_err <= 1'b1;
                                    rd_bad <= 1'b1;
                                    wout_def <= 1'b0; sh_dm <= 8'd0;
                                end
                                // then the prefetch of the next word
                                rhave <= 1'b0; rq <= 1'b1;
                                raddr <= raddr + 8'd1;
                                wph <= 2'd1;
                            end else if (n >= 5'd3) begin
                                sh_dm <= {8{wout_def}};
                                case (wph)
                                2'd1: sh_out <= wout[23:16];
                                2'd2: sh_out <= wout[15:8];
                                default: sh_out <= wout[7:0];
                                endcase
                                wph <= wph + 2'd1;
                            end
                        end
                        C_WCFG: begin
                            // "ctx_enable, entry0, entry1, entry2, entry3, pin_owned[7:0],
                            //  pin_owner[15:8], pin_owner[7:0], pin_od, then optionally
                            //  ctx_bank (bits 3:0) and ctx_pair (bits 7:4), pin_owned[12:8],
                            //  pin_owner[25:24], pin_owner[23:16], then optionally ctx_page,
                            //  then optionally ctx_span (bits 3:0)" -- "only while stopped"
                            if (cfg_n != 4'd15) cfg_n <= cfg_n + 4'd1;
                            if (!running) case (n)
                            5'd1:  ctx_enable <= b[3:0];
                            5'd2:  entry_pcs[7:0]   <= b;
                            5'd3:  entry_pcs[15:8]  <= b;
                            5'd4:  entry_pcs[23:16] <= b;
                            5'd5:  entry_pcs[31:24] <= b;
                            5'd6:  pin_owned[7:0]   <= b;
                            5'd7:  pin_owner[15:8]  <= b;
                            5'd8:  pin_owner[7:0]   <= b;
                            5'd9:  pin_od           <= b;
                            5'd10: begin ctx_bank <= b[3:0]; ctx_pair <= b[7:4]; end
                            5'd11: pin_owned[12:8]  <= b[4:0];
                            5'd12: pin_owner[25:24] <= b[1:0];
                            5'd13: pin_owner[23:16] <= b;
                            5'd14: ctx_page         <= b;
                            5'd15: ctx_span         <= b[3:0];
                            default: ;
                            endcase
                        end
                        C_TACK: begin
                            // "sets the capture unit's rptr at the end of the byte ...
                            //  Allowed while running or stopped"
                            if (n == 5'd1) begin tape_ack <= 1'b1; tape_ack_v <= b; end
                        end
                        C_CSTOP: begin
                            // "stops the masked contexts at the end of the mask byte; during
                            //  a run only, else host error"
                            if (n == 5'd1) begin
                                if (running) ctx_stop <= b[3:0];
                                else         host_err <= 1'b1;
                            end
                        end
                        C_CSTART: begin
                            if (n == 5'd1) begin
                                if (cstart_ok) ctx_start <= b[3:0];
                                else           host_err <= 1'b1;
                            end
                        end
                        C_PAGE: begin
                            // "while a live word waits, host error and no change"
                            if (n == 5'd1) begin
                                if (live_wait && !lw_go) host_err <= 1'b1;
                                else                     page <= b[1:0];
                            end
                        end
                        C_RDBG: begin
                            // "{1'b0, sel[4], ctx[1:0], sel[3:0]}, dummy, 4 dummy" -- "The
                            // select is taken at the end of the select byte and the word at the
                            // end of the dummy byte" (H2, DBG_AT_DUMMY = 1); before 3.4 the text
                            // said "Captured at the end of the select byte" (DBG_AT_DUMMY = 0)
                            if (n == 5'd1) begin
                                dbg_sel <= {b[6], b[3:0]}; dbg_ctx <= b[5:4];
                                if (DBG_AT_DUMMY == 0) dbg_cap <= 1'b1;
                            end
                            if (n == 5'd2) begin
                                if (DBG_AT_DUMMY == 0) sh_out <= dbg_word[31:24];
                                else begin
                                    // H2: the word as the core shows it at the end of the
                                    // dummy byte, for the select registered a byte earlier
                                    dbg_word <= dbg_rdata;
                                    sh_out <= dbg_rdata[31:24];
                                end
                            end
                            if (n == 5'd3) sh_out <= dbg_word[23:16];
                            if (n == 5'd4) sh_out <= dbg_word[15:8];
                            if (n == 5'd5) sh_out <= dbg_word[7:0];
                        end
                        C_PUSH: begin
                            // "ctx, 4-byte word ... Push to that context's RX mailbox; host
                            //  error if full (word dropped)"
                            if (n == 5'd1) arg <= b;
                            if (n >= 5'd2 && n <= 5'd5) wacc <= {wacc[23:0], b};
                            if (n == 5'd5) begin
                                if (rx_full[arg[1:0]]) host_err <= 1'b1;
                                else begin
                                    rx_push <= 4'd1 << arg[1:0];
                                    rx_data <= {wacc[23:0], b};
                                end
                            end
                        end
                        C_POP: begin
                            // "ctx, dummy, 4 dummy -> valid (0x01 or 0x00), word (4 bytes)"
                            // "Pops the TX mailbox head if nonempty"
                            if (n == 5'd1) begin
                                if (!tx_empty[bctx]) begin
                                    tx_pop <= 4'd1 << bctx;
                                    // M2: the head as it is in the decision cycle
                                    wout <= tx_word(tx_data, bctx);
                                    sh_out <= 8'h01;
                                    wout_def <= 1'b1;
                                end else begin
                                    // the word after valid 0x00 is not specified
                                    sh_out <= 8'h00;
                                    wout_def <= 1'b0;
                                end
                            end
                            if (n >= 5'd2 && n <= 5'd5) sh_dm <= {8{wout_def}};
                            if (n == 5'd2) sh_out <= wout[31:24];
                            if (n == 5'd3) sh_out <= wout[23:16];
                            if (n == 5'd4) sh_out <= wout[15:8];
                            if (n == 5'd5) sh_out <= wout[7:0];
                        end
                        C_IRQC: begin
                            // "Clears irq_pending for the masked contexts"
                            if (n == 5'd1) irq_clear <= b[3:0];
                        end
                        default: ;
                        endcase
                    end
                end
            end
        end
    end

`ifdef ESC_HOST_CHECK
`include "esc_host_lemmas.vh"
`endif
endmodule

`default_nettype wire
