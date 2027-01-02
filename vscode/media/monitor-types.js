"use strict";
// Data types of the watch table: which display formats each has, how a value is shown, and whether what was
// typed as a new value is one of that type. Also loaded by node, to test it.
(exports => {
  const INTEGERS = {  // type -> [bits, signed]
    SInt: [8, true], Int: [16, true], DInt: [32, true], LInt: [64, true],
    USInt: [8, false], UInt: [16, false], UDInt: [32, false], ULInt: [64, false],
    Byte: [8, false], Word: [16, false], DWord: [32, false], LWord: [64, false], Date: [16, false], Time_Of_Day: [32, false],
  };
  const BIT_STRINGS = ["Byte", "Word", "DWord", "LWord"];
  const TIMES = ["Time", "LTime"];  // milliseconds here
  const FLOATS = ["Real", "LReal"];
  // what an OPC UA server calls its types -> the PLC's name
  const FROM_SERVER = { Boolean: "Bool", SByte: "SInt", Byte: "Byte", Int16: "Int", UInt16: "UInt", Int32: "DInt",
    UInt32: "UDInt", Int64: "LInt", UInt64: "ULInt", Float: "Real", Double: "LReal", String: "String" };
  // the variant softplc's server gives each PLC type: a declared type is believed only when it agrees
  const VARIANT = { Bool: "Boolean", SInt: "SByte", USInt: "Byte", Byte: "Byte", Int: "Int16", UInt: "UInt16", Word: "UInt16",
    DInt: "Int32", UDInt: "UInt32", DWord: "UInt32", LInt: "Int64", ULInt: "UInt64", LWord: "UInt64", Real: "Float",
    LReal: "Double", Time: "Int32", LTime: "Int64", String: "String", Char: "String", Date: "UInt16", Time_Of_Day: "UInt32" };

  // the PLC type of a variable, from what its source declares and what the server says
  function typeOf(declared, server) {
    if (declared && (!server || VARIANT[declared] === server)) return declared;
    return FROM_SERVER[server] || server || "";
  }

  function formats(type) {
    if (type === "Bool") return ["Auto", "Bool", "DEC"];
    if (FLOATS.includes(type)) return ["Auto", type, "Scientific", "HEX", "BIN"];
    if (TIMES.includes(type)) return ["Auto", "Time", "DEC", "HEX"];
    if (type === "String" || type === "Char") return ["Auto"];
    const bits = INTEGERS[type]?.[0];
    const all = ["Auto", "DEC", "DEC unsigned", "HEX", "BIN", "OCT"];
    if (!bits) return [...all, "Bool", "Real", "LReal", "Time", "Char"];
    return [...all, ...(bits <= 16 ? ["Char"] : []), ...(bits === 32 ? ["Real", "Time"] : []), ...(bits === 64 ? ["LReal"] : [])];
  }

  function time(ms) {
    let left = Math.abs(Math.trunc(ms)), out = "";
    for (const [unit, size] of [["d", 86400000], ["h", 3600000], ["m", 60000], ["s", 1000], ["ms", 1]]) {
      const n = Math.floor(left / size);
      if (n) out += `${n}${unit}`;
      left %= size;
    }
    return `T#${ms < 0 ? "-" : ""}${out || "0ms"}`;
  }

  const digits = (value, n) => {
    if (!Number.isFinite(value)) return String(value);
    const text = String(Number(value.toPrecision(n)));
    return /[.eE]/.test(text) ? text : `${text}.0`;
  };

  // the bits of a number as a type of this width holds them
  function pattern(value, type) {
    if (FLOATS.includes(type)) {
      const view = new DataView(new ArrayBuffer(8));
      if (type === "Real") { view.setFloat32(0, value); return [BigInt(view.getUint32(0)), 32]; }
      view.setFloat64(0, value);
      return [view.getBigUint64(0), 64];
    }
    const bits = INTEGERS[type]?.[0] || (TIMES.includes(type) ? (type === "Time" ? 32 : 64) : value < -2147483648 || value > 4294967295 ? 64 : 32);
    return [BigInt.asUintN(bits, BigInt(Math.trunc(value))), bits];
  }

  function show(value, how, type) {
    if (value === undefined || value === null) return "";
    if (how && !formats(type).includes(how)) how = "Auto";
    if (typeof value === "string") return type === "Char" ? `'${value}'` : value;
    if (Array.isArray(value)) return `[${value.join(", ")}]`;
    how ||= "Auto";
    if (how === "Auto")
      how = type === "Bool" || typeof value === "boolean" ? "Bool" : TIMES.includes(type) ? "Time" : FLOATS.includes(type) ? type
        : BIT_STRINGS.includes(type) ? "HEX" : "DEC";
    if (how === "Bool") return value ? "TRUE" : "FALSE";
    const number = Number(value);
    if (how === "Real" || how === "LReal") {
      if (FLOATS.includes(type) || !Number.isInteger(number)) return digits(number, how === "Real" ? 7 : 15);
      const view = new DataView(new ArrayBuffer(8));  // an integer's bits read as a floating point number
      if (how === "Real") { view.setUint32(0, Number(BigInt.asUintN(32, BigInt(number)))); return digits(view.getFloat32(0), 7); }
      view.setBigUint64(0, BigInt.asUintN(64, BigInt(number)));
      return digits(view.getFloat64(0), 15);
    }
    if (how === "Scientific") return number.toExponential(type === "Real" ? 6 : 14);
    if (how === "Time") return time(number);
    if (how === "DEC") return String(number);
    const [held, bits] = pattern(number, type);
    if (how === "DEC unsigned") return String(held);
    if (how === "Char") return bits && held > 31n && held < 65536n ? `'${String.fromCharCode(Number(held))}'` : `16#${held.toString(16).toUpperCase()}`;
    const [base, mark] = how === "HEX" ? [16, "16#"] : how === "BIN" ? [2, "2#"] : [8, "8#"];
    const width = how === "HEX" ? Math.ceil(bits / 4) : how === "BIN" ? bits : 0;
    return mark + held.toString(base).toUpperCase().padStart(width, "0");
  }

  const wrong = error => ({ error });

  function whole(text) {
    const plain = text.replace(/_/g, "");
    let found = /^([+-]?)(\d+)$/.exec(plain);
    if (found) return { number: BigInt(found[2]) * (found[1] === "-" ? -1n : 1n) };
    found = /^(?:(?:B|W|DW|LW)#)?(16|8|2)#([0-9A-F]+)$/i.exec(plain);
    if (found) {
      const digits = { 16: /^[0-9a-f]+$/i, 8: /^[0-7]+$/, 2: /^[01]+$/ }[found[1]];
      if (digits.test(found[2])) return { number: BigInt({ 16: "0x", 8: "0o", 2: "0b" }[found[1]] + found[2]), bitwise: true };
    }
    return null;
  }

  // what was typed, as the value to send: {value: text} or {error: why it is none}
  function parse(typed, type) {
    const text = String(typed).trim();
    if (!text) return wrong("type a value");
    if (type === "Bool") {
      if (/^(true|1)$/i.test(text)) return { value: "true" };
      if (/^(false|0)$/i.test(text)) return { value: "false" };
      return wrong("Bool takes TRUE, FALSE, 1 or 0");
    }
    if (FLOATS.includes(type)) {
      const plain = text.replace(/^L?REAL#/i, "").replace(/_/g, "");
      const number = /^[+-]?(\d+(\.\d*)?|\.\d+)(e[+-]?\d+)?$/i.test(plain) ? Number(plain) : NaN;
      if (!Number.isFinite(number) || (type === "Real" && Math.abs(number) > 3.402823e38)) return wrong(`${type} takes a number, like 66.4 or 1.5E3`);
      return { value: String(number) };
    }
    if (TIMES.includes(type)) {
      const limit = type === "Time" ? 2147483647n : 9223372036854775807n;
      let ms = whole(text)?.number;
      const literal = /^(?:L?T|L?TIME)#(-?)((?:\d+(?:d|h|ms|m|s)_?)+)$/i.exec(text);
      if (literal) {
        ms = 0n;
        for (const [, n, unit] of literal[2].matchAll(/(\d+)(d|h|ms|m|s)/gi))
          ms += BigInt(n) * { d: 86400000n, h: 3600000n, m: 60000n, s: 1000n, ms: 1n }[unit.toLowerCase()];
        if (literal[1]) ms = -ms;
      }
      if (ms === undefined || ms > limit || ms < -limit - 1n) return wrong(`${type} takes T#1s500ms, or milliseconds`);
      return { value: String(ms) };
    }
    if (type === "String") return { value: /^'.*'$/.test(text) ? text.slice(1, -1) : text };
    if (type === "Char") {
      const one = /^'.'$/.test(text) ? text[1] : text;
      return one.length === 1 ? { value: one } : wrong("Char takes one character, like 'a'");
    }
    const known = INTEGERS[type];
    if (!known) return { value: text };  // a type not known here: the server judges
    const [bits, signed] = known;
    const low = signed ? -(1n << BigInt(bits - 1)) : 0n, high = (1n << BigInt(signed ? bits - 1 : bits)) - 1n;
    let found = whole(text);
    if (!found && bits <= 16 && /^'.'$/.test(text)) found = { number: BigInt(text.charCodeAt(1)) };
    if (!found) return wrong(`${type} takes a whole number from ${low} to ${high}`);
    let number = found.number;
    if (found.bitwise && signed && number >= 0n && number < 1n << BigInt(bits)) number = BigInt.asIntN(bits, number);  // 16#FFFF is -1
    if (number < low || number > high) return wrong(`${type} takes ${low} to ${high}`);
    return { value: String(number) };
  }

  // the PLC's address as typed, perhaps with opc.tcp:// and a port: {host} or {error}
  function address(typed) {
    const host = typed.trim().replace(/^opc\.tcp:\/\//, "").replace(/:\d+\/?$/, "");
    if (!host) return { error: "type the PLC's address, for example 192.168.0.1" };
    return /^[\w.-]+$/.test(host) ? { host } : { error: "type only the PLC's address, for example 192.168.0.1 (the bridge's own address is set in the side bar)" };
  }

  // one variable, written "DB".member or "DB"."member"
  const parts = name => (name.match(/"[^"]*"|[^."]+/g) || []).map(p => p.replace(/"/g, "")).join("\n");
  const same = (a, b) => a === b || parts(a) === parts(b);

  // a server reached directly, as typed: an address, perhaps with a port and opc.tcp://: {text, url} or {error}
  function endpoint(typed) {
    const [, host, port] = /^(?:opc\.tcp:\/\/)?([\w.-]+)(?::(\d{1,5}))?\/?$/i.exec(String(typed || "").trim()) || [];
    if (!host || port > 65535) return { error: "type an address, for example 192.168.0.1 or 127.0.0.1:4841" };
    return { text: port && +port !== 4840 ? `${host}:${port}` : host, url: `opc.tcp://${host}:${port || 4840}` };
  }

  // the same server over S7 communication: its port is 102, unless another one than OPC UA's was typed
  function s7(typed) {
    const { text, error } = endpoint(typed);
    return error ? { error } : { url: `s7://${text}` };
  }

  // names that S7 can't read, in words: {count, text}; "" when it reads them all. errors: {name: why}
  function notOverS7(names, errors) {
    const gone = names.filter(n => errors[n]), reasons = [...new Set(gone.map(n => errors[n].replace(/^no S7 address: /, "")))];
    return { count: gone.length, text: gone.length ? `S7 can't read ${gone.length} of ${names.length} variable${names.length > 1 ? "s" : ""}: ${reasons.slice(0, 2).join("; ")}${reasons.length > 2 ? "; \u2026" : ""}. OPC UA reads by name.` : "" };
  }

  // the data blocks that S7 can't read because of their optimized access
  const optimizedIn = errors => [...new Set(Object.values(errors).map(why => /^no S7 address: "([^"]+)" has optimized access/.exec(why)?.[1]).filter(Boolean))];

  // what of a history shows from one time to another: the points inside, and the last one before, whose value still
  // holds at the left edge. points: [[time, value]], in order
  function visible(points, from, to) {
    let first = points.findIndex(p => p[0] > from);
    if (first < 0) first = points.length;
    return points.slice(Math.max(0, first - 1)).filter(p => p[0] <= to).map(([t, v]) => [Math.max(t, from), v]);
  }
  // the y axis for these values, with some room; a constant one lies in the middle
  function room(values) {
    const real = values.filter(Number.isFinite);
    if (!real.length) return [0, 1];
    const low = Math.min(...real), high = Math.max(...real), pad = (high - low) * 0.08 || Math.abs(high) * 0.05 || 1;
    return [low - pad, high + pad];
  }

  Object.assign(exports, { visible, room, endpoint, s7, notOverS7, optimizedIn, same, typeOf, formats, show, parse, address });
})(typeof module === "object" ? module.exports : (window.types = {}));
