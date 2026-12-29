// Reads the source for tests/i18nCatalogue.test.ts: the texts given to t() and
// tn(), and English that is shown without them.
import { parse } from 'svelte/compiler';

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Node = any;

export interface Collected {
  /** Each text and the first line that has it. */
  keys: Map<string, string>;
  /** Calls the test can't read, or with the wrong values. */
  problems: string[];
}

function ast(source: string, file: string): Node {
  // a .ts file is what a component's <script> holds
  return parse(file.endsWith('.svelte') ? source : `<script lang="ts">${source}</script>`, { modern: true });
}

const children = (node: Node): Node[] =>
  Object.entries(node)
    .filter(([k]) => k !== 'loc' && k !== 'metadata' && k !== 'comments' && k !== 'leadingComments' && k !== 'trailingComments')
    .flatMap(([, v]) => (Array.isArray(v) ? v : [v]))
    .filter((v) => v && typeof v === 'object');

function walk(node: Node, visit: (n: Node, path: Node[]) => void, path: Node[] = []): void {
  if (typeof node.type === 'string') visit(node, path);
  for (const c of children(node)) walk(c, visit, [...path, node]);
}

const lineOf = (source: string, node: Node, file: string) => {
  const start = file.endsWith('.svelte') ? node.start : node.start - '<script lang="ts">'.length;
  return `${file}:${source.slice(0, start).split('\n').length}`;
};

/** The texts an argument can be: '…', `…`, or a choice between them. */
function texts(node: Node): string[] | null {
  if (node?.type === 'Literal' && typeof node.value === 'string') return [node.value];
  if (node?.type === 'TemplateLiteral' && !node.expressions.length) return [node.quasis[0].value.cooked];
  if (node?.type === 'ConditionalExpression') {
    const [a, b] = [texts(node.consequent), texts(node.alternate)];
    return a && b ? [...a, ...b] : null;
  }
  return null;
}

export const placeholders = (text: string): string[] =>
  [...new Set([...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]))].sort();

/** What the file calls t and tn: import { t, tn } from '…/i18n'. */
function names(root: Node): Map<string, string> {
  const out = new Map<string, string>();
  walk(root, (n) => {
    if (n.type !== 'ImportDeclaration' || !/(^|\/)i18n(\/index)?$/.test(n.source.value)) return;
    for (const s of n.specifiers) {
      if (s.type === 'ImportSpecifier' && ['t', 'tn'].includes(s.imported.name)) out.set(s.local.name, s.imported.name);
    }
  });
  return out;
}

export function collect(source: string, file: string): Collected {
  const keys = new Map<string, string>();
  const problems: string[] = [];
  const root = ast(source, file);
  const local = names(root);
  walk(root, (n, path) => {
    if (n.type !== 'CallExpression' || n.callee.type !== 'Identifier') return;
    const fn = local.get(n.callee.name);
    if (!fn) return;
    const at = lineOf(source, n, file);
    const [from, to] = fn === 'tn' ? [1, 3] : [0, 1];
    const vars = n.arguments[to];
    // the rest of the names are <Rich>'s
    const rich = path.some((p) => p.type === 'Component' && p.name === 'Rich');
    for (const arg of n.arguments.slice(from, to)) {
      const found = texts(arg);
      if (!found) {
        problems.push(`${at}: ${fn}() needs the text itself, not ${source.slice(...span(arg, file)).slice(0, 60)}`);
        continue;
      }
      for (const text of found) {
        if (!keys.has(text)) keys.set(text, at);
        if (rich || (vars && (vars.type !== 'ObjectExpression' || vars.properties.some((p: Node) => p.type !== 'Property')))) continue;
        const given = (vars?.properties ?? []).map((p: Node) => p.key.name ?? String(p.key.value));
        if (fn === 'tn') given.push('n');
        const lacking = placeholders(text).filter((p) => !given.includes(p));
        if (lacking.length) problems.push(`${at}: no value for {${lacking.join('}, {')}} in '${text}'`);
      }
    }
  });
  return { keys, problems };
}

