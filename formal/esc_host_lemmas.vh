// esc_host_lemmas.vh -- induction lemmas XL1..XL16 for X1..X10 (XL17 is in src/escapement_host.v) (formal/esc_host_check.sby),
// included at the end of esc_host_ref under `ESC_HOST_CHECK`. Not part of the model's
// semantics: each lemma says that a piece of the model's state is the RTL's state (the two
// run in lockstep: the same synchronisers, the same byte ends), so that the X properties are
// k-inductive. A lemma is only an invariant; the X properties are the claims.
    wire [31:0] u_tdata = rtl_st[31:0];
    wire        u_gnt_d = rtl_st[32];
    wire [1:0]  u_mctx  = rtl_st[34:33];
    wire [31:0] u_word  = rtl_st[66:35];
    wire [1:0]  u_wcnt  = rtl_st[68:67];
    wire [4:0]  u_idx   = rtl_st[73:69];
    wire [7:0]  u_cmd   = rtl_st[81:74];
    wire        u_err   = rtl_st[82];
    wire [7:0]  u_tx    = rtl_st[90:83];
    wire [6:0]  u_rx    = rtl_st[97:91];
    wire [2:0]  u_bit   = rtl_st[100:98];
    wire [1:0]  u_mosi  = rtl_st[102:101];
    wire        u_sckd  = rtl_st[103];
    wire [1:0]  u_sck   = rtl_st[105:104];
    wire [1:0]  u_cs    = rtl_st[107:106];

    function [31:0] l_mi(input [9:0] a); l_mi = h_mi_k ^ {2'b0, a, a, a}; endfunction
    function [31:0] l_mt(input [7:0] a); l_mt = h_mt_k ^ {a, a, a, a};    endfunction

    wire l_wr   = (cmd == C_WIMEM) || (cmd == C_WTAPE);
    wire l_rd   = ((cmd == C_RIMEM) || (cmd == C_RTAPE)) && !ign;
    wire l_rdok = l_rd && !rd_bad && (nbyte >= 5'd2);

    always @(*) if (rst_n) begin
        // XL1 the synchronisers
        XL1: assert (u_cs == {cs2, cs1} && u_sck == {sk2, sk1} && u_sckd == sk3 &&
                     u_mosi == {mo2, mo1});
        // XL2 bit and byte counters, the MOSI shift register, the command
        XL2: assert (u_bit == nbit && u_rx == shin && u_idx == nbyte && u_cmd == cmd);
        // XL3 the MISO shift register, wherever the model defines it (implies X1 in every
        // cycle, not only in the host's sampling window)
        XL3: assert (((u_tx ^ sh_out) & sh_dm) == 8'd0);
        // XL4 host error
        if (host_err_def) XL4: assert (u_err == host_err);
        // XL5 what makes the model ignore a frame
        if (ign) XL5a: assert (cmd == C_NONE || ign_x);
        if (REFUSED_WRITES == 0) XL5e: assert (!ign_x);     // a refused frame sends 0x00
        if (in_frame && nbyte == 5'd0) XL5c: assert (!ign && !ign_x && cmd == C_NONE && !rd_bad && wph == 2'd0);
        if (in_frame && nbyte == 5'd1) XL5d: assert (u_wcnt == 2'd0 && wph == 2'd0);
        if (ign_x) XL5b: assert (ign && host_err && (cmd == C_RIMEM || cmd == C_RTAPE));
        // XL6 page, debug select
        XL6: assert (page == h_mem_page && dbg_sel == h_dbg_sel && dbg_ctx == h_dbg_ctx);
        // XL7 the configuration is the RTL's in every cycle
        XL7: assert (ctx_enable == rtl_ctx_enable && entry_pcs == rtl_entry_pcs &&
                     pin_owned == rtl_pin_owned && pin_owner == rtl_pin_owner &&
                     pin_od == rtl_pin_od && ctx_bank == rtl_ctx_bank &&
                     ctx_pair == rtl_ctx_pair && ctx_page == rtl_ctx_page &&
                     ctx_span == rtl_ctx_span && ctx_under == rtl_ctx_under);
        // XL8 the live word: waiting exactly when the RTL's waits (or, stopped, is written)
        if (h_run)  XL8a: assert (live_wait == h_wpend);
        if (!h_run) XL8b: assert (live_wait == ((h_mem_we && !h_mem_space) || h_wpend));
        if (live_wait) XL8c: assert (lw_data == h_mem_wdata);
        if (live_wait && lw_def) XL8d: assert (lw_addr == {h_mem_page, h_mem_addr});
        if (tape_we) XL8e: assert (h_mem_we && h_mem_space && tape_waddr == h_mem_addr &&
                                   tape_wdata == h_mem_wdata);
        if (h_mem_we) XL8f: assert (!h_run && (live_wait || tape_we));
        // XL9 a write frame: word assembly and the address
        if (l_wr && nbyte >= 5'd2 && !ign) begin
            XL9a: assert (wph == u_wcnt);
            if (wph >= 2'd1) XL9b: assert (wacc[7:0]  == u_word[7:0]);
            if (wph >= 2'd2) XL9c: assert (wacc[15:0] == u_word[15:0]);
            if (wph == 2'd3) XL9d: assert (wacc[23:0] == u_word[23:0]);
            if (addr_def && !(cmd == C_WTAPE && running)) XL9e: assert (addr == h_mem_addr + {7'd0, live_wait || tape_we});
            if (addr_def && cmd == C_WTAPE) XL9f: assert (!live_wait);
            if (!running) XL9h: assert (addr_def);      // only a run refuses an address
            if (nbyte <= 5'd30) XL9g: assert (wph == nbyte[1:0] - 2'd2);
        end
        // XL10 MBX_PUSH: its context and word
        if (cmd == C_PUSH && nbyte >= 5'd2) XL10a: assert (arg[1:0] == u_mctx);
        if (cmd == C_PUSH && nbyte == 5'd3) XL10b: assert (wacc[7:0]  == u_word[7:0]);
        if (cmd == C_PUSH && nbyte == 5'd4) XL10c: assert (wacc[15:0] == u_word[15:0]);
        if (cmd == C_PUSH && nbyte == 5'd5) XL10d: assert (wacc[23:0] == u_word[23:0]);
        if (cmd == C_PUSH && nbyte >= 5'd6) XL10e: assert (wacc == u_word);
        if (rx_push != 4'd0) XL10f: assert (rx_data == u_word);
        // XL11 a read frame: the address, the space, the word counter, no live word
        if (l_rd && nbyte >= 5'd2) begin
            XL11a: assert (raddr == h_mem_addr && rd_tape == h_mem_space && !live_wait);
            XL11b: assert (rd_tape == (cmd == C_RTAPE));
            if (nbyte >= 5'd3) XL11c: assert (wph == u_wcnt + 2'd1);
            if (nbyte >= 5'd3 && wout_def) XL11d: assert (wout == u_word);
        end
        if (l_rd && nbyte <= 5'd2) XL11e: assert (wph == 2'd0 && u_wcnt == 2'd0 && !rd_bad);
        if (l_rd && rd_tape && rd_bad) XL11f: assert (host_err);
        // XL12 the tape fetch: request, data in flight, word held
        if (l_rdok && rd_tape) begin
            XL12a: assert (rq == h_tape_req && rfly == u_gnt_d);
            XL12b: assert (rhave == (!rq && !rfly));
            if (rfly)  XL12c: assert (h_mm_tv && h_mm_ta == raddr && h_tp_v && h_tp_a == raddr);
            if (rhave) XL12d: assert (rbuf == u_tdata && rbuf == l_mt(raddr) && rbuf_def);
        end
        if (l_rd && rd_tape && nbyte >= 5'd2 && rq) XL12e: assert (h_tape_req);
        if (in_frame && !(((cmd == C_RIMEM) || (cmd == C_RTAPE)) && nbyte >= 5'd2))
            XL12f: assert (!rq && !h_tape_req);
        // XL13 the program-store read (stopped): the store reads at the host's address
        // from the bit after each byte end on
        if (l_rdok && !rd_tape && !running) begin
            if (nbit != 3'd0) XL13a: assert (h_st_v && h_st_a == {h_mem_page, h_mem_addr});
            if (rfly)  XL13b: assert (h_mm_iv && h_mm_ia == {page, raddr} && rfly_def);
            if (rhave) XL13c: assert (rbuf == l_mi({page, raddr}) && rbuf_def);
            XL13d: assert (rhave || rq || rfly);
        end
        // XL15 the run strobes come only from their own command byte (so the run flag
        // cannot change inside another command's frame)
        if (start) XL15a: assert (cmd == C_START && nbyte == 5'd1 && in_frame);
        if (stop)  XL15b: assert (cmd == C_STOP && nbyte == 5'd1 && in_frame);
        // XL13e a program-store read during a run defines no word (the run flag cannot
        // change inside the frame, XL15)
        if (l_rd && !rd_tape && running && nbyte >= 5'd2) XL13e: assert (!(rhave && rbuf_def) && !(wout_def && nbyte >= 5'd3) &&
                                                       !(rfly && rfly_def));
        // XL16 the memory space follows the command from its command byte on
        if (in_frame && nbyte != 5'd0 && !ign)
            XL16: assert (h_mem_space == ((cmd == C_WTAPE) || (cmd == C_RTAPE)));
        // XL14 READ_DBG and MBX_POP words
        if (cmd == C_RDBG && nbyte >= 5'd3 && DBG_AT_DUMMY != 0) XL14a: assert (dbg_word == u_word);
        if (cmd == C_POP && nbyte >= 5'd2 && wout_def) XL14b: assert (wout == u_word);
`ifndef H_SPEC_COVER
        cover (l_rdok && rd_tape && rhave && running);   // a tape word fetched during a run
`endif
        if (cmd == C_RDBG) XL14c: assert (u_wcnt == ((nbyte <= 5'd3) ? 2'd0 :
                                                     (nbyte >= 5'd6) ? 2'd3 : nbyte[1:0] - 2'd3));
    end
