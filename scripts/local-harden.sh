#!/usr/bin/env bash
# Local harden that reproduces the CI gds job (tt-gds-action@ttihp27a = df73a1e) inside WSL/Linux,
# using every local core instead of a CI runner's (4 vCPU on a public repository, 2 on a
# private one: scripts/ci_budget.py; docs/05-TOOLCHAIN.md, D-23).
#
#   scripts/local-harden.sh [--tag NAME] [--to STEP_ID] [KEY=JSON_VALUE ...]
#
# Same inputs as CI (FLOW=ttihp27a, the default from v2.0: the March 2027 shuttle's release):
# tt-support-tools main bd9a819 (the action's default tools-ref is main; pinned here; 3.4 signed off on 0922544),
# LibreLane 3.1.0.dev4 (the action's default for cmos5l) in its official container
# (--dockerized), IHP-Open-PDK 89d42ee fetched by ciel (LibreLane 3.1.0.dev4's pdk_hashes.yaml;
# also the action's precheck and GL-test PDK). FLOW=pre: the pre-release inputs v1.2-v1.6 were
# signed off on (tools d66cf17, IHP-Open-PDK 2bbec755, LibreLane 3.1.0.dev3). KEY=VALUE pairs patch the merged LibreLane config
# for experiments only, e.g.  scripts/local-harden.sh --tag hold PL_RESIZER_HOLD_SLACK_MARGIN=0.05
# --to stops after a step, e.g. --to OpenROAD.ResizerTimingPostCTS for a quick A/B of
# placement, CTS, power and hold repair (~10 min) without routing.
# Results: runs/<tag>/ (gitignored); metrics summary printed at the end.
set -euo pipefail

FLOW="${FLOW:-ttihp27a}"
EDA="${EDA:-$HOME/eda}"
export PDK=ihp-sg13cmos5l
case "$FLOW" in
  pre)        # the pre-release cmos5l branches v1.2-v1.6 were signed off on
    TOOLS_REF=d66cf179e7bc4d296362ab7e2e3b344dc3c4f665
    PDK_REV=2bbec755dc67ca3db0261c3d6163e15735d66710
    LIBRELANE=3.1.0.dev3
    export PDK_ROOT="${PDK_ROOT:-$EDA/pdk-ihp-$PDK_REV}"
    VENV="$EDA/harden-venv"
    TT_PDK_ARGS=(--ihp)
    LL_PDK_ARGS=(--pdk ihp-sg13cmos5l --manual-pdk) ;;
  ttihp27a)   # the shuttle's release
    TOOLS_REF=bd9a8196a1fbf380955e639ff566b0218d6208c7
    PDK_REV=89d42ee6d2fd9b50b86a1aada6fee6673c3e6008
    LIBRELANE=3.1.0.dev4
    export PDK_ROOT="${PDK_ROOT:-$EDA/pdk-ciel}"
    VENV="$EDA/harden-venv-ttihp27a"
    TT_PDK_ARGS=(--pdk ihp-sg13cmos5l)
    LL_PDK_ARGS=(--pdk ihp-sg13cmos5l) ;;
  *) echo "FLOW must be pre or ttihp27a" >&2; exit 2 ;;
esac

cd "$(dirname "$0")/.."
TAG=wokwi
if [[ "${1:-}" == "--tag" ]]; then TAG="$2"; shift 2; fi
TO=()
if [[ "${1:-}" == "--to" ]]; then TO=(--to "$2"); shift 2; fi

# --- tools (same checkout path as the action: ./tt)
if [[ ! -d tt/.git ]] || [[ "$(git -C tt rev-parse HEAD)" != "$TOOLS_REF" ]]; then
  rm -rf tt
  git init -q tt
  git -C tt fetch -q --depth 1 https://github.com/TinyTapeout/tt-support-tools "$TOOLS_REF"
  git -C tt checkout -q FETCH_HEAD
fi

