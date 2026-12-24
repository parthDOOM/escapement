# Escapement site

The explainer site: what the chip does, how it works, and its firmware running live in the
browser. React, TypeScript and three.js, built with Vite into a static folder with four
pages: the main page (`index.html`), the instruction set (`isa/`), the layout (`silicon/`)
and the FPGA bench (`fpga/`).

```sh
cd site
npm install
npm run dev        # http://localhost:5173
npm run build      # site/dist, ready for any static host
```

Both commands first run `npm run data`, which needs Python 3 with PyYAML:

- `tools/pybundle.py` packs `sw/` (assembler, simulator, certificate checker, bus models),
  `firmware/` and the ISA table for the browser, copies the Pyodide runtime next to it, and
  builds the instruction table from `isa/isa.yaml` and `docs/02-ISA.md`.
- `tools/runs.py` runs the stock playground scenarios ahead of time and generates the
  sample results for "record it, speak it" and "make it late". It publishes stock
  playground runs only if each enabled context has a checked certificate. Edited
  playground programs can still be simulated to inspect what they do.
- `tools/fpga_bench.py` builds the bring-up baseline from `fpga/results/2026-12-23-bench/`,
  the matching manifests and the pin constraints. The counts of the 10 and 22 December
  runs and the measured I²C results come from their own folders in `fpga/results/`.

The site workflow runs `tools/ci_results.py` with the GitHub CLI before the build. It reads
the latest completed master runs, flags newer runs in progress, and reports the equivalence
step on the same run as the layout checks.

The playground (`py/escplay.py`), "record it, speak it" (`py/learnplay.py`) and "make it
late" (`py/lateplay.py`) call the project's Python tools in a shared Pyodide worker.
The instruction explorer encodes a plain line itself (`src/lib/encode.ts`) and asks the assembler only for one with an
expression in it; `tools/check_encode.mjs`, part of the build, compares the two on every instruction.
The playground's register inspector follows its own last completed live run. The learning
panel certifies the image it simulates at the chosen clock, with the replay tape loaded.
The edge audit keeps a separate trace. It reconstructs DRIVE output from admitted events
and fault edges, including asynchronous faults, and compares each tick with the simulator's
pin samples. Pins owned by contexts that execute line-unit instructions are outside its scope.

"Show me how" on each of those three tools, and on the instruction explorer, is a guided walk (`src/components/Tour.tsx`). A step
rings one part of the tool, found by its `data-tour` name, and some steps offer to run or edit
the program for the reader. Two of them replace a line of
the UART program and of the "Wait, then emit" attempt; `sw/tests/test_lateplay.py` checks that
those lines exist and that the edited programs do what the walk says.

Waveforms use the simulator's pin samples and FIFO depths. A pin change applied at the
edge ending tick `d` appears in cycle `d+1`. The viewer marks retired events and can
link a pin transition to a retired DRIVE on that pin. Faults and stops can clear the
FIFO before a scheduled deadline.

## Generated from the layout

| File | Tool | Source |
| --- | --- | --- |
| `public/die/` (not committed) | `tools/die_assets.py` | GDS from the latest successful master harden, with its source commit |
| `public/data/slice.json` | `tools/slice_model.py` | v3.4.2 layout's GDS, the local pinned-flow harden (`b67fdac6…`) |
| `public/data/floorplan.json` | `tools/floorplan.py` | the same harden's DEF and the pinned standard-cell LEF, paired with that GDS (layout `2f11706f…`) |
| `public/data/microscope.json` | `../test/microscope/figure.py` | GDS read-back experiment and routed DEF of the same layout |

The die viewer offers the block overlay only when the render and the map come from the same
layout. Both record the GDS file's SHA-256 and a layout SHA-256 taken with the GDSII date
fields zeroed (`tools/gds_layout.py`). A re-harden of an unchanged design writes new dates
but keeps the layout hash, so the overlay stays paired; any change to a shape breaks it.
Generate a map with a DEF, LEF and GDS for the same layout. The floorplan,
microscope, transistor view and sign-off figures describe the v3.4.2 layout.
The viewer's main render follows master's latest successful harden.

The die images need KLayout's Python package. Use `--commit` to record the harden's
source commit when it is known. To render them locally:

```sh
pip install klayout==0.29.12 numpy pillow
python tools/die_assets.py path/to/tt_um_escapement.gds public/die
```

## Deploying

`.github/workflows/site.yaml` builds the site after the verification runs on a master commit
have finished. A failed or cancelled check can also trigger the refresh. The workflow builds
with the die imagery from the latest successful master `gds` run and publishes `site/dist`
to GitHub Pages. It also deploys to
Netlify (secrets `NETLIFY_AUTH_TOKEN`, `NETLIFY_SITE_ID`) or Vercel (`VERCEL_TOKEN`,
`VERCEL_ORG_ID`, `VERCEL_PROJECT_ID`) when those secrets are set. Cache headers for both
are in `public/_headers` and `public/vercel.json`. The hashed bundle assets are immutable.
The browser revalidates files served at reusable data, die, film and Python runtime URLs.

Publishing a release also triggers a site rebuild from the default branch.
When the latest release includes a `-video.mp4` asset, CI uses `tools/film_hls.py` to make
its playback streams and poster. The home page loads the stream on request and links back
to the release MP4 if playback fails.
