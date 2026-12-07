import { parseAst } from 'vite';
import { describe, expect, it } from 'vitest';
import { appSource, fs, readSource, SOURCE } from './test/sheets';

// No web function gets longer than it is. A function's own lines are its span less the functions
// nested in it, so a component and the handlers inside it count apart. Each file whose longest
// function is over LONG lines has that length in functionLength.json; the numbers may only come
// down. A file that rises fails; one that falls fails until its number is lowered, so the gain is
// kept. Write the new numbers with `WRITE_FUNCTION_LENGTH=1 pnpm exec vitest run src/functionLength.test.ts`.
// The parser is Vite's (Rolldown's): TypeScript 7 has no JavaScript parser API.

const LONG = 150;
const CEILINGS = 'functionLength.json';
const FUNCTIONS = new Set(['FunctionDeclaration', 'FunctionExpression', 'ArrowFunctionExpression']);

type Node = { type?: string; start: number; end: number; body?: unknown };

/** Own lines of each function in a file. */
function ownLengths(name: string, text: string): number[] {
  const starts = [0];
  for (let at = text.indexOf('\n'); at >= 0; at = text.indexOf('\n', at + 1)) starts.push(at + 1);
  const line = (offset: number) => {
    let low = 0;
    let high = starts.length - 1;
    while (low < high) {
      const mid = (low + high + 1) >> 1;
      if (starts[mid] <= offset) low = mid; else high = mid - 1;
    }
    return low;
  };
  const span = (node: Node) => line(node.end) - line(node.start) + 1;
  const lengths: number[] = [];
  /** Lines the nearest functions nested anywhere under `value` take, recording each one's own. */
  const nested = (value: unknown): number => {
    if (Array.isArray(value)) return value.reduce((sum: number, item) => sum + nested(item), 0);
    if (!value || typeof value !== 'object') return 0;
    const node = value as Node;
    if (node.type && FUNCTIONS.has(node.type) && node.body) {
      lengths.push(span(node) - nested(node.body));
      return span(node);
    }
    let taken = 0;
    for (const [key, child] of Object.entries(node)) if (key !== 'parent') taken += nested(child);
    return taken;
  };
  nested(parseAst(text, { lang: name.endsWith('.tsx') ? 'tsx' : 'ts' }, name));
  return lengths;
}

function measured(): Record<string, number> {
  const found: Record<string, number> = {};
  for (const name of appSource(/\.tsx?$/)) {
    const longest = Math.max(0, ...ownLengths(name, readSource(name)));
    if (longest > LONG) found[name] = longest;
  }
  return found;
}

describe('function length ceiling', () => {
  const now = measured();
  if (process.env.WRITE_FUNCTION_LENGTH) {
    const sorted = Object.fromEntries(Object.entries(now).sort(([a], [b]) => a.localeCompare(b)));
    fs.writeFileSync(SOURCE + CEILINGS, `${JSON.stringify(sorted, null, 1)}\n`);
  }
  const ceilings = JSON.parse(readSource(CEILINGS)) as Record<string, number>;

  it('no file has a longer function than before', () => {
    const over = Object.entries(now)
      .filter(([name, lines]) => lines > (ceilings[name] ?? LONG))
      .map(([name, lines]) => `${name}: ${lines} (was ${ceilings[name] ?? LONG})`);
    expect(over, 'split the function you lengthened by what it does').toEqual([]);
  });

  it('a file whose longest function got shorter lowers its number', () => {
    const under = Object.entries(ceilings)
      .filter(([name, lines]) => (now[name] ?? 0) < lines)
      .map(([name, lines]) => `${name}: ${now[name] ?? 0} (was ${lines})`);
    expect(under, 'keep the gain: rewrite functionLength.json (see the top of this file)').toEqual([]);
  });

  it('counts a function and the functions inside it apart', () => {
    const inner = `  const h = () => {\n${'    void 0;\n'.repeat(10)}  };\n`;
    const text = `function outer() {\n${inner}  return h;\n}\n`;
    expect(ownLengths('x.ts', text).sort((a, b) => a - b)).toEqual([3, 12]);
  });
});
