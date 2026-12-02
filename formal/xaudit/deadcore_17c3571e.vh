  // esc_core_stuck_17c3571e: while stopped fq keeps its value (not now[1:0]). fq_s is the
  // mutant's fq (deadval.py); p1_fq copies fq at every edge (line 1086) and is read only as
  // the held word's index, with p1_hit (line 1276): shadowed here.
  reg [1:0] p1_fq_s;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) p1_fq_s <= 2'd0;
    else        p1_fq_s <= fq_s;
  always @(*) if (rst_n && p1_fq != p1_fq_s) assert (!p1_hit);
