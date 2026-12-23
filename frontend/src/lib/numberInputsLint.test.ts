// @vitest-environment node
/* ONE typed-number input: DecimalField (components/controls.tsx). Each hand-rolled
 * <input type="number"> or inputMode="numeric"|"decimal" grew its own parse and
 * its own clamp, and lost a typed 52,5, -10 or 20 000 in its own way. This reads
 * every non-test .tsx under src/ as TSX and fails on such an <input> anywhere
 * else. Blind to a spread ({...props}) and to createElement. */
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import ts from 'typescript';
import { describe, expect, it } from 'vitest';

/* A file (path under src/) that may keep its own number input, and why. */
const ALLOWED: Record<string, string> = {};

const ROOT = join(process.cwd(), 'src');

function numberInputs(file: string, code: string): string[] {
  const sf = ts.createSourceFile(file, code, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const found: string[] = [];
  const visit = (node: ts.Node): void => {
    if ((ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)) && node.tagName.getText(sf) === 'input') {
      for (const attr of node.attributes.properties) {
        if (!ts.isJsxAttribute(attr) || !attr.initializer) continue;
        const [name, value] = [attr.name.getText(sf), attr.initializer.getText(sf)];
        if ((name === 'type' && /number/.test(value)) || (name === 'inputMode' && /numeric|decimal/.test(value))) {
          found.push(`${file}:${sf.getLineAndCharacterOfPosition(attr.getStart(sf)).line + 1} ${name}=${value}`);
        }
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return found;
}

describe('one typed-number input', () => {
  it('no file but components/controls.tsx draws its own', () => {
    const files = readdirSync(ROOT, { recursive: true, encoding: 'utf8' })
      .filter((f) => f.endsWith('.tsx') && !f.endsWith('.test.tsx') && f !== 'components/controls.tsx' && !(f in ALLOWED));
    const found = files.flatMap((f) => numberInputs(f, readFileSync(join(ROOT, f), 'utf8')));
    expect(found, 'Type a number on DecimalField (components/controls.tsx): `cell` + `className` keep a box\'s own look, '
      + '`min`/`max`/`integer` its rules, `onCommit` a commit on leaving. A box that truly cannot goes in ALLOWED here, '
      + 'with its reason.').toEqual([]);
  });

  it('allows only files that still draw one', () => {
    for (const f of Object.keys(ALLOWED)) expect(numberInputs(f, readFileSync(join(ROOT, f), 'utf8'))).not.toEqual([]);
  });

  it.each([
    '<input type="number" value={v} />',
    "<input type={'number'} />",
    '<input inputMode="decimal" onChange={(e) => set(e.target.value)} />',
    "<label><input value={v} inputMode={d ? 'decimal' : 'numeric'}></input></label>",
  ])('catches %s', (code) => {
    expect(numberInputs('x.tsx', `const a = ${code};`)).toHaveLength(1);
  });

  it.each([
    '<input inputMode="url" />',
    '<input type="text" value={v} />',
    '<XAxis dataKey="t" type="number" />',
    '<DecimalField cell integer label="n" value={v} />',
  ])('passes %s', (code) => {
    expect(numberInputs('x.tsx', `const a = ${code};`)).toEqual([]);
  });
});
