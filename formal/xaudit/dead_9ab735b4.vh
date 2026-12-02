  // esc_line_bit_9ab735b4: nx_we becomes (PEND or TX) & ld | ldn. The shadow is nxt_q
  // under the mutant's enable, the rest of its register block as written (lines 561-566:
  // none of its other loads reads nxt_q).
  reg  [31:0] nxt_q_s;
  wire        nx_we_m = (mode == PEND || mode == TX) & ld | ldn;
  always @(posedge lclk or negedge rst_n) begin
    if (!rst_n)                   nxt_q_s <= 32'd0;
    else if (!lu_hold && nx_we_m) nxt_q_s <= rdata;
    else if (!lu_hold && rx_hand) nxt_q_s <= buf_b;
    else if (!lu_hold && rx_part) nxt_q_s <= buf_q;
  end
  // its reads (the RTL's every use of nxt_q): port_wdata in RX, which the core takes only
  // with port_we (rx_wr); and an ext transmit's bit-31 boundary, buf_q <= nxt_q (line 676,
  // exactly its condition in the register block)
  wire xa_rd_tx = !lu_hold && !start && !kill && !anyop && tx_bnd && !t_end && t_line && t_pkt
                  && eseg == 3'd2 && c_ext && pos[4:0] == 5'd31 && !s_last;
  always @(*) if (rst_n && nxt_q != nxt_q_s) assert (!rx_wr && !xa_rd_tx);
  // lemmas (proved with it): they differ only where nxt_q does not hold a word the unit will
  // use: in a packet, while the T2 model's next-word buffer is not valid (g_nxtv, which T2's
  // lemmas prove set at every ext bit-31 boundary with words left, and clear in PEND); in RX,
  // while no word waits for its write (req)
  always @(*) if (rst_n && nxt_q != nxt_q_s) begin
    assert (!(g_on && (mode == PEND || mode == TX) && g_nxtv));
    assert (!(mode == RX && req));
  end
