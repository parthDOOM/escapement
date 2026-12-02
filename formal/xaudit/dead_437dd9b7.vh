  // rb also reaches dq_val in any mode: lb_n = due ? sb : pb_c, sb = c_any & ~rb, and dq_vn
  // reads lb_n (through lvn and ls_n); due needs rn >= c_stf > 0. In ARM, rn counts idle
  // periods (not a stuffing run), so rb can differ there with due set. dq_val is read only
  // as drv_val, with mode == TX && dq_go and no start, kill or op. Dirty: loaded while rb
  // and its shadow differed and due was set (only then does dq_vn read rb).
  reg xa_dq_dirty;
  always @(posedge lclk or negedge rst_n)
    if (!rst_n) xa_dq_dirty <= 1'b0;
    else if (!lu_hold && !start && !kill) xa_dq_dirty <= (rb != rb_s) & due;
  always @(*) if (xa_dq_dirty) assert (!(!start && !kill && !anyop && mode == TX && dq_go));
