"""
Tests for inlining obfuscator.io string arrays.

The fixtures were produced by javascript-obfuscator 5.3.0 from one small
program, with plain, base64 and rc4 encoding, rotation, function and
variable wrappers, chained wrappers, index shifts, argument tables and string
indexes, plus a hand-written array in the old rotation style. Each decoded
result was checked against the original under Node when the fixtures were
made; the tests only need Python.
"""

import unittest

from unbuned.jsformat.doc import render
from unbuned.jsformat.nodes import child_fields
from unbuned.jsformat.parser import parse
from unbuned.jsformat.printer import Printer
from unbuned.jsformat.unpack.string_arrays import inline_string_arrays

FIXTURE_PLAIN = (
    "function _0x17e9(){var _0xac11af=['log','key','length','1wtUzLs','back\\x5cslash','va"
    "lue','10492812djvjVp','unicode:\\x20\xe9\u4e2d\\x20\U0001f600','7RQMBYI','10270mXFGNY','15105843gMenGp'"
    ",'2009439TKvaYX','2565594aZRWlo','888575SpBUBr','world','7973904BYBrHH','Hello,\\x20'"
    ",'quote\\x22s','4bAkVKJ','3443PITaMR'];_0x17e9=function(){return _0xac11af;};return _"
    '0x17e9();}function _0x1950(_0x472cba,_0x58e045){_0x472cba=_0x472cba-0x77;var _0x17e9'
    '5e=_0x17e9();var _0x195050=_0x17e95e[_0x472cba];return _0x195050;}var _0x25af14=_0x1'
    '950;(function(_0x372d21,_0x512bb7){var _0x4d89f4=_0x1950,_0x293b37=_0x372d21();while'
    '(!![]){try{var _0x4bff6d=-parseInt(_0x4d89f4(0x89))/0x1*(parseInt(_0x4d89f4(0x7e))/0'
    'x2)+-parseInt(_0x4d89f4(0x7d))/0x3+parseInt(_0x4d89f4(0x84))/0x4*(parseInt(_0x4d89f4'
    '(0x7f))/0x5)+parseInt(_0x4d89f4(0x78))/0x6+parseInt(_0x4d89f4(0x7a))/0x7*(-parseInt('
    '_0x4d89f4(0x81))/0x8)+parseInt(_0x4d89f4(0x7c))/0x9+-parseInt(_0x4d89f4(0x7b))/0xa*('
    "-parseInt(_0x4d89f4(0x85))/0xb);if(_0x4bff6d===_0x512bb7)break;else _0x293b37['push'"
    "](_0x293b37['shift']());}catch(_0x478529){_0x293b37['push'](_0x293b37['shift']());}}"
    '}(_0x17e9,0xee897));function greet(_0x1bf715){var _0x34fe59=_0x1950,_0x2a4691=_0x34f'
    "e59(0x82)+_0x1bf715+'!';return console[_0x34fe59(0x86)](_0x2a4691),_0x2a4691[_0x34fe"
    "59(0x88)];}var o={'key':_0x25af14(0x77)};console[_0x25af14(0x86)](greet(_0x25af14(0x"
    '80)),o[_0x25af14(0x87)],_0x25af14(0x79),_0x25af14(0x83),_0x25af14(0x8a));'
)

