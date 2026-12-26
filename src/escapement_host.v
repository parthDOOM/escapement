/*
 * escapement_host.v - host SPI interface (docs/12-HOST-PROTOCOL.md, normative).
 *
 * Copyright (c) 2026 Escapement contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * SPI mode 0, oversampled: CS_n/SCK/MOSI go through 2-flop synchronisers in the
 * core clock domain (no second clock domain; host keeps SCK high/low >= 4 clocks).
 * MOSI is sampled at each detected SCK rise; MISO advances right after the same
 * detected rise, so the host sees a stable bit for a whole SCK period.
 * Byte n of the MISO stream answers byte n-1 of the MOSI stream; byte 0 is status.
 * WRITE_TAPE/READ_TAPE reuse the IMEM word engine with mem_space = 1, and READ_DBG takes a
 * 5-bit select ({1'b0, sel[4], ctx, sel[3:0]}). WRITE_CFG takes optional bytes after the
 * ninth: 10 to 13 for pin bank B (byte 10's high nibble pairs contexts) and 14 for the
 * program pages. READ_TAPE works during a run: each word is fetched in a cycle the core
 * leaves the tape port free (tape_req until tape_gnt) and latched here; a word not fetched
 * by the time it is sent sets host error. TAPE_ACK sets the capture unit's rptr (streaming
 * capture). IMEM_PAGE selects the program-store page that WRITE_IMEM and READ_IMEM
 * address (mem_page), and WRITE_CFG byte 14 sets each context's page (ctx_page) and
 * byte 15 the contexts that span (ctx_span) and the pairs with an understudy
 * (ctx_under). CTX_SWAP asks the core to change the driver of such a pair.
 */
`default_nettype none
module escapement_host (
    input  wire         clk,
    input  wire         rst_n,
    // SPI pins (asynchronous)
    input  wire         cs_n_pin,
    input  wire         sck_pin,
    input  wire         mosi_pin,
    output wire         miso,
    // core control and configuration (held here, sampled by the core at start)
    output reg          start,
    output reg          stop,
    output reg  [3:0]   ctx_enable,
    output reg  [31:0]  entry_pcs,
    output reg  [12:0]  pin_owned,
    output reg  [25:0]  pin_owner,
    output reg  [7:0]   pin_od,
    output reg  [3:0]   ctx_bank,
    output reg  [3:0]   ctx_pair,      // pair mode: WRITE_CFG byte 10 bits 7:4
    output reg  [7:0]   ctx_page,      // WRITE_CFG byte 14
    output reg  [3:0]   ctx_span,      // WRITE_CFG byte 15
    output reg  [1:0]   ctx_under,     // WRITE_CFG byte 15 bits 5:4
    output reg  [3:0]   irq_clear,
    output reg  [3:0]   ctx_stop,      // CTX_STOP strobe, a context mask
    output reg  [3:0]   ctx_start,     // CTX_START strobe, a context mask
    output reg  [1:0]   ctx_swap,      // CTX_SWAP strobe, one bit a pair,
    output wire [4:0]   swap_v,        //          and its {cancel, n}
    output reg          imem_wpend,    // a program word written during a run waits
    input  wire         imem_wgnt,     //            ... and is written in this cycle
    input  wire         running,
    input  wire [7:0]   ctx_state,
    input  wire [3:0]   irq_pending,
    input  wire         fault_valid,
    // program memory host port (the top muxes it in while the core is stopped)
    output reg          mem_we,
    output reg  [7:0]   mem_addr,
    output reg  [1:0]   mem_page,    // IMEM_PAGE; the program store only
    output reg  [31:0]  mem_wdata,
    output reg          mem_space,   // 0 program store, 1 tape
    output wire         mem_re,      // D-29: a READ_IMEM is in progress
    input  wire [31:0]  mem_rdata,
    // tape host side: a fetch at mem_addr is wanted until the top grants a cycle
    output reg          tape_req,
    input  wire         tape_gnt,
    output reg          tape_ack,    // TAPE_ACK strobe and the new rptr
    output reg  [7:0]   tape_ack_v,
    // debug read port of the core
    output reg  [1:0]   dbg_ctx,
    output reg  [4:0]   dbg_sel,
    input  wire [31:0]  dbg_rdata,
    // mailboxes (core host side)
    output reg  [3:0]   mbx_rx_push,
    output wire [127:0] mbx_rx_data,
    input  wire [3:0]   mbx_rx_full,
    output reg  [3:0]   mbx_tx_pop,
    input  wire [127:0] mbx_tx_data,
    input  wire [3:0]   mbx_tx_empty
`ifdef ESC_HOST_CHECK
    ,
    // formal/esc_host_check.v only: the internal state the model is matched against
    output wire [113:0] chk_state
