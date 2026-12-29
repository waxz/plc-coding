"use strict";
// The watch table's data types (media/monitor-types.js). Plain node: node vscode/test/types.js
const assert = require("assert");
const { typeOf, formats, show, parse } = require("../media/monitor-types");

assert.strictEqual(typeOf("Time", "Int32"), "Time");
assert.strictEqual(typeOf("Int", "Double"), "LReal", "the server wins when the declared type does not agree");
assert.strictEqual(typeOf(undefined, "Float"), "Real");
assert.ok(formats("Real").includes("Real") && formats("DInt").includes("Real") && formats("LWord").includes("LReal"));

assert.strictEqual(show(1.2200000286102295, "Auto", "Real"), "1.22");
assert.strictEqual(show(600, "Real", "Real"), "600.0");
assert.strictEqual(show(1.5, "HEX", "Real"), "16#3FC00000");
assert.strictEqual(show(1069547520, "Real", "DWord"), "1.5");
assert.strictEqual(show(-1, "HEX", "Int"), "16#FFFF");
assert.strictEqual(show(-1, "DEC unsigned", "Int"), "65535");
assert.strictEqual(show(255, "Auto", "Byte"), "16#FF");
assert.strictEqual(show(65, "Char", "Byte"), "'A'");
assert.strictEqual(show(61500, "Auto", "Time"), "T#1m1s500ms");
assert.strictEqual(show(true, "Auto", "Bool"), "TRUE");
assert.strictEqual(show(5, "Time", "Bool"), "TRUE", "a format the type has not is Auto");

const value = (text, type) => parse(text, type).value;
assert.ok(parse("66.4", "Int").error);
assert.ok(parse("2", "Bool").error);
assert.ok(parse("40000", "Int").error);
assert.ok(parse("-1", "UInt").error);
assert.ok(parse("2#12", "Byte").error);
assert.ok(parse("abc", "Real").error);
assert.strictEqual(value("66.4", "Real"), "66.4");
assert.strictEqual(value("1.5E3", "LReal"), "1500");
assert.strictEqual(value("16#FFFF", "Int"), "-1");
assert.strictEqual(value("16#FF", "Byte"), "255");
assert.strictEqual(value("T#1s500ms", "Time"), "1500");
assert.strictEqual(value("9223372036854775807", "LInt"), "9223372036854775807");
assert.strictEqual(value("true", "Bool"), "true");
const { address } = require("../media/monitor-types");
for (const text of [" 192.168.0.1 ", "opc.tcp://192.168.0.1:4840"]) assert.strictEqual(address(text).host, "192.168.0.1");
for (const text of ["", "https://bridge.example", "a b"]) assert.ok(address(text).error, text);
const { same } = require("../media/monitor-types");
for (const [a, b] of [['"Level".value', '"Level"."value"'], ['"A.b".c[1].d', '"A.b"."c[1]"."d"'], ['"Tag"', "Tag"]]) assert.ok(same(a, b), a);
for (const [a, b] of [['"A.b".c', '"A"."b"."c"'], ['"Level".value', '"Level".values']]) assert.ok(!same(a, b), a);

const { visible, room } = require("../media/monitor-types");
assert.deepStrictEqual(visible([[1, 9], [5, 2], [8, 3]], 4, 10), [[4, 9], [5, 2], [8, 3]], "the value before still holds at the left edge");
assert.deepStrictEqual([visible([[1, 9]], 4, 10), visible([], 4, 10)], [[[4, 9]], []]);
assert.deepStrictEqual([room([0, 100]), room([7, 7]), room([0]), room([])], [[-8, 108], [6.65, 7.35], [-1, 1], [0, 1]]);

console.log("types: PASSED");