FIXTURE_BASE64 = (
    'function _0x1950(_0x472cba,_0x58e045){_0x472cba=_0x472cba-0x77;var _0x17e95e=_0x17e9'
    "();var _0x195050=_0x17e95e[_0x472cba];if(_0x1950['vKludW']===undefined){var _0x51a98"
    "5=function(_0x1b642f){var _0x4210a1='abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTU"
    "VWXYZ0123456789+/=';var _0x1bf715='',_0x2a4691='';for(var _0x5cef78=0x0,_0x10638c,_0"
    "x1f586b,_0x34064e=0x0;_0x1f586b=_0x1b642f['charAt'](_0x34064e++);~_0x1f586b&&(_0x106"
    '38c=_0x5cef78%0x4?_0x10638c*0x40+_0x1f586b:_0x1f586b,_0x5cef78++%0x4)?_0x1bf715+=Str'
    "ing['fromCharCode'](0xff&_0x10638c>>(-0x2*_0x5cef78&0x6)):0x0){_0x1f586b=_0x4210a1['"
    "indexOf'](_0x1f586b);}for(var _0x5a5bc0=0x0,_0x175e59=_0x1bf715['length'];_0x5a5bc0<"
    "_0x175e59;_0x5a5bc0++){_0x2a4691+='%'+('00'+_0x1bf715['charCodeAt'](_0x5a5bc0)['toSt"
    "ring'](0x10))['slice'](-0x2);}return decodeURIComponent(_0x2a4691);};_0x1950['ZQXpEZ"
    "']=_0x51a985,_0x1950['HUqPqj']={},_0x1950['vKludW']=!![];}var _0x32ee54=_0x17e95e[0x"
    "0],_0x5ebd94=_0x472cba+_0x32ee54,_0xb05a7c=_0x1950['HUqPqj'][_0x5ebd94];return!_0xb0"
    "5a7c?(_0x195050=_0x1950['ZQXpEZ'](_0x195050),_0x1950['HUqPqj'][_0x5ebd94]=_0x195050)"
    ":_0x195050=_0xb05a7c,_0x195050;}function _0x17e9(){var _0xac11af=['Bg9N','A2v5','Bgv"
    "Uz3rO','mxD0vxPmCW','yMfJA1XZBgfZAa','DMfSDwu','mta0oti4mtjKANzQvNa','Dw5Py29KztOGW6"
    "NKUk0G8j+yGa','n1jrtujzsq','mtaYnZbTwezhtLK','mtuXmdu4ndnNtwvUr3a','mJaWotqZovrlDMfz"
    "wa','mJu2ntu5ngfAuLDSBW','odG4ntC1u3bcvujY','D29YBgq','nZK3mZKWnejzqNjisa','sgvSBg8S"
    "ia','CxvVDguICW','ngjbA1zlsG','mZq0m1bjvgfnuG'];_0x17e9=function(){return _0xac11af;"
    '};return _0x17e9();}var _0x25af14=_0x1950;(function(_0x372d21,_0x512bb7){var _0x4d89'
    'f4=_0x1950,_0x293b37=_0x372d21();while(!![]){try{var _0x4bff6d=-parseInt(_0x4d89f4(0'
    'x89))/0x1*(parseInt(_0x4d89f4(0x7e))/0x2)+-parseInt(_0x4d89f4(0x7d))/0x3+parseInt(_0'
    'x4d89f4(0x84))/0x4*(parseInt(_0x4d89f4(0x7f))/0x5)+parseInt(_0x4d89f4(0x78))/0x6+par'
    'seInt(_0x4d89f4(0x7a))/0x7*(-parseInt(_0x4d89f4(0x81))/0x8)+parseInt(_0x4d89f4(0x7c)'
    ')/0x9+-parseInt(_0x4d89f4(0x7b))/0xa*(-parseInt(_0x4d89f4(0x85))/0xb);if(_0x4bff6d=='
    "=_0x512bb7)break;else _0x293b37['push'](_0x293b37['shift']());}catch(_0x478529){_0x2"
    "93b37['push'](_0x293b37['shift']());}}}(_0x17e9,0xee897));function greet(_0x1bf715){"
    "var _0x34fe59=_0x1950,_0x2a4691=_0x34fe59(0x82)+_0x1bf715+'!';return console[_0x34fe"
    "59(0x86)](_0x2a4691),_0x2a4691[_0x34fe59(0x88)];}var o={'key':_0x25af14(0x77)};conso"
    'le[_0x25af14(0x86)](greet(_0x25af14(0x80)),o[_0x25af14(0x87)],_0x25af14(0x79),_0x25a'
    'f14(0x83),_0x25af14(0x8a));'
)

