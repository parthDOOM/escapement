"""eth_tx_pair.json and eth_trx_pair.json (both copies fetch the same page) and their certificates"""
import json, sys; sys.path.insert(0, "<repo>/sw")
from pathlib import Path
from escasm import assemble_file, understudy
from escert import certify
R = Path("<repo>"); O = Path(sys.argv[1]); O.mkdir(exist_ok=True)
for n, p in (("eth_tx", "firmware/eth_tx.asm"), ("eth_trx", "fpga/tangprimer25k/eth_trx.asm")):
    a = assemble_file(R / p); i = understudy(a)
    for name, i in ((n, a), (n + "_pair", i)):
        cfg = [i.ctx_enable_mask, i.entry_pcs_packed, i.pin_owned_mask, i.pin_owner_packed, i.pin_od_mask, i.ctx_bank_mask, i.ctx_pair_mask, i.ctx_page_packed, i.ctx_span_mask, i.ctx_under_mask]
        (O / f"{name}.json").write_text(json.dumps({"name": name, "words": i.words[:max(k for k, w in enumerate(i.words) if w) + 1], "tape": {str(t): i.tape[t] for t in i.tape_used}, "cfg": cfg}))
        print(name, cfg, [str(c)[:60] for c in certify(i)], flush=True)
