"""
Registers that compiled AArch64 code and the shared stubs agree on.

Every name here comes from the engine source of oven-sh/WebKit at commit
d5aeaf8c9da331994dff962d76f65a3e219e725b, under `Source/JavaScriptCore`:

* `aot/stubs/AOTConvention.h` gives `thisGPR` x8, `countGPR` x9, `calleeGPR`
  x10 and `valueEntryGPR` x11 for `CPU(ARM64)`, and makes the direct argument
  registers the eight argument registers of the platform;
* `aot/stubs/AOTStubRegisters.h` gives `cellCageBaseGPR` x25, `throwWordGPR`
  x16, the `StubRegister` table (T9 is x9, the stub immediate and the short
  stub immediate; A2 is x2, the receiver at a site) and `instanceGPR`, which is
  `GPRInfo::jitDataRegister`;
* `jit/GPRInfo.h` gives `jitDataRegister` x26, `numberTagRegister` x27 and
  `notCellMaskRegister` x28 for ARM64;
* `aot/machine/AOTMachineTargetARM64.cpp` pins x18 and x25 to x28.
"""

THIS_REGISTER = 'x8'
COUNT_REGISTER = 'x9'
CALLEE_REGISTER = 'x10'
VALUE_ENTRY_REGISTER = 'x11'
IMMEDIATE_REGISTER = 'x9'
RECEIVER_AT_SITE_REGISTER = 'x2'
THROW_WORD_REGISTER = 'x16'
INSTANCE_REGISTER = 'x26'
CAGE_REGISTER = 'x25'
NUMBER_TAG_REGISTER = 'x27'
NOT_CELL_MASK_REGISTER = 'x28'
FRAME_REGISTER = 'x29'
LINK_REGISTER = 'x30'
STACK_REGISTER = 'sp'
ZERO_REGISTER = 'xzr'
RESULT_REGISTER = 'x0'
ARGUMENT_REGISTERS = ('x0', 'x1', 'x2', 'x3', 'x4', 'x5', 'x6', 'x7')
NUMBER_TAG = 0xFFFE000000000000
NOT_CELL_MASK = NUMBER_TAG | 0x2
CALLER_SAVED = tuple('x{}'.format(number) for number in range(19)) + (LINK_REGISTER,)
STUB_CLOBBERED = tuple('x{}'.format(number) for number in range(9, 18)) + (LINK_REGISTER,)
TRACKED = tuple('x{}'.format(number) for number in range(25) if number != 18)
PINNED = (CAGE_REGISTER, INSTANCE_REGISTER, NUMBER_TAG_REGISTER, NOT_CELL_MASK_REGISTER)
DEFAULT_STUB_READS = tuple('x{}'.format(number) for number in range(16))
CLOSURE_CAPTURES_OFFSET = 0x28