FIXTURE_RC4 = (
    'var _0x3db1a6=_0x10db;(function(_0xf1018d,_0x25bf15){var _0xb74093=_0x10db,_0xd80ae3'
    "=_0xf1018d();while(!![]){try{var _0x3eef60=parseInt(_0xb74093(0x19b,'VR8r'))/0x1+-pa"
    "rseInt(_0xb74093(0x19e,'nVYh'))/0x2*(parseInt(_0xb74093(0x1ac,'6irR'))/0x3)+-parseIn"
    "t(_0xb74093(0x19d,'nm2)'))/0x4*(parseInt(_0xb74093(0x198,'r$e#'))/0x5)+-parseInt(_0x"
    "b74093(0x19c,'6xXJ'))/0x6+parseInt(_0xb74093(0x193,'bnor'))/0x7+parseInt(_0xb74093(0"
    "x1a6,'aAM!'))/0x8*(parseInt(_0xb74093(0x19f,'Z9Y4'))/0x9)+-parseInt(_0xb74093(0x1a8,"
    "'i2q^'))/0xa*(-parseInt(_0xb74093(0x1ae,'8D@c'))/0xb);if(_0x3eef60===_0x25bf15)break"
    ";else _0xd80ae3['push'](_0xd80ae3['shift']());}catch(_0x3451a7){_0xd80ae3['push'](_0"
    "xd80ae3['shift']());}}}(_0x5be1,0x9707a));function greet(_0x5ef009){var _0x144870=_0"
    "x10db,_0x49b2c3=_0x144870(0x194,'bJV!')+_0x5ef009+'!';return console[_0x144870(0x1b0"
    ",'i^DL')](_0x49b2c3),_0x49b2c3[_0x144870(0x1a0,'VR8r')];}var o={'key':_0x3db1a6(0x1a"
    "2,'36q0')};function _0x10db(_0x30c57b,_0x1dcc72){_0x30c57b=_0x30c57b-0x193;var _0x5b"
    "e125=_0x5be1();var _0x10dbc2=_0x5be125[_0x30c57b];if(_0x10db['wevKID']===undefined){"
    "var _0x14b90a=function(_0x3ea6e9){var _0x5ef009='abcdefghijklmnopqrstuvwxyzABCDEFGHI"
    "JKLMNOPQRSTUVWXYZ0123456789+/=';var _0x49b2c3='',_0x36f572='';for(var _0x311885=0x0,"
    "_0x6d088e,_0x697194,_0x1bed26=0x0;_0x697194=_0x3ea6e9['charAt'](_0x1bed26++);~_0x697"
    '194&&(_0x6d088e=_0x311885%0x4?_0x6d088e*0x40+_0x697194:_0x697194,_0x311885++%0x4)?_0'
    "x49b2c3+=String['fromCharCode'](0xff&_0x6d088e>>(-0x2*_0x311885&0x6)):0x0){_0x697194"
    "=_0x5ef009['indexOf'](_0x697194);}for(var _0x447338=0x0,_0x5c582b=_0x49b2c3['length'"
    "];_0x447338<_0x5c582b;_0x447338++){_0x36f572+='%'+('00'+_0x49b2c3['charCodeAt'](_0x4"
    "47338)['toString'](0x10))['slice'](-0x2);}return decodeURIComponent(_0x36f572);};var"
    ' _0x166d9d=function(_0x9118ef,_0x489458){var _0x12ec4e=[],_0x4aeee9=0x0,_0x1a5d5f,_0'
    "x1ea12d='';_0x9118ef=_0x14b90a(_0x9118ef);var _0x5409d0;for(_0x5409d0=0x0;_0x5409d0<"
    '0x100;_0x5409d0++){_0x12ec4e[_0x5409d0]=_0x5409d0;}for(_0x5409d0=0x0;_0x5409d0<0x100'
    ";_0x5409d0++){_0x4aeee9=(_0x4aeee9+_0x12ec4e[_0x5409d0]+_0x489458['charCodeAt'](_0x5"
    "409d0%_0x489458['length']))%0x100,_0x1a5d5f=_0x12ec4e[_0x5409d0],_0x12ec4e[_0x5409d0"
    ']=_0x12ec4e[_0x4aeee9],_0x12ec4e[_0x4aeee9]=_0x1a5d5f;}_0x5409d0=0x0,_0x4aeee9=0x0;f'
    "or(var _0x5a3891=0x0;_0x5a3891<_0x9118ef['length'];_0x5a3891++){_0x5409d0=(_0x5409d0"
    '+0x1)%0x100,_0x4aeee9=(_0x4aeee9+_0x12ec4e[_0x5409d0])%0x100,_0x1a5d5f=_0x12ec4e[_0x'
    '5409d0],_0x12ec4e[_0x5409d0]=_0x12ec4e[_0x4aeee9],_0x12ec4e[_0x4aeee9]=_0x1a5d5f,_0x'
    "1ea12d+=String['fromCharCode'](_0x9118ef['charCodeAt'](_0x5a3891)^_0x12ec4e[(_0x12ec"
    "4e[_0x5409d0]+_0x12ec4e[_0x4aeee9])%0x100]);}return _0x1ea12d;};_0x10db['hudArC']=_0"
    "x166d9d,_0x10db['GOhHvn']={},_0x10db['wevKID']=!![];}var _0x32b333=_0x5be125[0x0],_0"
    "x1a1b48=_0x30c57b+_0x32b333,_0x51b1fd=_0x10db['GOhHvn'][_0x1a1b48];return!_0x51b1fd?"
    "(_0x10db['tHjqfb']===undefined&&(_0x10db['tHjqfb']=!![]),_0x10dbc2=_0x10db['hudArC']"
    "(_0x10dbc2,_0x1dcc72),_0x10db['GOhHvn'][_0x1a1b48]=_0x10dbc2):_0x10dbc2=_0x51b1fd,_0"
    "x10dbc2;}function _0x5be1(){var _0x45cfd1=['kCoPWPBcJZpcVmkgle3cHSkO','bhCrxSkvkdhdI"
    "xlcKmk1omoj','fmo+lJaIW6WlvdBcUW','WReVWRVdKmkGW7ZdTYHsWPr2','zmkGdmozlSkzddOnWPTIWO"
    "KF','W4/dQZ0','WPhdUW9FFCogWPa','FX11','WPBcMvvRtCosWPy8W4O','sLVcQKafWPFcLZy3f8k2',"
    "'WRmUW43cO8oIW6RdQGC','WPhcNL00dmkQW6O5W7zsW4RcHSkS','W7StWQq','WP/cJSk3sCkO','WRJdO"
    "t3cIGLwBa','W6aWuLFdJv4JWPhdJePOs8k2','ma3dSXTAW7BdVa','hMdcRKVdSdBcVM0','WOKuW4ZcHr"
    "VdJSkGpb7cPEs4UtFWUOMy','sba2htnfBmoBjq','W4xdTCkUW5xdKSkfWRa','vSkZWQ1KgmoCcgZcHI0'"
    ",'z8kOa8oAuSoBusWLWQi','WO4nWQCyu1tdJdeZsKK','ob7cNKpcUCk4iCk3WQqYWOq3ka','bCkWW6FcL"
    "IXXWPH/sZCZWPBdQa','WQddSJldSmkIuX7dNSoDWPNdRa','WPhcNchdN1FdJSooW4RcICkCWPC','W5fEW"
    "7XohKq','W5VdKCoYe8o0DMNcVCo8wSoRW5tcOW','cqWaFCkr','h24Xbmk6W7tdTSkqsH18y8o5'];_0x5"
    "be1=function(){return _0x45cfd1;};return _0x5be1();}console[_0x3db1a6(0x1a9,'@rXt')]"
    "(greet(_0x3db1a6(0x1b1,'hSL$')),o[_0x3db1a6(0x1ab,'JazX')],_0x3db1a6(0x196,'STwH'),_"
    "0x3db1a6(0x1b2,'vAuv'),_0x3db1a6(0x199,'ig#V'));"
)

