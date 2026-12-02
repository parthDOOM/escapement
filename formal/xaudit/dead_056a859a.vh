  // lv also feeds dq_val (dq_vn through lvn and lc_n), loaded at every unheld edge outside
  // start and kill (the registers' else branch); dq_val is read only as drv_val, with
  // mode == TX && dq_go and no start, kill or op (the pin-write block). Dirty: loaded while
  // lv and its shadow differed (conservative: as if any difference reached dq_val).
  reg xa_dq_dirty;
  always @(posedge lclk or negedge rst_n)
    if (!rst_n) xa_dq_dirty <= 1'b0;                  // reset loads a constant
    else if (!lu_hold && !start && !kill) xa_dq_dirty <= (lv != lv_s);
  always @(*) if (xa_dq_dirty) assert (!(!start && !kill && !anyop && mode == TX && dq_go));
