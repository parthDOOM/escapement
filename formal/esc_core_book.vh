  // book (docs/11 9.1): when a pair's line unit is asked, when its tape cycles come, and what its understudy sees of it.
  // The group needs no fact beyond the core's own assertions: it is here because it holds with those assumed (the
  // schedule, the phase of the unit's words), and a 32-bit CRC register and end tick are nothing for PDR to find.
  // What a refused CONFIG ends (cut_lead) needs one more: a context of such a pair that runs is one that goes on (live).
  integer f_bkl;
  always @(*) if (rst_n && run) for (f_bkl = 0; f_bkl < 4; f_bkl = f_bkl + 1)
    if (und[f_bkl / 2] && c_state[2*f_bkl +: 2] == ST_RUN) assert (live[f_bkl]);