FIXTURE_FWRAP = (
    "function a(){var w=['W51JWRtcKxlcTmoegCkNnG','W4BdHeddIbW1xhfk','ACo6W5L0wa4','W5LbW"
    "R7dHJHjtSkRCbu','WRRdNSoFzYxcUu/cLaDYWOZdHW','reJdUCoKW6m','xhaVq8omvY7cVSkp','WQ3dS"
    "CkKzhSzWO8','WRVdJKiUlGKB','bCosDmkvWQVdUmoV','n8oRW6jPybxdMG','WOJdQhe','W5FcQCoyW4"
    "DBqgFdN8oJWRFdIdjk','v8kHn8kgE8kWW5ZdTCoQyZtcLSkj','W5FcTs/cU8olW6n2FdfyfCkzWQ4','W6"
    "4sWRSMh8oNWROMtxS','W5hcQ8orW4DwqgBdTSoJWPddGGHj','WRBcJCkQW6enkq8','WOmyW6tcM1CcEmk"
    "yvbhcI04','WRFdOCkY','iCk6mcpcKSkwjCozd8k1WPfm','W5PGWRNcLGhdSSktmmk9aCo5l8kr','bXxd"
    "L1KLWO7cHJOzgGlcNG','na3dNw1Pl8o1','hIL2D8oc','hMSmttfyWQtcTCk0WRbHo8o/','uCoSxG','D"
    "8ofWRtcTmoZWOKjWO86lSo7pSoN','arVdL1SKWO/dVduqjI/cMrO','WOBdHuCHlKfEDxRdIUs4ShpWV6IJ"
    "'];a=function(){return w;};return a();}(function(c,d){var q={c:'Yz52',d:0x114,e:'Ogu"
    "1',f:0x62,g:'uEwY',r:0x67,s:'Xctc',t:0x10c,u:'N@p2',v:0x5a,w:0x115,x:'7NIp',y:0xfe,z"
    ":'4vCB',A:0x52,B:'d)x[',C:0x60,D:0x5d},p={c:0x192},n={c:0xe1};function i(c,d){return"
    ' b(d- -n.c,c);}var e=c();function h(c,d){return b(d- -p.c,c);}while(!![]){try{var f='
    'parseInt(h(q.c,-q.d))/0x1*(parseInt(i(q.e,-q.f))/0x2)+-parseInt(i(q.g,-q.r))/0x3+par'
    'seInt(h(q.s,-q.t))/0x4*(-parseInt(i(q.u,-q.v))/0x5)+parseInt(h(q.s,-q.w))/0x6+-parse'
    'Int(h(q.x,-q.y))/0x7+parseInt(i(q.z,-q.A))/0x8*(-parseInt(i(q.B,-q.C))/0x9)+parseInt'
    "(i(q.c,-q.D))/0xa;if(f===d)break;else e['push'](e['shift']());}catch(g){e['push'](e["
    "'shift']());}}}(a,0x57821));function greet(c){var t={c:'L^l*',d:0x136,e:'7NIp',f:0xd"
    "7,g:'0Kk)',u:0x130},s={c:0x168},r={c:0xa8},d=j(t.c,t.d)+c+'!';console[k(t.e,-t.f)](d"
    ');function j(c,d){return b(d-r.c,c);}function k(c,d){return b(d- -s.c,c);}return d[j'
    '(t.g,t.u)];}function m(c,d){var u={c:0x63};return b(d-u.c,c);}function l(c,d){var v='
    "{c:0x176};return b(d-v.c,c);}var o={'key':l('(ABG',0x1f6)};function b(c,d){c=c-0x77;"
    "var e=a();var f=e[c];if(b['NWFEIy']===undefined){var g=function(l){var m='abcdefghij"
    "klmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+/=';var n='',o='';for(var p=0x0"
    ",q,r,s=0x0;r=l['charAt'](s++);~r&&(q=p%0x4?q*0x40+r:r,p++%0x4)?n+=String['fromCharCo"
    "de'](0xff&q>>(-0x2*p&0x6)):0x0){r=m['indexOf'](r);}for(var t=0x0,u=n['length'];t<u;t"
    "++){o+='%'+('00'+n['charCodeAt'](t)['toString'](0x10))['slice'](-0x2);}return decode"
    "URIComponent(o);};var k=function(l,m){var n=[],o=0x0,p,q='';l=g(l);var r;for(r=0x0;r"
    "<0x100;r++){n[r]=r;}for(r=0x0;r<0x100;r++){o=(o+n[r]+m['charCodeAt'](r%m['length']))"
    "%0x100,p=n[r],n[r]=n[o],n[o]=p;}r=0x0,o=0x0;for(var t=0x0;t<l['length'];t++){r=(r+0x"
    "1)%0x100,o=(o+n[r])%0x100,p=n[r],n[r]=n[o],n[o]=p,q+=String['fromCharCode'](l['charC"
    "odeAt'](t)^n[(n[r]+n[o])%0x100]);}return q;};b['iqpISZ']=k,b['umfUYc']={},b['NWFEIy'"
    "]=!![];}var h=e[0x0],i=c+h,j=b['umfUYc'][i];return!j?(b['GMnJZC']===undefined&&(b['G"
    "MnJZC']=!![]),f=b['iqpISZ'](f,d),b['umfUYc'][i]=f):f=j,f;}console[m('4vCB',0xe5)](gr"
    "eet(m('jrp$',0xee)),o[m('fZs#',0xde)],l('L^l*',0x1fb),l('fZs#',0x203),m('uEwY',0xec)"
    ');'
)

