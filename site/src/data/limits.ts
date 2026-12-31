export interface Limit {
  title: string;
  body: string;
}

export const limits: Limit[] = [
  {
    title: 'Bun AOT scope',
    body: 'Only image formats 6 and 8, written by Bun 1.4 and 1.5, on x86-64 and ARM64. Obfuscated AOT builds leave out most function names and all source positions.',
  },
  {
    title: 'Lifted code is a reading aid',
    body: 'It is not source you can rebuild or run. Functions without a recorded name are called f followed by their FunctionID, and a few very large functions keep some jumps as goto markers.',
  },
  {
    title: 'Lifting takes minutes',
    body: 'A full lift of a large program runs for minutes. Use --lift-count to lift a sample first.',
  },
  {
    title: 'Deobfuscation is static',
    body: 'Custom or self-defending obfuscation, control-flow flattening and dead-code injection stay in place. Code the parser cannot read falls back to a whitespace-only layout.',
  },
  {
    title: 'Names stay as Bun wrote them',
    body: 'A file Bun called chunk-9fxe9jf7.js is still called that. The names are real, but hashed ones stay hashed, and the original import graph is not rebuilt.',
  },
  {
    title: 'Original files need source maps',
    body: 'Original TypeScript comes back only when the build embedded source maps. Without them the output is the bundled JavaScript.',
  },
  {
    title: 'Electron names need evidence',
    body: 'A module is named only from evidence in its own code. Most modules of a production bundle carry none, so they keep their numeric id.',
  },
  {
    title: 'Bytecode stays as bytecode',
    body: 'JavaScriptCore bytecode is dumped raw and is not turned back into source. The end of the JavaScript is found by measuring, so the final line can be trimmed.',
  },
];
