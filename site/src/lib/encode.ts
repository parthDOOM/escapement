// One instruction turned into its word with the page's instruction table, by the rules of
// sw/escasm (SYNTAX, _encode, _put). It takes plain operands: registers, numbers and the four
// keywords. Anything else (a label, an expression) gives null, and the caller asks the Python
// assembler. tools/check_encode.mjs compares the two on every instruction.
export type Fields = { name: string; op: number; fields: Record<string, [number, number]>; operands: string[] };
export type Encoded = { word: number } | { error: string } | null;

const REG_FIELDS = new Set(["rd", "rs", "ra", "rb"]);
const KEYWORDS: Record<string, number> = { LSB: 0, MSB: 1, HOLD: 0, ARRIVE: 1 };
const NUMBER = /^(0x[0-9a-f]+|0b[01]+|0+|[1-9][0-9]*)$/i;

export function encode(line: string, ops: Fields[]): Encoded {
  const m = line.trim().match(/^([A-Za-z]+)(?:\s+([^;#:]*))?$/);
  if (!m) return null;
  const op = ops.find((o) => o.name === m[1].toUpperCase());
  if (!op) return null;
  const given = m[2]?.trim() ? m[2].split(",").map((s) => s.trim()) : [];
  if (given.length !== op.operands.length) {
    return { error: `${op.name} takes ${op.operands.length} operand(s), got ${given.length}` };
  }
  let word = op.op * 2 ** 24;
  for (const [i, name] of op.operands.entries()) {
    const text = given[i], [msb, lsb] = op.fields[name], width = msb - lsb + 1;
    let value: number;
    if (REG_FIELDS.has(name)) {
      if (!/^r[0-3]$/i.test(text)) return { error: `expected register r0..r3, got '${text}'` };
      value = +text[1];
    } else if (text.toUpperCase() in KEYWORDS) value = KEYWORDS[text.toUpperCase()];
    else if (NUMBER.test(text)) value = Number(text);
    else return null;
    if (value >= 2 ** width) {
      return Number.isSafeInteger(value) ? { error: `${name}=${value} does not fit ${width} bits` } : null;
    }
    if (name === "target" && value >= 256) {
      return { error: `target ${value} is past word 255 (only a spanning context, .span, has 512 words)` };
    }
    word += value * 2 ** lsb;
  }
  return { word };
}
