// The FPGA SRAM and the IHP wrapper implement the same single-port contract.
// The proof observes one arbitrary address without changing either memory's ports.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none
module fpga_sram_contract #(
    parameter integer AW = 8
) (
    input wire          clk,
    input wire          rst_n,
    input wire [AW-1:0] addr,
    input wire          re,
    input wire          we,
    input wire [31:0]   wdata
);
    (* anyconst *) reg [AW-1:0] watched;
    wire [31:0] fpga_word, macro_word, fpga_data, macro_data;

    fpga_sram fpga (
        .clk(clk), .rst_n(rst_n), .addr(addr), .re(re), .we(we), .wdata(wdata),
        .rdata(fpga_data), .proof_addr(watched), .proof_word(fpga_word)
    );
    macro_sram asic (
        .clk(clk), .rst_n(rst_n), .addr(addr), .re(re), .we(we), .wdata(wdata),
        .rdata(macro_data), .proof_addr(watched), .proof_word(macro_word)
    );

    wire read_cycle = rst_n && re && !we;
    reg written = 1'b0;
    reg valid_result = 1'b0;
    reg past_valid = 1'b0;
    reg [31:0] last_write, last_read;
    always @(posedge clk) begin
        past_valid <= 1'b1;
        if (rst_n && we && addr == watched) begin
            written <= 1'b1;
            last_write <= wdata;
        end
        if (read_cycle) begin
            valid_result <= written && addr == watched;
            last_read <= last_write;
        end

        if (written) begin
            fpga_storage: assert (fpga_word == last_write);
            macro_storage: assert (macro_word == last_write);
        end
        if (valid_result) begin
            fpga_read: assert (fpga_data == last_read);
            macro_read: assert (macro_data == last_read);
        end
        if (past_valid && !$past(read_cycle)) begin
            fpga_hold: assert (fpga_data == $past(fpga_data));
            macro_hold: assert (macro_data == $past(macro_data));
        end

        reset_holds_result: cover (valid_result && !rst_n && re && we && addr == watched);
        overlapping_write_and_read: cover (valid_result && rst_n && re && we && addr == watched);
    end
endmodule
`default_nettype wire
