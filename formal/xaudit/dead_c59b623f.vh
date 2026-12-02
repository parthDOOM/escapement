  // lemmas (proved with the check):
  // - mon (original or mutant) is set only by a line bit of a transmit without diff or cells
  //   (line 664); a kill or OFF can leave it set, but only out of TX and PEND, and the next
  //   SEND clears it;
  // - the mutant keeps mon only after a sample the original cleared it at, with the timer
  //   past the sample point until the next boundary rewrites mon (or, with P = 4,095 and a
  //   fractional tick, el wrapped to 0 in the cycle ext makes that boundary), or out of TX
  //   and PEND
  always @(*) if (rst_n && (mon || mon_s))
    assert ((mode != TX && mode != PEND) || (!c_diff && c_cells == 3'd0));
  always @(*) if (rst_n && mon != mon_s)
    assert (!mon && mon_s && ((mode == TX && (el > c_S || ext)) || (mode != TX && mode != PEND)));
