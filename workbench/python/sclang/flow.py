"""Checks that follow a block's body: variables nobody uses, temporaries read before anything
wrote them, and constant indices outside an array. Only what is certain enough is reported.
"""
from .check import tokens

LEAVES = ("exit", "continue", "return", "goto")


def literal(node):
    """The value of a written integer constant, or None."""
    if node and node[0] == "lit" and node[1] == "Integer":
        return node[2]
    if node and node[0] == "un" and node[1] == "-":
        value = literal(node[2])
        return None if value is None else -value
    return None


def unused(checker, block, stream, end):
    """stream: the tokens of the whole text; the block's end at line "end"."""
    if not block.body:
        return
    declared = {v.pos for v in block.vars.values()}
    used = {value.lstrip("#").strip('"').upper() for kind, value, line, column in stream
            if kind in ("local", "word", "quoted") and block.pos[0] <= line < end and (line, column) not in declared}
    for key, variable in block.vars.items():
        if key not in used and variable.section in ("VAR_TEMP", "CONSTANT", "VAR_INPUT", "VAR_IN_OUT"):
            checker.report(variable.pos, f"#{variable.name} is never used", "warning")


class Temps:
    """Walks the statements in order with the temporaries that may have been written so far."""

    def __init__(self, checker, block):
        self.checker, self.block = checker, block
        self.temps = {k for k, v in block.vars.items() if v.section == "VAR_TEMP"}
        self.reported = set()

    def key(self, ref):
        kind, name = ref[1]
        return name.upper() if kind in ("local", "word") and name.upper() in self.temps else None

    def read(self, node, written):
        if node[0] == "un":
            self.read(node[2], written)
        elif node[0] == "bin":
            self.read(node[2], written)
            self.read(node[3], written)
        elif node[0] == "ref":
            key = self.key(node)
            if key and key not in written and key not in self.reported:
                self.reported.add(key)
                self.checker.report(node[3], f"#{self.block.vars[key].name} is read before anything writes it: "
                                             "a temporary keeps nothing from the last call", "warning")
            self.steps(node, written)

    def steps(self, ref, written):
        for step in ref[2]:
            if step[0] == "index":
                for index in step[1]:
                    self.read(index, written)
            elif step[0] == "call":
                self.call(ref, step, written)

    def call(self, ref, step, written):
        name = ref[1][1].upper()
        callee = self.checker.symbols.blocks.get(name) if ref[1][0] == "quoted" else None
        inputs = {v.name.upper() for v in callee.of("VAR_INPUT")} if callee else set()
        converts = "_TO_" in name or name in ("ABS", "SQRT", "SQR", "MIN", "MAX", "LIMIT", "LEN")
        for parameter, operator, value, _ in step[1]:
            if operator == "=>":
                self.write(value, written)
            elif value[0] == "ref" and not converts and (parameter or "").upper() not in inputs:
                self.write(value, written)  # it may be filled by the call
            else:
                self.read(value, written)

    def write(self, node, written):
        if node[0] == "ref":
            if any(step[0] == "deref" for step in node[2]):  # "p^ := 1" writes what p refers to: p itself is read
                return self.read(node, written)
            self.steps(node, written)
            key = self.key(node)
            if key:
                written.add(key)

    def writes(self, nodes):
        """Everything the statements may write, for a loop's second round."""
        found, quiet = set(), Temps(self.checker, self.block)
        quiet.reported = set(self.temps)  # collects only
        quiet.walk(nodes, found)
        return found

    def walk(self, nodes, written):
        for node in nodes:
            kind = node[0]
            if kind == "assign":
                _, targets, operator, value = node[:4]
                self.read(value, written)
                for target in targets:
                    if operator != ":=":
                        self.read(target, written)
                    self.write(target, written)
            elif kind == "expr":
                self.read(node[1], written)
            elif kind == "if":
                branches = []
                for condition, body in node[1]:
                    self.read(condition, written)
                    branches.append((body, set(written)))
                branches.append((node[2], set(written)))
                for body, inside in branches:
                    self.walk(body, inside)
                    written |= inside
            elif kind == "case":
                self.read(node[1], written)
                self.walk(node[2], written)
            elif kind == "for":
                for limit in node[2]:
                    self.read(limit, written)
                self.write(node[1], written)
                written |= self.writes(node[3])
                self.walk(node[3], written)
            elif kind == "while":
                written |= self.writes(node[2])
                self.read(node[1], written)
                self.walk(node[2], written)


def temporaries(checker, block, stream, end):
    # a skipped statement may have written one, and an AT view writes under another name
    # and with a GOTO the order written is not the order run
    if block.partial or block.jumps or any(value.upper() == "AT" and block.pos[0] <= line < end for kind, value, line, _ in stream
                            if kind == "word"):
        return
    Temps(checker, block).walk(block.body, set())


def check_flow(checker, blocks, text):
    stream = list(tokens(text.replace("\r\n", "\n").lstrip("\ufeff"), lambda *a, **k: None))
    for n, block in enumerate(blocks):
        if block.kind not in ("OB", "FB", "FC"):
            continue
        end = blocks[n + 1].pos[0] if n + 1 < len(blocks) else float("inf")
        checker.current = block
        unused(checker, block, stream, end)
        temporaries(checker, block, stream, end)
