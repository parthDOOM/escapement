  // Lemmas for R1 (esc_core.v, `// R1`), proved with it in one task by split_core.py (LEMMAS).
  // 3.4.2: at the edge where context k restarts, its pins release. R1 then needs that no DRIVE of
  // k retires at that edge: k is not RUNNING, and a context that is not RUNNING has an empty
  // event FIFO (a HALT waits for it to drain; a fault, a stop and a context stop empty it).
  // Alone, ABC's pdr was still searching for them after 3 h (24 s on 3.4.1, whose restart
  // released no pin).
  integer f_l1k;
  always @(*) if (rst_n) for (f_l1k = 0; f_l1k < 4; f_l1k = f_l1k + 1) begin
    if (c_state[2*f_l1k +: 2] != ST_RUN) assert (c_cnt[3*f_l1k +: 3] == 3'd0);
    if (rs_pend[f_l1k]) assert (c_state[2*f_l1k +: 2] != ST_RUN);
  end
