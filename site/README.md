# The site

The source of [parthdoom.github.io/escapement](https://parthdoom.github.io/escapement/): what the chip does and how,
with its programs running live in the browser. It is written in React, TypeScript and three.js, and Vite builds it
into a static folder with five pages.

| Page | Entry | Source |
| --- | --- | --- |
| The chip, the playground and the results | `index.html` | `src/App.tsx`, `src/components/`, `src/playground/` |
| The instruction set | `isa/` | `src/isa/` |
| The layout | `silicon/` | `src/silicon/` |
| The FPGA bench | `fpga/` | `src/fpga/` |
| The full film | `watch/` | `src/watch/` |

```sh
cd site
npm install
npm run dev        # http://localhost:5173
npm run build      # into site/dist, for any static host
```

Both first run `npm run data`, which needs Python 3 with PyYAML. The figures of the layout need KLayout and are built
[separately](#from-the-layout).

## The project's tools in the browser

The page does not imitate the simulator. [`tools/pybundle.py`](tools/pybundle.py) packs the assembler, the simulator,
`escert`, the bus models, the programs and the instruction table, and a web worker runs them with Pyodide as they are.
Five tools share it:

| Tool | Module | What it does |
| --- | --- | --- |
| Try a peripheral | [`py/tryplay.py`](py/tryplay.py) | The package [`escapement`](../docs/36-PROJECTS.md) itself. The page holds a project's files and sends them whole, and a project downloaded here is byte for byte the file that `esc export` writes |
| Playground | [`py/escplay.py`](py/escplay.py) | Assembles, certifies and runs a program against bus models. The register inspector follows the last run that finished |
| Stop it here | [`py/stopat.py`](py/stopat.py) | Stops the playground's program, as the visitor left it, at a tick they pick, as a pair and alone, and compares each with its undisturbed run: pins and output enables on every tick, and what arrived |
| Record it, speak it | [`py/learnplay.py`](py/learnplay.py) | Learns a recording and sends a new message |
| Make it late | [`py/lateplay.py`](py/lateplay.py) | Tries to get an edge out late, and checks every pin on every tick against the events that were admitted. Pins driven by the line unit are left out |

[`tools/runs.py`](tools/runs.py) runs the stock examples and the first project of every template when the site is built,
so that the page has its waveforms before Python has loaded. It refuses to publish one whose contexts are not all
certified, a first project whose other end does not see what it has to, or a stopped pair whose pins differ from the
undisturbed run.

Under a stopped run the page says whether it was simulated when the site was built or in the browser, and from which
sources ([`tools/revision.py`](tools/revision.py)). If the prepared runs and the tools it loaded are of different
sources, it says so.

The figure that stops, crashes or replaces a program ([`py/stopplay.py`](py/stopplay.py)) needs no Python in the
browser: the same script runs three programs at 48 points each, with an
[understudy](../docs/32-UNDERSTUDY.md) and without, and the build fails if a pair's pins differ from an undisturbed run
on any tick.

The instruction explorer encodes a plain line in TypeScript ([`src/lib/encode.ts`](src/lib/encode.ts)) and asks the
assembler only when the line has an expression. The build compares the two on every
instruction, and the explorer's decoder with the disassembler ([`tools/check_encode.mjs`](tools/check_encode.mjs)).

The waveforms show each pin as the simulator samples it, so an event at the edge that ends a tick shows in the next
one. An edge links back to the event that made it. After a fault or a stop the queue may be emptied before a deadline
arrives, and the waveform shows that too.

"Show me how" is a guided walk ([`src/components/Tour.tsx`](src/components/Tour.tsx)). Each step rings the part of the
tool with that `data-tour` name, and some offer to press the button or edit the program. `sw/tests/test_lateplay.py`
checks that the lines a walk edits exist and that the edited programs do what it says.

## Results

[`tools/fpga_bench.py`](tools/fpga_bench.py) reads the bench page's figures from the records in
[`fpga/results`](../fpga/results) and from the pin constraints. When the site is published,
[`tools/ci_results.py`](tools/ci_results.py) asks GitHub for the last finished run of each workflow on master, and
marks a newer one that is still running. A local build has no run results.

## From the layout

| File | Made by | From |
| --- | --- | --- |
| `public/die/`, not committed | [`tools/die_assets.py`](tools/die_assets.py) | A GDS. The published site takes that of the last successful layout run on master |
| [`public/data/slice.json`](public/data/slice.json) | [`tools/slice_model.py`](tools/slice_model.py) | A GDS |
| [`public/data/floorplan.json`](public/data/floorplan.json) | [`tools/floorplan.py`](tools/floorplan.py) | The final DEF, the standard cells' LEF and the GDS |
| [`public/data/microscope.json`](public/data/microscope.json) | [`test/microscope/figure.py`](../test/microscope/figure.py) | `make microscope` on the GDS, and the DEF |

The floorplan is drawn over the die only when both come from one layout. Both carry a hash of the GDS with its dates
zeroed ([`tools/gds_layout.py`](tools/gds_layout.py)), so building the same design again keeps them together, and any
changed shape separates them. After a new layout, make all three files from it. To see the die locally:

```sh
pip install klayout==0.29.12 numpy pillow
python tools/die_assets.py path/to/tt_um_escapement.gds public/die      # --commit SHA records the source
```

## Publishing

[`site.yaml`](../.github/workflows/site.yaml) builds the site when the last workflow of a commit on master ends,
passed or not, and when a release is published. It goes to GitHub Pages, and to Netlify or Vercel too if their secrets
are set, which the workflow names. Files whose names carry a hash are cached for good, and the browser asks again for
the others ([`public/_headers`](public/_headers), [`public/vercel.json`](public/vercel.json)). [`tools/film_hls.py`](tools/film_hls.py)
turns the latest release's videos into streams: `*-short-video.mp4` (or an only `*-video.mp4`) for the home page, and
`*-long-video.mp4` for [`/watch/`](watch/index.html). The long film's chapters are written in its MP4, and the player's
bar and the list under it come from there. Both pages link to the release's file when a stream does not play.