`endif
);
  localparam [7:0] C_STATUS = 8'h00, C_WRITE_IMEM = 8'h10, C_READ_IMEM = 8'h11,
                   C_WRITE_CFG = 8'h12, C_WRITE_TAPE = 8'h13, C_READ_TAPE = 8'h14,
                   C_TAPE_ACK = 8'h15,
                   C_START = 8'h20, C_STOP = 8'h21, C_CTX_STOP = 8'h22, C_CTX_START = 8'h23,
                   C_IMEM_PAGE = 8'h24, C_CTX_SWAP = 8'h25,
                   C_READ_DBG = 8'h30, C_MBX_PUSH = 8'h40, C_MBX_POP = 8'h41,
                   C_IRQ_CLEAR = 8'h50, C_CLEAR_ERR = 8'h51, C_IGNORE = 8'hFF;
  localparam [3:0] VERSION = 4'hC;                  // of the host protocol (docs/12-HOST-PROTOCOL.md)

  // ---------------------------------------------------------------- synchronisers
  reg [1:0] cs_s, sck_s, mosi_s;
  reg       sck_d;
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      cs_s   <= 2'b11;
      sck_s  <= 2'b00;
      mosi_s <= 2'b00;
      sck_d  <= 1'b0;
    end else begin
      cs_s   <= {cs_s[0], cs_n_pin};
      sck_s  <= {sck_s[0], sck_pin};
      mosi_s <= {mosi_s[0], mosi_pin};
      sck_d  <= sck_s[1];
    end
  end
  wire selected = ~cs_s[1];
  wire sck_rise = selected & sck_s[1] & ~sck_d;

  // ---------------------------------------------------------------- bit level
  reg  [2:0] bitcnt;
  reg  [6:0] rx_shift;
  reg  [7:0] tx_shift;
  wire       byte_done = sck_rise && bitcnt == 3'd7;
  wire [7:0] rx_byte   = {rx_shift, mosi_s[1]};

  reg        host_err;
  wire [7:0] status = {running, |irq_pending, fault_valid, host_err, VERSION};
  assign miso = tx_shift[7];
  assign swap_v = {tape_ack_v[5], tape_ack_v[3:0]};

  // ---------------------------------------------------------------- frame state
  reg [7:0]  cmd;
  // The program store reads for the host only while READ_IMEM runs; the first word is
  // sampled a whole SPI byte (>= 64 clocks) after its address is set, every later one 4
  // bytes after the prefetch address. Outside a read the stopped chip's macro idles.
  // The tape reads once per word instead, in the cycle tape_gnt grants, and the
  // word is held in tdata until it is sent.
  assign mem_re = (cmd == C_READ_IMEM);
  reg        gnt_d;      // the granted fetch's data is on mem_rdata this cycle
  wire [31:0] tdata;     // clock-gated, loaded only by a granted fetch
  esc_greg #(32) g_tdata (.clk(clk), .rst_n(rst_n), .en(gnt_d), .d(mem_rdata), .q(tdata));
  wire [31:0] rdat = (cmd == C_READ_TAPE) ? tdata : mem_rdata;
  wire       stale = (cmd == C_READ_TAPE) & (tape_req | gnt_d);   // not fetched yet
  reg [4:0]  idx;        // byte index within the frame, saturating at 31 (byte 15 is used)
  reg [1:0]  wcnt;       // byte position within a 32-bit word
  reg [31:0] word;       // assembled MOSI word, or MISO word being sent
  reg [1:0]  mctx;       // mailbox context

  assign mbx_rx_data = {4{word}};

  // MISO byte for the next byte slot, decided at byte_done (combinational).
  reg [7:0] next_tx;
  always @(*) begin
    next_tx = 8'h00;
    if (idx == 5'd0) begin
      if (rx_byte == C_STATUS) next_tx = ctx_state;
    end else begin
      case (cmd)
        C_STATUS: begin
          if (idx == 5'd1) next_tx = {mbx_rx_full, mbx_tx_empty};
          else if (idx == 5'd2) next_tx = {4'b0, irq_pending};
        end
        C_READ_IMEM, C_READ_TAPE, C_READ_DBG: begin
          if (idx == 5'd2) next_tx = (cmd != C_READ_DBG) ? rdat[31:24] : dbg_rdata[31:24];
          else if (idx > 5'd2) begin
            case (wcnt)
              2'd0: next_tx = word[23:16];
              2'd1: next_tx = word[15:8];
              2'd2: next_tx = word[7:0];
              default: next_tx = (cmd != C_READ_DBG) ? rdat[31:24] : 8'h00;
            endcase
          end
        end
        C_MBX_POP: begin
          if (idx == 5'd1) next_tx = {7'b0, ~mbx_tx_empty[rx_byte[1:0]]};
          else if (idx == 5'd2) next_tx = word[31:24];
          else if (idx == 5'd3) next_tx = word[23:16];
          else if (idx == 5'd4) next_tx = word[15:8];
          else if (idx == 5'd5) next_tx = word[7:0];
        end
        default: next_tx = 8'h00;
      endcase
    end
  end

  // Live reload: the buffer is free for a new word (empty, or emptied at this edge), and the
  // contexts RUNNING now (ST_RUN = 1 in each 2-bit field of ctx_state). While a word waits,
  // mem_addr is its address: a command that would move it is refused (host error).
  // The core grants a free fetch slot within four cycles while a slot owner stays out
  // of RUNNING and the run continues without a restart.
  wire       wslot   = ~imem_wpend | imem_wgnt;
  wire [3:0] ctx_run = {ctx_state[7:6] == 2'd1, ctx_state[5:4] == 2'd1,
                        ctx_state[3:2] == 2'd1, ctx_state[1:0] == 2'd1};

  // The whole frame engine sits behind one gate, open while anything in it can change: at a
  // bit of a frame, at the first edges after one and when the status byte it holds ready moves,
  // in the cycle after a strobe (which clears it), and for a tape or program access in flight.
  reg  sel_d;                                       // in a frame at the last edge
  wire en_fe = sck_rise | (~selected & (sel_d | (tx_shift != status)))
             | start | stop | mem_we | tape_ack | (|{irq_clear, ctx_stop, ctx_start, ctx_swap, mbx_rx_push, mbx_tx_pop})
             | tape_gnt | gnt_d | imem_wgnt;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) sel_d <= 1'b0; else sel_d <= selected;
  wire gc_fe, ge_fe;
  esc_cg cg_fe (.clk(clk), .en(en_fe), .gclk(gc_fe), .ge(ge_fe));
  always @(posedge gc_fe or negedge rst_n) begin
    if (!rst_n) begin
      bitcnt <= 3'd0; rx_shift <= 7'd0; tx_shift <= 8'h00;
      cmd <= C_IGNORE; idx <= 5'd0; wcnt <= 2'd0;
      host_err <= 1'b0;
      start <= 1'b0; stop <= 1'b0; irq_clear <= 4'd0;
      ctx_stop <= 4'd0; ctx_start <= 4'd0; ctx_swap <= 2'd0; imem_wpend <= 1'b0;
      mem_we <= 1'b0; mem_addr <= 8'd0; mem_space <= 1'b0;
      mbx_rx_push <= 4'd0; mbx_tx_pop <= 4'd0;
      tape_req <= 1'b0; tape_ack <= 1'b0; gnt_d <= 1'b0;
    end else if (ge_fe) begin
      // single-cycle strobes
      start <= 1'b0; stop <= 1'b0; irq_clear <= 4'd0; mem_we <= 1'b0;
      ctx_stop <= 4'd0; ctx_start <= 4'd0; ctx_swap <= 2'd0;
      mbx_rx_push <= 4'd0; mbx_tx_pop <= 4'd0; tape_ack <= 1'b0;
      // tape fetch: granted this cycle, its data arrives in the next (D-29 timing)
      gnt_d <= tape_gnt;                 // (tdata: g_tdata)
      if (tape_gnt) tape_req <= 1'b0;
      // a word was written at this edge: advance for the next one
      if (mem_we) mem_addr <= mem_addr + 8'd1;
      // a word written during a run went to the program store in this cycle
      if (imem_wgnt) begin imem_wpend <= 1'b0; mem_addr <= mem_addr + 8'd1; end

      if (!selected) begin
        bitcnt   <= 3'd0;
        idx      <= 5'd0;
        wcnt     <= 2'd0;
        cmd      <= C_IGNORE;
        tape_req <= 1'b0;
        tx_shift <= status;          // first MISO byte of the next frame
      end else if (sck_rise) begin
        bitcnt   <= bitcnt + 3'd1;
        rx_shift <= rx_byte[6:0];
        tx_shift <= byte_done ? next_tx : {tx_shift[6:0], 1'b0};
        if (byte_done) begin
          if (idx != 5'd31) idx <= idx + 5'd1;
          if (idx == 5'd0) begin
            // ------------------------------------------------ command byte
            cmd  <= rx_byte;
            wcnt <= 2'd0;
            mem_space <= (rx_byte == C_WRITE_TAPE) || (rx_byte == C_READ_TAPE);
            case (rx_byte)
              C_STATUS, C_WRITE_IMEM, C_READ_IMEM, C_WRITE_CFG, C_READ_DBG,
              C_MBX_PUSH, C_MBX_POP, C_IRQ_CLEAR, C_WRITE_TAPE, C_READ_TAPE, C_TAPE_ACK,
              C_CTX_STOP, C_CTX_START, C_IMEM_PAGE, C_CTX_SWAP: ;
              C_START: if (running) host_err <= 1'b1; else start <= 1'b1;
              C_STOP: stop <= 1'b1;
              C_CLEAR_ERR: host_err <= 1'b0;
              default: begin host_err <= 1'b1; cmd <= C_IGNORE; end
            endcase
            // WRITE_IMEM is accepted during a run (its words wait for a free slot)
            if ((rx_byte == C_WRITE_CFG || rx_byte == C_WRITE_TAPE) && running)
              host_err <= 1'b1;
          end else begin
            // ------------------------------------------------ payload bytes
            case (cmd)
              C_WRITE_IMEM, C_WRITE_TAPE: begin
                if (idx == 5'd1) begin
                  // A word waits. D-82: a refused address byte refuses the
                  // whole frame, as an unknown command does, so no later word of it is written
                  if (wslot) mem_addr <= rx_byte;
                  else begin host_err <= 1'b1; cmd <= C_IGNORE; end
                end else begin
                  wcnt <= wcnt + 2'd1;                   // (word, mem_wdata: the byte bank below)
                  if (wcnt == 2'd3) begin
                    if (!running) mem_we <= 1'b1;
                    else if (cmd == C_WRITE_IMEM && wslot) imem_wpend <= 1'b1;
                    else begin host_err <= 1'b1; cmd <= C_IGNORE; end   // the tape during a run; a word
                                                         // still waiting (and the rest of the frame)
                  end
                end
              end
              C_READ_IMEM, C_READ_TAPE: begin
                if (idx == 5'd1) begin
                  if (wslot) begin                              // read starts now
                    mem_addr <= rx_byte;
                    if (cmd == C_READ_TAPE) tape_req <= 1'b1;
                  end else begin host_err <= 1'b1; cmd <= C_IGNORE; end   // refused frame
                end else if (idx == 5'd2) begin
                  // (the first word: the byte bank)
                  if (wslot) mem_addr <= mem_addr + 8'd1;       // prefetch next
                  else host_err <= 1'b1;
                  wcnt     <= 2'd0;
                  if (stale) host_err <= 1'b1;
                  if (cmd == C_READ_TAPE) tape_req <= 1'b1;
                end else begin
                  wcnt <= wcnt + 2'd1;
                  if (wcnt == 2'd3) begin
                    if (wslot) mem_addr <= mem_addr + 8'd1; else host_err <= 1'b1;
                    if (stale) host_err <= 1'b1;
                    if (cmd == C_READ_TAPE) tape_req <= 1'b1;
                  end
                end
              end
              C_TAPE_ACK: if (idx == 5'd1) tape_ack <= 1'b1;          // (its value: the byte bank)
              // (WRITE_CFG: the byte bank)
              C_READ_DBG: begin                                      // (selects, word: the byte bank)
                if (idx == 5'd2) wcnt <= 2'd0;
                else if (idx != 5'd1 && wcnt != 2'd3) wcnt <= wcnt + 2'd1;
              end
              C_MBX_PUSH: begin                                      // (mctx, word: the byte bank)
                if (idx == 5'd5) begin
                  if (mbx_rx_full[mctx]) host_err <= 1'b1;
                  else mbx_rx_push[mctx] <= 1'b1;
                end
              end
              C_MBX_POP: begin
                if (idx == 5'd1 && !mbx_tx_empty[rx_byte[1:0]]) mbx_tx_pop[rx_byte[1:0]] <= 1'b1;
              end
              C_IRQ_CLEAR: if (idx == 5'd1) irq_clear <= rx_byte[3:0];
              // running or stopped; refused while a live word waits (its page is
              // part of its address, as for a new address byte)
              C_IMEM_PAGE: if (idx == 5'd1 && !wslot) host_err <= 1'b1;  // (mem_page: the byte bank)
              // Live reload: stop / restart contexts during a run. CTX_START refuses (host error,
              // nothing started) a context that is not enabled or is RUNNING.
              C_CTX_STOP: if (idx == 5'd1) begin
                if (running) ctx_stop <= rx_byte[3:0]; else host_err <= 1'b1;
              end
              C_CTX_START: if (idx == 5'd1) begin
                if (running && (rx_byte[3:0] & (~ctx_enable | ctx_run)) == 4'd0)
                  ctx_start <= rx_byte[3:0];
                else host_err <= 1'b1;
              end
              // pair rx_byte[4], which must have an understudy (its value: the byte bank)
              C_CTX_SWAP: if (idx == 5'd1) begin
                if (running && ctx_under[rx_byte[4]] && ctx_enable[{rx_byte[4], 1'b0}]
                    && ctx_enable[{rx_byte[4], 1'b1}]) ctx_swap[rx_byte[4]] <= 1'b1;
                else host_err <= 1'b1;
              end
              default: ;
            endcase
          end
        end
      end
    end
  end

  // ---------------------------------------------------------- the byte bank (D-74)
  // The registers written only at the edge that ends a payload byte: the assembled word,
  // the configuration, the program store's write word, the program page, the debug and
  // mailbox selects and TAPE_ACK's value. They change a few times
  // per host command, so they sit behind one clock gate, open at the only edges at which
  // the block above could assign them.
  wire en_hb = byte_done & (idx != 5'd0);
  wire gc_hb, ge_hb;
  esc_cg cg_hb (.clk(clk), .en(en_hb), .gclk(gc_hb), .ge(ge_hb));
  always @(posedge gc_hb or negedge rst_n) begin
    if (!rst_n) begin
      word <= 32'd0; mctx <= 2'd0; mem_wdata <= 32'd0; tape_ack_v <= 8'd0; mem_page <= 2'd0;
      ctx_enable <= 4'd0; entry_pcs <= 32'd0; pin_owned <= 13'd0; pin_owner <= 26'd0;
      pin_od <= 8'd0; ctx_bank <= 4'd0; ctx_pair <= 4'd0; ctx_page <= 8'd0; ctx_span <= 4'd0;
      ctx_under <= 2'd0; dbg_ctx <= 2'd0; dbg_sel <= 5'd0;
    end else if (ge_hb) begin
      case (cmd)
        C_WRITE_IMEM, C_WRITE_TAPE: if (idx != 5'd1) begin
          word <= {word[23:0], rx_byte};
          if (wcnt == 2'd3 && (!running || (cmd == C_WRITE_IMEM && wslot)))
            mem_wdata <= {word[23:0], rx_byte};
        end
        C_READ_IMEM, C_READ_TAPE:                                   // first word, then each 4th byte
          if (idx == 5'd2 || (idx != 5'd1 && wcnt == 2'd3)) word <= rdat;
        C_TAPE_ACK, C_CTX_SWAP: if (idx == 5'd1) tape_ack_v <= rx_byte;   // (one register for both)
        C_WRITE_CFG: if (!running) begin
          case (idx)
            5'd1: ctx_enable       <= rx_byte[3:0];
            5'd2: entry_pcs[7:0]   <= rx_byte;
            5'd3: entry_pcs[15:8]  <= rx_byte;
            5'd4: entry_pcs[23:16] <= rx_byte;
            5'd5: entry_pcs[31:24] <= rx_byte;
            5'd6: pin_owned[7:0]   <= rx_byte;
            5'd7: pin_owner[15:8]  <= rx_byte;
            5'd8: pin_owner[7:0]   <= rx_byte;
            5'd9: pin_od           <= rx_byte;
            // pin bank B and pair mode; a 9-byte WRITE_CFG leaves these unchanged
            5'd10: begin ctx_bank <= rx_byte[3:0]; ctx_pair <= rx_byte[7:4]; end
            5'd11: pin_owned[12:8]   <= rx_byte[4:0];
            5'd12: pin_owner[25:24]  <= rx_byte[1:0];
            5'd13: pin_owner[23:16]  <= rx_byte;
            // program pages; a 9- or 13-byte WRITE_CFG leaves it unchanged
            5'd14: ctx_page <= rx_byte;
            // span and understudies; a shorter WRITE_CFG leaves them unchanged
            5'd15: {ctx_under, ctx_span} <= rx_byte[5:0];
            default: ;
          endcase
        end
        C_READ_DBG: begin
          if (idx == 5'd1) begin
            dbg_ctx <= rx_byte[5:4];
            dbg_sel <= {rx_byte[6], rx_byte[3:0]};
          end else if (idx == 5'd2) word <= dbg_rdata;
        end
        C_MBX_PUSH: begin
          if (idx == 5'd1) mctx <= rx_byte[1:0];
          else if (idx <= 5'd5) word <= {word[23:0], rx_byte};
        end
        C_MBX_POP: if (idx == 5'd1) begin
          mctx <= rx_byte[1:0];
          word <= mbx_tx_data[32*rx_byte[1:0] +: 32];
        end
        C_IMEM_PAGE: if (idx == 5'd1 && wslot) mem_page <= rx_byte[1:0];
        default: ;
      endcase
    end
  end
`ifdef ESC_HOST_CHECK
  // {cs_s, sck_s, sck_d, mosi_s, bitcnt, rx_shift, tx_shift, host_err, cmd, idx, wcnt,
  //  word, mctx, gnt_d, tdata}: 2+2+1+2+3+7+8+1+8+5+2+32+2+1+32 = 108, padded to 114
  assign chk_state = {6'd0, cs_s, sck_s, sck_d, mosi_s, bitcnt, rx_shift, tx_shift, host_err,
                      cmd, idx, wcnt, word, mctx, gnt_d, tdata};
  // the frame engine's gate (en_fe): between frames everything a frame uses is at rest, so nothing
  // is left to clear once sel_d is low (a lemma for formal/esc_host_lemmas.vh's XL2, XL5 and XL12)
  always @(*) if (rst_n && !sel_d)
    XL17: assert (bitcnt == 3'd0 && idx == 5'd0 && wcnt == 2'd0 && cmd == C_IGNORE && !tape_req);
`endif

`ifdef FORMAL
`ifdef ESC_TAPE_CHECK
  // Y8 (esc_host.sby tape): the host's side of a tape read. A fetch granted in cycle t
  // (tape_gnt) has its word on mem_rdata during t+1 (docs/11 s.10: "A host access in cycle t
  // changes tape_rdata only from cycle t+1 on"); the host takes it at the end of t+1 and holds
  // it until its next granted fetch. With esc_core.sby tape (Y1_port: the port's data in t+1
  // is T[a] as it was during t), the word the host holds is the tape's at its grant.
  reg f_tpv = 1'b0;
  always @(posedge clk) f_tpv <= 1'b1;
  always @(posedge clk)
    if (f_tpv && rst_n && $past(rst_n)) begin
      Y8_gnt:   assert (gnt_d == $past(tape_gnt));
      if ($past(gnt_d)) Y8_latch: assert (tdata == $past(mem_rdata));
      else              Y8_hold:  assert (tdata == $past(tdata));
    end
`endif
`endif
endmodule
`default_nettype wire
