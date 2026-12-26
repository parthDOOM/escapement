// tb_line_rx_tail.v - v3.4 (D-80) directed check of the line unit: a receive that ends within three
// ticks of a word's last bit, before the owner's commit cycle writes that word. Self-checking;
// test/line/run.py runs it after the lockstep seeds ("rx tail directed: ... errors").
//
// From the two reproducers of the receive bug fixed in 3.4 (D-80), which found the
// loss in v3.3 and printed what was written; here they check what docs/11 sec. 6.6 says must
// be written, in each of the four phases against the owner's commit cycles (now = 3 mod 4):
//   case 1 (drop): external clock, N = 1: 31 zeros and a 1 complete word 0 (0x80000000), then
//          a 1 where the stuff 0 must be (VIOL, count 32). T[0x40] must become 0x80000000.
//   case 2 (two): cell decoder, two cells, P_int 2, S 1, diff: 32 alternating bits complete word
//          0 (0x55555555), bit 33 (a 1) arrives a tick later, then SE0 ends the job (OK, count
//          33). T[0x40] must become 0x55555555 and T[0x41] 0x00000001 (the part word).
// In both, every write lands in an owner commit cycle and the unit ends IDLE. (exclusion audit 3.4, 12-01:
// the mutants esc_line_bit_630fa17c and esc_line_not_93388b7a of the receive fix (D-80) passed every suite;
// the random lockstep reaches this window too rarely.)
`timescale 1ns/1ps
`default_nettype none
module tb_line_rx_tail;
  reg clk = 0, rst_n = 1;
  reg [31:0] now; reg [7:0] view, owns;
  reg start, kill, op_cfg, op_recv;
  reg [29:0] opv;
  reg [31:0] mem [0:255];
  reg [31:0] rdata;
  wire owned, conf, engaged, busy, flt_owner, flt_config, port, port_we, drv_oe, send_rd, e_ld;
  wire [1:0] owner; wire [2:0] mode; wire [7:0] claimed, port_addr, rel_m, drv_m, drv_val;
  wire [31:0] status, port_wdata, aux_o;
  esc_line dut (
    .clk(clk), .rst_n(rst_n), .start(start), .now(now[1:0]), .view(view), .view_h(view), .owns(owns),
    .op_send(1'b0), .op_off(1'b0), .op_recv(op_recv), .op_crc(1'b0), .op_cfg(op_cfg),
    .op_ctx(2'd0), .op_v(opv), .line_ret(1'b0), .halt_done(1'b0), .kill(kill), .pair(1'b0), .acc_q(1'b0), .port_nx(), .raw_o(), .rdata(rdata),
    .owned(owned), .owner(owner), .sel(), .conf(conf), .claimed(claimed), .engaged(engaged),
    .busy(busy), .status(status), .aux_sel(2'd2), .aux_in(32'd0), .aux_o(aux_o), .e_ld(e_ld),
    .mode(mode), .flt_owner(flt_owner), .flt_config(flt_config), .send_rd(send_rd),
    .port(port), .port_we(port_we), .port_addr(port_addr), .port_wdata(port_wdata),
    .rel_m(rel_m), .drv_m(drv_m), .drv_val(drv_val), .drv_oe(drv_oe));

  integer d, k, i, checks, errors;
  // one cycle: inputs are set by the caller; the edge E_now follows. The tape is a model:
  // a read gives its word in the next cycle, a write lands at the edge.
  task cyc;
    begin
      #1;
      if (port && port_we && now[1:0] != 2'd3) begin
        errors = errors + 1;
        $display("rx tail: write outside the owner's commit cycle, t=%0d", now);
      end
      #4 clk = 1;
      if (port && !port_we) rdata <= mem[port_addr];
      else if (op_cfg) rdata <= mem[opv[7:0]];
      if (port && port_we) mem[port_addr] <= port_wdata;
      #5 clk = 0;
      start = 0; op_cfg = 0; op_recv = 0;
      now = now + 1;
    end
  endtask
  task check(input ok, input [8*48-1:0] what);
    begin
      checks = checks + 1;
      if (!ok) begin errors = errors + 1; $display("rx tail: case %0s, phase %0d: FAILED", what, d); end
    end
  endtask
  // reset, start, CONFIG at the block 0x10 (owner 0), RECV of word 0x40, then the phase
  task setup(input [31:0] w0, input [31:0] w1, input [31:0] w3, input [31:0] w4, input [7:0] idle);
    begin
      for (i = 0; i < 256; i = i + 1) mem[i] = 32'h0;
      mem[8'h40] = 32'hDEADBEEF; mem[8'h41] = 32'hDEADBEEF;
      mem[8'h10] = w0; mem[8'h11] = w1; mem[8'h12] = 32'd1 << 25; mem[8'h13] = w3; mem[8'h14] = w4;
      view = idle; owns = 8'h07; kill = 0; op_cfg = 0; op_recv = 0; opv = 0; rdata = 0;
      start = 0; now = 0;
      #1 rst_n = 0; #4 rst_n = 1;
      start = 1; cyc; now = 0;
      while (now[1:0] != 2'd3) cyc;                     // owner 0 commits when now = 3 mod 4
      op_cfg = 1; opv = 30'h10; cyc;
      for (i = 0; i < 20; i = i + 1) cyc;
      check(conf && !flt_owner && !flt_config, "config");
      while (now[1:0] != 2'd3) cyc;
      op_recv = 1; opv = 30'h40; cyc;                   // RECV: word 0x40, limit 256 bits
    end
  endtask
  // case 1: the clock pin n = 1, the data pin r = 2
  task bit_clk(input b);
    begin
      view = 8'h00; cyc;                                // n low
      view = {5'd0, b, 1'b1, 1'b0}; cyc;                // n rises: a strobe, x = b
    end
  endtask
  // case 2: x = view[0] = b and n = view[1] = !b (diff)
  task lvl(input b); begin view = {6'd0, ~b, b}; cyc; end endtask

  initial begin
    checks = 0; errors = 0;
    for (d = 0; d < 4; d = d + 1) begin                 // case 1
      // W0: n 1, r 2, LSB first, N = 1; W1: S 4, P_int 8; one cell; W4: rxs 2 (external clock)
      setup((32'd1 << 3) | (32'd2 << 6) | (32'd1 << 11) | (32'd1 << 12), (32'd4 << 20) | 32'd8,
            32'd0, 32'd2 << 21, 8'h00);
      for (i = 0; i < d; i = i + 1) cyc;                // the phase
      for (k = 1; k <= 31; k = k + 1) bit_clk(1'b0);
      bit_clk(1'b1);                                    // bit 32: the word completes
      bit_clk(1'b1);                                    // a 1 where the stuff 0 must be: VIOL
      for (i = 0; i < 12; i = i + 1) begin view = 8'h00; cyc; end
      check(mem[8'h40] == 32'h80000000, "1 word");
      check(mem[8'h41] == 32'hDEADBEEF, "1 nothing after");
      check(mode == 3'd0 && status[27:25] == 3'd1 && aux_o[13:0] == 14'd32, "1 end");
    end
    for (d = 0; d < 4; d = d + 1) begin                 // case 2
      // W0: d 0, n 1, diff, LSB first; W1: S 1, P_int 2; two cells; W4: rxs 1 (cell decoder)
      setup((32'd1 << 3) | (32'd1 << 9) | (32'd1 << 11), (32'd1 << 20) | 32'd2, 32'd1, 32'd1 << 21, 8'h01);
      for (i = 0; i < 2 + d; i = i + 1) lvl(1'b1);    // idle, and the phase
      lvl(1'b0);                                        // the start t0
      for (k = 1; k <= 32; k = k + 1) lvl(k % 2);       // bits 1..32: the word completes
      lvl(1'b1);                                        // bit 33: a part word
      view = 8'h00; cyc;                                // an edge into SE0
      for (i = 0; i < 12; i = i + 1) lvl(1'b1);         // SE0 ends: the job ends
      check(mem[8'h40] == 32'h55555555, "2 word");
      check(mem[8'h41] == 32'h00000001, "2 part word");
      check(mode == 3'd0 && status[27:25] == 3'd0 && aux_o[13:0] == 14'd33, "2 end");
    end
    $display("rx tail directed: %0d checks, %0d errors", checks, errors);
    $finish;
  end
endmodule
`default_nettype wire
