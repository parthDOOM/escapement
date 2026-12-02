  // esc_line_const_bc3559fc: pos <= 1 (not 0) after a packet's last EOP symbol (line 680).
  // pos_s (deadval.py) is the mutant's pos. pos also reaches, in every cycle, pb_c and sl_c
  // (registered as pb_q, sl_q: shadowed here) and k_s (registered as sk at a boundary:
  // shadowed), and through k_s and sk the pin-write precompute dq_vn (registered as dq_val:
  // a dirty flag). es_c depends on seg only, so es_q is the same in both.
  wire [4:0]  xa_sidx_s = ((mode == CRCM) ? el[4:0] : pos_s[4:0]) ^ {5{~c_lsb}};
  wire        xa_sbit_s = (ld & ~ldn) ? (c_lsb ? rdata[0] : rdata[31]) : buf_q[xa_sidx_s];
  wire        xa_bbyte_s = fbyte[pos_s[2:0] ^ {3{~c_lsb}}];
  wire        xa_bcrc_s = crcx[~pos_s[4:0]];
  wire        xa_pb_c_s = (es_c[2:1] == 2'b00) ? xa_bbyte_s : (es_c == 3'd2) ? xa_sbit_s : xa_bcrc_s;
  wire        xa_sl_c_s = (es_c == 3'd0) ? (pos_s[5:0] == {c_prep, 3'd7})
                        : (es_c == 3'd1) ? (pos_s[2:0] == 3'd7)
                        : (es_c == 3'd2) ? (pos_s + 13'd1 == nb)
                        : (es_c == 3'd3) ? lsbm[~pos_s[4:0]]
                        : (pos_s[1:0] == eopn);
  wire [1:0]  xa_k_s_s = t_line ? 2'd0 : (c_eopl | (pos_s[1:0] == c_eop)) ? 2'd2 : 2'd1;
  reg         pb_q_s, sl_q_s;
  reg  [1:0]  sk_s;
  // as the unit's register block: reset; nothing under lu_hold; at a start or kill neither
  // pb_q, sl_q nor sk is written; otherwise pb_q and sl_q every cycle (line 592) and sk at a
  // boundary with no op (line 656)
  always @(posedge lclk or negedge rst_n)
    if (!rst_n) begin
      pb_q_s <= 1'b0; sl_q_s <= 1'b0; sk_s <= 2'd0;
    end else if (lu_hold) begin
    end else if (start) begin
    end else if (kill) begin
    end else begin
      pb_q_s <= xa_pb_c_s; sl_q_s <= xa_sl_c_s;
      if (!anyop && tx_bnd) sk_s <= xa_k_s_s;
    end
  // pb_q and sl_q are read as pbit and s_last at a boundary (lb, crc, the segment's end):
  // they may differ only in TX after the last EOP symbol once es_q has caught up (seg 5 and
  // es_q 5), where a boundary ends the packet or inserts a stuff bit (lb = sb) and reads
  // neither; or out of TX (in PEND the first boundary uses pb0 and sl0)
  always @(*) if (rst_n && (pb_q != pb_q_s || sl_q != sl_q_s))
    assert (mode != TX || (seg == 3'd5 && es_q == 3'd5));
  // sk diverges only at the packet's closing boundary (t_end, the edge that leaves TX) and
  // the next packet's first boundary (tx_start) rewrites it: never in TX
  always @(*) if (rst_n && sk != sk_s) assert (mode != TX);
  // dq_vn with the shadows, line for line (lines 483-494)
  wire        xa_lb_n_s = due ? sb : xa_pb_c_s;
  wire        xa_lvn_s  = c_nrzi ? (xa_lb_n_s ? lv : ~lv) : xa_lb_n_s;
  wire [1:0]  xa_kn_s   = tln ? 2'd0 : xa_k_s_s;
  wire [1:0]  xa_lc_n_s = levels(sk_s, lv, cel + 3'd1, c_p0, c_p1, c_clk, c_pc);
  wire [1:0]  xa_ls_n_s = levels(xa_kn_s, xa_lvn_s, 3'd0, c_p0, c_p1, c_clk, c_pc);
  wire [7:0]  xa_dq_vn_s = (sym_n & ten) ? idle_v
                         : pins2(c_d, c_n, c_diff, sym_n ? xa_ls_n_s[1] : xa_lc_n_s[1],
                                 sym_n ? xa_ls_n_s[0] : xa_lc_n_s[0]) & claimed;
  // dq_val is loaded at every unheld edge but a start or kill (line 593) and read only as
  // drv_val with mode == TX && dq_go and no start, kill or op (the pin-write block)
  reg xa_dq_dirty;
  always @(posedge lclk or negedge rst_n)
    if (!rst_n) xa_dq_dirty <= 1'b0;
    else if (!lu_hold && !start && !kill) xa_dq_dirty <= (dq_vn != xa_dq_vn_s);
  always @(*) if (xa_dq_dirty) assert (!(!start && !kill && !anyop && mode == TX && dq_go));