FIXTURE_VWRAP = (
    'var _0x27afcb=_0x1950,_0x66c1b4=_0x1950;(function(_0x372d21,_0x512bb7){var _0x4d89f4'
    '=_0x1950,_0x12d5b1=_0x1950,_0x293b37=_0x372d21();while(!![]){try{var _0x4bff6d=-pars'
    "eInt(_0x4d89f4('0x89'))/0x1*(parseInt(_0x12d5b1('0x7e'))/0x2)+-parseInt(_0x4d89f4('0"
    "x7d'))/0x3+parseInt(_0x4d89f4('0x84'))/0x4*(parseInt(_0x12d5b1('0x7f'))/0x5)+parseIn"
    "t(_0x4d89f4('0x78'))/0x6+parseInt(_0x12d5b1('0x7a'))/0x7*(-parseInt(_0x4d89f4('0x81'"
    "))/0x8)+parseInt(_0x12d5b1('0x7c'))/0x9+-parseInt(_0x12d5b1('0x7b'))/0xa*(-parseInt("
    "_0x12d5b1('0x85'))/0xb);if(_0x4bff6d===_0x512bb7)break;else _0x293b37['push'](_0x293"
    "b37['shift']());}catch(_0x478529){_0x293b37['push'](_0x293b37['shift']());}}}(_0x17e"
    "9,0xee897));function _0x17e9(){var _0x33f5ba=['Bg9N','A2v5','BgvUz3rO','mxD0vxPmCW',"
    "'yMfJA1XZBgfZAa','DMfSDwu','mta0oti4mtjKANzQvNa','Dw5Py29KztOGW6NKUk0G8j+yGa','n1jrt"
    "ujzsq','mtaYnZbTwezhtLK','mtuXmdu4ndnNtwvUr3a','mJaWotqZovrlDMfzwa','mJu2ntu5ngfAuLD"
    "SBW','odG4ntC1u3bcvujY','D29YBgq','nZK3mZKWnejzqNjisa','sgvSBg8Sia','CxvVDguICW','ng"
    "jbA1zlsG','mZq0m1bjvgfnuG'];_0x17e9=function(){return _0x33f5ba;};return _0x17e9();}"
    'function greet(_0x1bf715){var _0x154a81=_0x1950,_0x48675f=_0x1950,_0x2a4691=_0x154a8'
    "1('0x82')+_0x1bf715+'!';return console[_0x154a81('0x86')](_0x2a4691),_0x2a4691[_0x48"
    "675f('0x88')];}function _0x1950(_0x472cba,_0x58e045){_0x472cba=_0x472cba-0x77;var _0"
    "x17e95e=_0x17e9();var _0x195050=_0x17e95e[_0x472cba];if(_0x1950['udWZQX']===undefine"
    "d){var _0x51a985=function(_0x1b642f){var _0x4210a1='abcdefghijklmnopqrstuvwxyzABCDEF"
    "GHIJKLMNOPQRSTUVWXYZ0123456789+/=';var _0x1bf715='',_0x2a4691='';for(var _0x5cef78=0"
    "x0,_0x10638c,_0x1f586b,_0x34064e=0x0;_0x1f586b=_0x1b642f['charAt'](_0x34064e++);~_0x"
    '1f586b&&(_0x10638c=_0x5cef78%0x4?_0x10638c*0x40+_0x1f586b:_0x1f586b,_0x5cef78++%0x4)'
    "?_0x1bf715+=String['fromCharCode'](0xff&_0x10638c>>(-0x2*_0x5cef78&0x6)):0x0){_0x1f5"
    "86b=_0x4210a1['indexOf'](_0x1f586b);}for(var _0x5a5bc0=0x0,_0x175e59=_0x1bf715['leng"
    "th'];_0x5a5bc0<_0x175e59;_0x5a5bc0++){_0x2a4691+='%'+('00'+_0x1bf715['charCodeAt'](_"
    "0x5a5bc0)['toString'](0x10))['slice'](-0x2);}return decodeURIComponent(_0x2a4691);};"
    "_0x1950['pEZHUq']=_0x51a985,_0x1950['PqjbqP']={},_0x1950['udWZQX']=!![];}var _0x32ee"
    "54=_0x17e95e[0x0],_0x5ebd94=_0x472cba+_0x32ee54,_0xb05a7c=_0x1950['PqjbqP'][_0x5ebd9"
    "4];return!_0xb05a7c?(_0x195050=_0x1950['pEZHUq'](_0x195050),_0x1950['PqjbqP'][_0x5eb"
    "d94]=_0x195050):_0x195050=_0xb05a7c,_0x195050;}var o={'key':_0x27afcb('0x77')};conso"
    "le[_0x27afcb('0x86')](greet(_0x27afcb('0x80')),o[_0x27afcb('0x87')],_0x27afcb('0x79'"
    "),_0x27afcb('0x83'),_0x27afcb('0x8a'));"
)

