// One instruction turned into its word with the page's instruction table, by the rules of
// sw/escasm (SYNTAX, _encode, _put). It takes plain operands: registers, numbers, LSB
// and MSB. Anything else (a label, an expression) gives null, and the caller asks the Python
// assembler. tools/check_encode.mjs compares the two on every instruction.
export type Field = number[];                            // [msb, lsb, and the bits above them, lowest first]
export type Fields = { name: string; op: number; fields: Record<string, Field>; operands: string[] };
export type Encoded = { word: number } | { error: string } | null;

const REG_FIELDS = new Set(["rd", "rs", "ra", "rb"]);
const REGS = 6;
const KEYWORDS: Record<string, number> = { LSB: 0, MSB: 1 };
const NUMBER = /^(0x[0-9a-f]+|0b[01]+|0+|[1-9][0-9]*)$/i;

/** The word's bits that hold a field, lowest first: a register's third bit stands apart from the other two. */
export const bitsOf = ([msb, lsb, ...high]: Field): number[] =>
  [...Array.from({ length: msb - lsb + 1 }, (_, i) => lsb + i), ...high];
export const readField = (w: number, f: Field): number =>
  bitsOf(f).reduce((v, b, i) => v + (Math.floor(w / 2 ** b) % 2) * 2 ** i, 0);
/** The payload bits that no field of the instruction names: they must be zero. */
export const reservedMask = (o: Fields): number =>
  (0x00ffffff & ~Object.values(o.fields).flatMap(bitsOf).reduce((m, b) => m | (1 << b), 0)) >>> 0;

/** A word as its instruction, or null if it is none. */
export function decode(w: number, o: Fields | undefined): string | null {
  if (!o || (w & reservedMask(o)) >>> 0) return null;
  const parts = o.operands.map((n) => {
    const v = readField(w, o.fields[n]);
    if (REG_FIELDS.has(n)) return v < REGS ? "r" + v : null;
    if (n === "dir") return v ? "MSB" : "LSB";
    if (["mask", "value", "oe"].includes(n)) return "0x" + v.toString(16).padStart(2, "0");
    return String(v);
  });
  return parts.includes(null) ? null : (o.name + " " + parts.join(", ")).trim();
}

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
    const text = given[i], bits = bitsOf(op.fields[name]), width = bits.length;
    let value: number;
    if (REG_FIELDS.has(name)) {
      if (!/^r[0-5]$/i.test(text)) return { error: `expected register r0..r5, got '${text}'` };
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
    bits.forEach((b, k) => { word += (Math.floor(value / 2 ** k) % 2) * 2 ** b; });
  }
  return { word };
}
