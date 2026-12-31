"""
The guide written beside lifted functions to explain the names the lifter invents.

Lifted code refers to engine state and to checks that JavaScript has no
syntax for. The guide lists each such name with what it stands for, so the
functions read on their own.
"""

PRELUDE_NAME = 'runtime.js'
PRELUDE = '''/*
 * Names used by the lifted functions that are not part of the program.
 *
 * $instance.<name>       State of the running engine instance, such as
 *                        $instance.globalObject, $instance.vm and
 *                        $instance.emptyString.
 * $builtin<n>            The engine's built-in object number n.
 * __<Operation>()        A call into the engine that the lifter has not
 *                        rendered as JavaScript yet; the name is the
 *                        engine's operation.
 * r_<register>           A value that several paths merge, named after the
 *                        machine register that held it.
 * goto L<address>        In a comment: control continues at the code for
 *                        that address, which could not be placed as
 *                        structured code.
 */

function $hasJSType(cell, typeName) {
  /* Whether the engine type of a cell is typeName, as JSType.h names it. */
}

function $hasTypeInfoFlag(cell, flagName) {
  /* Whether a cell's type carries the inline flag flagName, as JSTypeInfo.h names it. */
}

function $hasIndexingFlag(cell, flagName) {
  /* Whether a cell's indexing type has the flag flagName, as IndexingType.h names it. */
}

function $indexingTypeIs(cell, typeName) {
  /* Whether a cell's indexing type is typeName. */
}

function $indexingShapeIs(cell, shapeName) {
  /* Whether a cell stores its indexed properties in the shape shapeName. */
}

function $indexingShapeIn(cell, shapeNames) {
  /* Whether a cell stores its indexed properties in one of the shapes shapeNames. */
}
'''