function span(node: Node, file: string): [number, number] {
  const off = file.endsWith('.svelte') ? 0 : '<script lang="ts">'.length;
  return [node.start - off, node.end - off];
}

/** The keys of a catalogue file as written, doubles too. */
export function catalogueKeys(source: string): string[] {
  const out: string[] = [];
  walk(ast(source, 'x.ts'), (n) => {
    if (n.type === 'Property') out.push(n.key.name ?? String(n.key.value));
  });
  return out;
}

// ── English outside t() ──────────────────────────────────────────

/** The same in Finnish, or a name. Anything else that stays as it is goes in
 *  the catalogue with itself as the Finnish. */
const SAME = new Set(['Työaikaweleho', 'Weleho', 'English', 'Suomi', 'Excel', 'Windows', 'Lulz', 'EAS', 'CSV', 'PDF', 'PNG', 'min', 'km', 'px', 'ms', 'EUR']);
const isText = (s: string) => (s.match(/\p{L}[\p{L}'’]+/gu) ?? []).some((w) => !SAME.has(w));

/** Attributes, component properties and object keys that are shown or read out. */
const SHOWN = new Set([
  'title', 'label', 'hint', 'placeholder', 'alt', 'message', 'tooltip', 'heading', 'description', 'detail', 'desc', 'yes', 'no',
  'aria-label', 'aria-description', 'aria-valuetext', 'aria-roledescription',
]);
/** Calls that show their arguments, and which ones. */
const SHOWING: Record<string, number[]> = {
  toast: [0], alert: [0, 1], askYesNo: [0, 1], askYesNoCancel: [0, 1], reportError: [1],
};

/** The English an expression shows by itself; what is inside a call isn't looked at. */
function bare(node: Node): string | null {
  switch (node?.type) {
    case 'Text':
      return isText(node.data) ? node.data.trim() : null;
    case 'Literal':
      return typeof node.value === 'string' && isText(node.value) ? node.value : null;
    case 'TemplateLiteral':
      return node.quasis.map((q: Node) => q.value.cooked).find(isText) ?? node.expressions.map(bare).find(Boolean) ?? null;
    case 'ExpressionTag':
      return bare(node.expression);
    case 'ConditionalExpression':
      return bare(node.consequent) ?? bare(node.alternate);
    case 'LogicalExpression':
    case 'BinaryExpression':
      // a comparison shows neither side
      return node.type === 'BinaryExpression' && node.operator !== '+' ? null : (bare(node.left) ?? bare(node.right));
    default:
      return null;
  }
}

/** English shown without t(): markup, the attributes and properties in SHOWN,
 *  dialogs and toasts. What gets there through a variable or a function isn't seen. */
export function untranslated(source: string, file: string): string[] {
  const out: string[] = [];
  const add = (node: Node, text: string | null) => {
    if (text) out.push(`${lineOf(source, node, file)}: '${text.replace(/\s+/g, ' ').trim().slice(0, 60)}' is not in t()`);
  };
  walk(ast(source, file), (n, path) => {
    const parent = path.at(-1);
    if (n.type === 'Text' || n.type === 'ExpressionTag') {
      // attributes come below; <style> and <title> aren't shown
      if (parent?.type === 'Fragment') add(n, bare(n));
    } else if (n.type === 'Attribute' && SHOWN.has(n.name) && n.value !== true) {
      for (const v of [n.value].flat()) add(v, bare(v));
    } else if (n.type === 'Property' && !n.computed && SHOWN.has(n.key.name ?? n.key.value)) {
      add(n, bare(n.value));
    } else if (n.type === 'CallExpression' && n.callee.type === 'Identifier') {
      for (const i of SHOWING[n.callee.name] ?? []) add(n, bare(n.arguments[i]));
    }
  });
  return out;
}