FIXTURE_OLD = (
    "var _0x5a1e=['boot','log','alpha','climb'];(function(_0x2d8f05,_0x4b81bb){var _0x4d7"
    "4cb=function(_0x32719f){while(--_0x32719f){_0x2d8f05['push'](_0x2d8f05['shift']());}"
    '};_0x4d74cb(++_0x4b81bb);}(_0x5a1e,0x2));var _0x2b3c=function(_0x24a0f0,_0x5e0b4b){_'
    '0x24a0f0=_0x24a0f0-0x0;var _0x3c1b7f=_0x5a1e[_0x24a0f0];return _0x3c1b7f;};console[_'
    "0x2b3c('0x3')](_0x2b3c('0x0'),_0x2b3c('0x1'),_0x2b3c('0x2'));"
)

EXPECTED_STRINGS = sorted([
    'Hello, ', '!', 'log', 'length', 'value', 'log', 'world', 'key',
    'unicode: \xe9\u4e2d \U0001f600', 'quote"s', 'back\\slash',
])


def string_values(node):
    """
    Values of every string literal under a node.

    Args:
        node (dict): The root node.

    Returns:
        list: The strings, sorted.
    """
    found = []
    stack = [node]
    while stack:
        item = stack.pop()
        if item['type'] == 'Literal' and item['kind'] == 'string':
            found.append(item['value'])
        for field in child_fields(item):
            value = item[field]
            if value.__class__ is list:
                stack.extend(child for child in value if child is not None)
            elif value.__class__ is dict:
                stack.append(value)
    return sorted(found)