# --- PDK: pre = the same script logic as tt-gds-action install_sg13cmos5l.sh;
# ttihp27a = LibreLane's ciel fetches PDK_REV into PDK_ROOT on its first run (checked after)
if [[ "$FLOW" == pre && ! -f "$PDK_ROOT/ihp-sg13cmos5l/SOURCES" ]]; then
  mkdir -p "$PDK_ROOT"
  git -C "$PDK_ROOT" init -q
  git -C "$PDK_ROOT" fetch -q --depth 1 https://github.com/IHP-GmbH/IHP-Open-PDK.git "$PDK_REV"
  git -C "$PDK_ROOT" checkout -q FETCH_HEAD
  echo "IHP-Open-PDK $PDK_REV" > "$PDK_ROOT/ihp-sg13cmos5l/SOURCES"
fi

# --- python env (tt requirements + pinned LibreLane)
if [[ ! -x "$VENV/bin/python" ]]; then
  # CI uses Python 3.11 (actions/setup-python); reuse the 3.11 from scripts/setup-wsl.sh.
  "$EDA/venv/bin/python3.11" -m venv "$VENV"
  "$VENV/bin/pip" install -q -r tt/requirements.txt "librelane==$LIBRELANE"
fi
# shellcheck disable=SC1091
source "$VENV/bin/activate"

./tt/tt_tool.py --create-user-config "${TT_PDK_ARGS[@]}"

# --- local overrides: all cores, plus any experiment keys
python3 - "$@" <<'EOF'
import json, os, sys
p = "src/config_merged.json"
c = json.load(open(p))
c["OPENROAD_THREADS"] = os.cpu_count()
for kv in sys.argv[1:]:
    k, v = kv.split("=", 1)
    try:
        c[k] = json.loads(v)
    except json.JSONDecodeError:
        c[k] = v
    print(f"override {k} = {c[k]!r}")
json.dump(c, open(p, "w"), indent=2)
EOF

rm -rf "runs/$TAG"
mkdir -p "runs/$TAG"           # LibreLane requires --force-run-dir to exist (tt_tool does the same)
start=$(date +%s)
python -m librelane --pdk-root "$PDK_ROOT" --docker-no-tty --dockerized \
  "${LL_PDK_ARGS[@]}" \
  --run-tag "$TAG" --force-run-dir "runs/$TAG" "${TO[@]}" src/config_merged.json
echo "harden wall time: $(( ($(date +%s) - start) / 60 )) min"
# the PDK the run used must be the one this flow names (pre: a git checkout at PDK_ROOT;
# ttihp27a: ciel's versioned tree, PDK_ROOT/ciel/ihp-sg13/versions/<rev>, the one LibreLane uses)
grep -qs "$PDK_REV" "$PDK_ROOT/ihp-sg13cmos5l/SOURCES" \
  || grep -qs "$PDK_REV" "$PDK_ROOT/ciel/ihp-sg13/versions/$PDK_REV/ihp-sg13cmos5l/SOURCES" \
  || [[ "$(readlink -f "$PDK_ROOT/ihp-sg13cmos5l")" == *"$PDK_REV"* ]] \
  || { echo "PDK in $PDK_ROOT/ihp-sg13cmos5l is not $PDK_REV" >&2; exit 3; }
echo "flow $FLOW: tools $TOOLS_REF, LibreLane $LIBRELANE, PDK $PDK_REV"
[[ ${#TO[@]} -gt 0 ]] && exit 0

python3 - "runs/$TAG" <<'EOF'
import json, sys
m = json.load(open(f"{sys.argv[1]}/final/metrics.json"))
for k in ["design__instance__count__stdcell", "design__instance__utilization",
          "design__instance__count__hold_buffer", "timing__setup__ws__corner:nom_slow_1p08V_125C",
          "timing__hold__ws__corner:nom_fast_1p32V_m40C", "route__wirelength",
          "route__drc_errors", "design__max_slew_violation__count__corner:nom_slow_1p08V_125C",
          "design__lvs_error__count", "antenna__violating__nets"]:
    print(f"{k:60s} {m.get(k)}")
EOF
