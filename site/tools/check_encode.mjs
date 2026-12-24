// The explorer's encoder (src/lib/encode.ts) against the project's assembler (sw/escasm), on
// every instruction: random operands, the edges of each field, keywords and mistakes.
//     node tools/check_encode.mjs
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { build } from "esbuild";

const site = fileURLToPath(new URL("..", import.meta.url));
const dir = mkdtempSync(join(tmpdir(), "encode-"));
try {
  await build({ entryPoints: [join(site, "src/lib/encode.ts")], outfile: join(dir, "encode.mjs"), format: "esm", logLevel: "error" });
  const { encode } = await import(pathToFileURL(join(dir, "encode.mjs")).href);
  const { opcodes } = JSON.parse(readFileSync(join(site, "public/data/isa.json"), "utf8"));

  const PY = `
import json, random, sys
sys.path[:0] = [sys.argv[1] + "/sw", sys.argv[1] + "/site/py"]
from escplay import encode
rng, out = random.Random(1), []
for o in json.load(open(sys.argv[1] + "/site/public/data/isa.json", encoding="utf-8"))["opcodes"]:
    for n in range(60):
        args = []
        for f in o["operands"]:
            top = (1 << (o["fields"][f][0] - o["fields"][f][1] + 1)) - 1
            if f in ("rd", "rs", "ra", "rb"):
                args.append(rng.choice(["r0", "r1", "r2", "r3", "R3"] + ["r4", "7"] * (n % 10 == 9)))
            elif rng.random() < 0.1:
                args.append(rng.choice(["LSB", "MSB", "hold", "ARRIVE"]))
            else:
                v = rng.choice([0, top, rng.randint(0, top), rng.randint(0, top)] + [top + 1] * (n % 10 == 8))
                args.append(rng.choice([str, hex, bin])(v))
        if n % 10 == 7:
            args = args[:-1] if args and rng.random() < 0.5 else args + ["1"]
        line = (o["name"] if n % 2 else o["name"].lower()) + " " + ", ".join(args)
        out.append([line, json.loads(encode(line))])
print(json.dumps(out))
`;
  const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
  const cases = JSON.parse(execFileSync(python, ["-c", PY, join(site, "..")], { encoding: "utf8", maxBuffer: 1 << 26 }));
  let words = 0, errors = 0;
  for (const [line, want] of cases) {
    const got = encode(line, opcodes);
    const same = got && (want.ok ? "word" in got && got.word === parseInt(want.word, 16) : "error" in got && got.error === want.error);
    if (!same) throw new Error(`${line}: here ${JSON.stringify(got)}, escasm ${JSON.stringify(want)}`);
    want.ok ? words++ : errors++;
  }
  console.log(`encode: ${words} words and ${errors} refusals the same as escasm's, over ${opcodes.length} instructions`);
} finally {
  rmSync(dir, { recursive: true, force: true });
}
