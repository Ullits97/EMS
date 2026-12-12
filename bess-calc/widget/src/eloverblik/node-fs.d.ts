// Minimal typing for the one Node API the Eloverblik unit tests use (the widget
// has no @types/node; the tests run under Vitest in Node).
declare module "node:fs" {
  export function readFileSync(path: URL | string): Uint8Array;
}
