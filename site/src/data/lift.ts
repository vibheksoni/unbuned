export const lift = {
  title: 'Bun AOT: machine code lifted back to JavaScript',
  lede: 'An AOT build has no JavaScript inside it, only native code. unbuned decodes that code, rebuilds the control flow and writes every function out, grouped by the source module it came from.',
  command: 'python unbuned.py app.exe --lift',
  tree: `output/app/functions/modules/
  one file per source module
output/app/functions/unplaced/
  functions no module claims
output/app/functions/runtime.js
  what the lifter's invented names mean
output/app/functions.json
  every unit: file, FunctionID, name`,
  code: `function unlock(a0, a1) {
  if (!(a0._14 & 1)) {
    return "already open";
  }
  if (a1 === "opensesame") {
    a0._14 = false;
    return "welcome in";
  }
  const t2 = a0._18 + 1 - (a0._18 >>> 53);
  a0._18 = t2;
  return t2 <= 3 ? "wrong code" : "alarm";
}`,
  caption: 'Output from a small test program built for this page.',
  notes: [
    'Fields the image does not record are written by offset, so _14 and _18 are fields of the object the function receives.',
    'Bit 0 of _14 is set while the lock is closed. The right code clears it, and after that every call returns "already open".',
    'Each wrong code adds one to _18. Once the counter passes 3, the function answers "alarm".',
    'The control flow is structured: early returns and one ternary, with no goto markers in this function.',
  ],
};