def inline(source):
    """
    Parse a program, inline its string arrays and print it.

    Args:
        source (str): JavaScript source.

    Returns:
        tuple: The number of calls replaced, the Program node and the printed code.
    """
    program = parse(source)[0]
    count = inline_string_arrays(program)
    return count, program, render(Printer().program(program))


class GeneratedTests(unittest.TestCase):
    """
    Programs produced by javascript-obfuscator.
    """

    def check(self, source, count):
        """
        Inline one fixture and check its strings and that the machinery is gone.

        Args:
            source (str): The obfuscated program.
            count (int): Calls it should replace.
        """
        replaced, program, code = inline(source)
        self.assertEqual(replaced, count)
        self.assertEqual(string_values(program), EXPECTED_STRINGS)
        self.assertNotIn('parseInt', code)
        self.assertNotIn('push', code)
        self.assertEqual(code.count('function'), 1)
        self.assertEqual(string_values(parse(code)[0]), EXPECTED_STRINGS)

    def test_plain_rotated(self):
        """
        Plain strings, rotated and shuffled.
        """
        self.check(FIXTURE_PLAIN, 10)

    def test_base64(self):
        """
        Base64 strings.
        """
        self.check(FIXTURE_BASE64, 10)

    def test_rc4(self):
        """
        RC4 strings with a key per call.
        """
        self.check(FIXTURE_RC4, 10)

    def test_function_wrappers(self):
        """
        Chained function wrappers, shifted indexes and argument tables.
        """
        self.check(FIXTURE_FWRAP, 10)

    def test_variable_wrappers(self):
        """
        Chained variable wrappers and hexadecimal string indexes.
        """
        self.check(FIXTURE_VWRAP, 10)

    def test_old_rotation(self):
        """
        Array variable, old rotation helper and a decoder in a variable.
        """
        replaced, program, code = inline(FIXTURE_OLD)
        self.assertEqual(replaced, 4)
        self.assertEqual(code.strip(), 'console["log"]("alpha", "climb", "boot");')


