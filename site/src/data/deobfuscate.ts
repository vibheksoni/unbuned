export const deobfuscate = {
  title: 'Obfuscated and minified code, read again',
  lede: 'The formatter never runs the code it reads. It unpacks the string array statically, folds the constants, then rewrites the minified statements into ordinary ones.',
  command: 'python unbuned.py bundle.js',
  pairs: [
    {
      title: 'obfuscator.io string array',
      before: `var _0x1a2b = ['log', 'Hello, world!'];
(function (_0x3c4d, _0x5e6f) {
  var _0x7a8b = function (_0x9c0d) {
    while (--_0x9c0d) {
      _0x3c4d['push'](_0x3c4d['shift']());
    }
  };
  _0x7a8b(++_0x5e6f);
}(_0x1a2b, 0x1f4));
var _0x2b3c = function (_0x4d5e, _0x6f7a) {
  _0x4d5e = _0x4d5e - 0x0;
  var _0x8b9c = _0x1a2b[_0x4d5e];
  return _0x8b9c;
};
console[_0x2b3c('0x0')](_0x2b3c('0x1'));`,
      after: `console.log("Hello, world!");`,
      note: 'The string array is decoded and inlined, the lookup helper and array disappear, and console["log"] becomes console.log.',
    },
    {
      title: 'Minified statements and literals',
      before: `a&&b(),c?d():e();
var ok=!0,nothing=void 0;`,
      after: `if (a) {
  b();
}
if (c) {
  d();
} else {
  e();
}
var ok = true;
var nothing = undefined;`,
      note: 'The && and ternary become if statements with braces. !0 and void 0 become true and undefined, and the declarations split apart.',
    },
  ],
};
