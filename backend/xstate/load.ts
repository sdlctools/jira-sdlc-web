// A machine's files (`{ path: text }`, as the job keeps them) → what their entry exports. The files are never written
// to disk: Node's own loader is given them from memory, and strips their types.
//
// The rules are the editor's and agentic-state's (runtime/src/loader.ts), so a folder that loads there loads here: the
// entry is main.ts, a relative import may leave out its extension and never leaves the folder, and the one bare import
// is `xstate`, this script's own copy.
import { registerHooks } from "node:module";

export type Files = Readonly<Record<string, string>>;

const SCHEME = "machine:///";
const XSTATE = import.meta.resolve("xstate");

/** An import's file, tried in the order of agentic-state's `resolveImport`. */
function fileOf(from: string, specifier: string, files: Files): string {
  const parts = specifier.startsWith("/") ? [".."] : [...from.split("/").slice(0, -1), ...specifier.split("/")];
  const path: string[] = [];
  for (const part of parts) {
    if (part === "" || part === ".") continue;
    if (part !== "..") path.push(part);
    else if (path.pop() === undefined) throw new Error(`${from}: "${specifier}" is outside the machine's folder`);
  }
  const target = path.join("/");
  const swapped = target.endsWith(".js") ? [`${target.slice(0, -3)}.ts`] : [];
  const found = [target, ...swapped, `${target}.ts`, `${target}.js`, `${target}/index.ts`, `${target}/index.js`].find((name) => Object.hasOwn(files, name));
  if (found === undefined) throw new Error(`${from}: there is no file "${specifier}"`);
  return found;
}

/** Give Node's loader these files. Once per process: a process works on one machine. */
export function provide(files: Files): void {
  registerHooks({
    resolve(specifier, context, next) {
      if (specifier.startsWith(SCHEME)) return { url: specifier, shortCircuit: true };
      if (!context.parentURL?.startsWith(SCHEME)) return next(specifier, context);
      if (specifier === "xstate") return { url: XSTATE, shortCircuit: true };
      const from = decodeURI(context.parentURL.slice(SCHEME.length));
      if (!/^\.{0,2}\//.test(specifier)) throw new Error(`${from}: a machine imports its own files and xstate, never "${specifier}"`);
      return { url: SCHEME + encodeURI(fileOf(from, specifier, files)), shortCircuit: true };
    },
    load(url, context, next) {
      if (!url.startsWith(SCHEME)) return next(url, context);
      const path = decodeURI(url.slice(SCHEME.length));
      if (path.endsWith(".json")) return { format: "module", source: `export default ${files[path]}`, shortCircuit: true };
      return { format: path.endsWith(".js") ? "module" : "module-typescript", source: files[path], shortCircuit: true };
    },
  });
}

/** What a file of the machine exports; null when the folder has no such file. */
export async function exportsOf(path: string, files: Files): Promise<Record<string, unknown> | null> {
  return Object.hasOwn(files, path) ? await import(SCHEME + encodeURI(path)) : null;
}

/** Where in the machine's files an error was thrown: ` (main.ts:12)`, or nothing. */
export function placeOf(error: unknown): string {
  const at = /machine:\/\/\/([^\s():]+):(\d+)/.exec(error instanceof Error ? (error.stack ?? "") : "");
  return at === null ? "" : ` (${decodeURI(at[1])}:${at[2]})`;
}