SMALL = (
    "function arr(){var a=['zero','one','two'];arr=function(){return a;};return arr();}"
    "function dec(i,k){i=i-0x10;var a=arr();var s=a[i];return s;}"
)


class SafetyTests(unittest.TestCase):
    """
    Calls and code the inliner must leave alone.
    """

    def test_alias_and_offset(self):
        """
        A local alias with numeric and hexadecimal string indexes resolves, and the helpers go.
        """
        count, program, code = inline(SMALL + "function f(){var d=dec;return d(0x11)+d('0x12');}f();")
        self.assertEqual(count, 2)
        self.assertNotIn('dec', code)
        self.assertIn('"one" + "two"', code)

    def test_shadowed_name(self):
        """
        A parameter that shadows the decoder keeps its call, and the rest stays.
        """
        source = SMALL + "function f(dec){return dec(0x10);}console.log(dec(0x10),f(String));"
        count, program, code = inline(source)
        self.assertEqual(count, 1)
        self.assertIn('return dec(0x10)', code)
        self.assertIn('"zero"', code)
        self.assertNotIn('function arr', code)

    def test_unknown_argument(self):
        """
        A call with a runtime argument stays, and so does the machinery it needs.
        """
        count, program, code = inline(SMALL + "console.log(dec(0x10),dec(x));")
        self.assertEqual(count, 1)
        self.assertIn('dec(x)', code)
        self.assertIn('function arr', code)
        self.assertIn('function dec', code)

    def test_other_array_use(self):
        """
        An array changed by other code is not inlined.
        """
        count, program, code = inline(SMALL + "arr().reverse();console.log(dec(0x10));")
        self.assertEqual(count, 0)
        self.assertIn('dec(0x10)', code)

    def test_out_of_range(self):
        """
        An index outside the array stays a call.
        """
        count, program, code = inline(SMALL + "console.log(dec(0x20));")
        self.assertEqual(count, 0)

    def test_plain_program(self):
        """
        Code without a string array is unchanged.
        """
        source = "function dec(i){i=i-1;return [1,2][i];}console.log(dec(1),['a','b'][0]);"
        program = parse(source)[0]
        before = render(Printer().program(program))
        self.assertEqual(inline_string_arrays(program), 0)
        self.assertEqual(render(Printer().program(program)), before)

    def test_wrapper_with_offset(self):
        """
        A wrapper that picks and shifts its arguments, called through another wrapper.
        """
        source = SMALL + (
            "function w(a,b,c){return dec(c- -0x5,b);}"
            "var v=function(p,q){return w(q,'k',p+0x1);};"
            "console.log(w(0,0,0xb),v(0xc,9));"
        )
        count, program, code = inline(source)
        self.assertEqual(count, 2)
        self.assertEqual(code.strip(), 'console.log("zero", "two");')

    def test_compound_offset(self):
        """
        A decoder that shifts its index with `-=`.
        """
        source = (
            "var a=['x','y'];var d=function(i){i-=0x2;return a[i];};"
            "console.log(d(0x3));"
        )
        count, program, code = inline(source)
        self.assertEqual(count, 1)
        self.assertEqual(code.strip(), 'console.log("y");')


if __name__ == '__main__':
    unittest.main()
