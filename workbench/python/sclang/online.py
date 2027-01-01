"""What an editor needs to show live values in a source, as TIA's "monitor" does: for each line the variables
read or written there, with the name an OPC UA server knows them by, and the conditions of IF, ELSIF, WHILE and
UNTIL as small trees the editor can evaluate.

Only what has a place in the PLC's data can be watched: DB members, tags, and the parameters and static
variables of a function block through an instance of it. Temporary variables and a function's parameters have
none, and an index that is not a number cannot be followed.
"""
from . import completion, ladder
from .completion import Context, bare, lex

UNSEEN = ("VAR_TEMP", "CONSTANT", "VAR_IN_OUT")
BINARY = [("OR",), ("XOR",), ("AND", "&"), ("=", "<>", "<", ">", "<=", ">="), ("+", "-"), ("*", "/", "MOD")]


def instances(context, block):
    """['"Motor_DB"', '"Line"."drive"']: where a function block's data lives."""
    if block is None or block.kind != "FB":
        return []
    found = []

    def walk(prefix, fb, depth):
        for var in fb.vars.values():
            if var.section in UNSEEN:
                continue
            inner = context.checker.resolve(var.type)
            if inner and inner[0] == "fb":
                path = f'{prefix}."{var.name}"'
                if inner[1].name.upper() == block.name.upper():
                    found.append(path)
                elif depth < 3:
                    walk(path, inner[1], depth + 1)

    for db in context.symbols.blocks.values():
        if db.kind == "DB" and db.type is not None:
            resolved = context.checker.resolve(db.type)
            if resolved and resolved[0] == "fb":
                if resolved[1].name.upper() == block.name.upper():
                    found.append(f'"{db.name}"')
                else:
                    walk(f'"{db.name}"', resolved[1], 1)
    return sorted(found)


def place(context, chain, instance):
    """(name for the server, type) of the chain [(kind, value, index or None)], or None."""
    kind, value, index = chain[0]
    name = bare(value)
    if kind == "local":
        variable = next((v for v in context.locals() if v.name.upper() == name.upper()), None)
        if not variable or variable.section in UNSEEN or not instance or context.block.kind != "FB":
            return None
        parts, declared = [instance, None], variable.type
    elif name.upper() in context.symbols.blocks:
        block = context.symbols.blocks[name.upper()]
        if block.kind != "DB" or len(chain) < 2:
            return None
        parts, declared = [f'"{block.name}"'], context.block_type(block)
    elif name.upper() in context.symbols.tags:
        tag = context.tags.get(name.upper())
        parts, declared = [f'"{tag["name"] if tag else name}"'], context.symbols.tags[name.upper()]
    else:
        return None
    for n, (_, part, index) in enumerate(chain):
        if n:
            member = next((v for v, _ in context.members(declared) if v.name.upper() == bare(part).upper()), None)
            if member is None:
                return None
            parts.append(None)
            declared, shown = member.type, member.name
        else:
            shown = variable.name if kind == "local" else name
        if parts[-1] is None:
            parts[-1] = f'"{shown}"'
        if index is not None:
            resolved = context.checker.resolve(declared)
            if not resolved or resolved[0] != "array" or len(resolved[2]) != 1 or resolved[2][0] is None:
                return None
            # the server numbers elements from 0 whatever the declared bounds (softplc follows the CPU in this)
            parts[-1] = f"{parts[-1].strip(chr(34))}[{index - resolved[2][0][0]}]"
            declared = resolved[1]
    found = context.checker.resolve(declared)
    if not found or found[0] != "elem":
        return None
    return ".".join(parts), str(found[1])


def chains(tokens, at):
    """The chain that starts at token number at: ([(kind, value, index)], text, the number after it, whether
    it can be followed)."""
    kind, value, _ = tokens[at]
    chain, text, fine, n = [[kind, value, None]], value, True, at + 1
    while n < len(tokens):
        word = tokens[n][1]
        if word == "[":
            depth, inside = 0, []
            while n < len(tokens):
                depth += {"[": 1, "]": -1}.get(tokens[n][1], 0)
                inside.append(tokens[n][1])
                n += 1
                if not depth:
                    break
            text += "".join(inside)
            if len(inside) == 3 and inside[1].isdigit() and chain[-1][2] is None:
                chain[-1][2] = int(inside[1])
            else:
                fine = False
        elif word == "." and n + 1 < len(tokens) and tokens[n + 1][0] in ("word", "quoted"):
            chain.append([tokens[n + 1][0], tokens[n + 1][1], None])
            text += "." + tokens[n + 1][1]
            n += 2
        elif word == "^":  # what a reference refers to has no name of its own on the server
            text, fine, n = text + "^", False, n + 1
        else:
            break
    return chain, text, n, fine


def expression(context, tokens, instance):
    """The tree of a condition, or None when something in it cannot be followed."""
    at = 0

    def peek():
        return tokens[at][1].upper() if at < len(tokens) else ""

    def binary(level):
        nonlocal at
        if level == len(BINARY):
            return unary()
        left = binary(level + 1)
        while peek() in BINARY[level]:
            operator = peek().replace("&", "AND")
            at += 1
            left = [operator, left, binary(level + 1)]
        return left

    def unary():
        nonlocal at
        word = peek()
        if word in ("NOT", "-"):
            at += 1
            return ["NOT" if word == "NOT" else "NEG", unary()]
        if word == "(":
            at += 1
            inside = binary(0)
            if peek() != ")":
                raise ValueError
            at += 1
            return inside
        if at >= len(tokens):
            raise ValueError
        kind, value, _ = tokens[at]
        if kind in ("local", "quoted"):
            chain, _, at_next, fine = chains(tokens, at)
            found = fine and place(context, chain, instance)
            if not found:
                raise ValueError
            at = at_next
            return ["VAR", found[0]]
        at += 1
        if word in ("TRUE", "FALSE"):
            return ["LIT", word == "TRUE"]
        if kind == "number":
            text = value.replace("_", "")
            return ["LIT", int(text.split("#")[1], int(text.split("#")[0])) if "#" in text else float(text)]
        raise ValueError

    try:
        tree = binary(0)
        return tree if at == len(tokens) else None
    except (ValueError, IndexError):
        return None


def monitor_source(workspace, path, text, instance=None):
    """{"instances", "instance", "items": [{line, text, name, type}], "conditions": [{line, tree}]} of an SCL source."""
    lines = text.replace("\r\n", "\n").lstrip("\ufeff").split("\n")
    tokens = [t for t in lex("\n".join(lines)) if t[0] != "open"]
    starts, total = [], 0
    for line in lines:
        starts.append(total)
        total += len(line) + 1

    def line_of(offset):
        low, high = 0, len(starts) - 1
        while low < high:
            middle = (low + high + 1) // 2
            low, high = (middle, high) if starts[middle] <= offset else (low, middle - 1)
        return low + 1

    context = Context(workspace, path, text, 1, 1)
    offered, items, conditions, seen = [], [], [], set()
    at, code = 0, False
    while at < len(tokens):
        kind, value, offset = tokens[at]
        word = value.upper() if kind == "word" else ""
        if word == "BEGIN":
            line = line_of(offset)
            context.block = next((b for b in reversed(context.local) if b.pos[0] <= line), None)
            code = context.block is not None and context.block.kind in ("FB", "FC", "OB")
            if code:
                found = instances(context, context.block)
                offered += [f for f in found if f not in offered]
                current = instance if instance in found else found[0] if found else None
        elif word.startswith("END_") and word[4:] in ("FUNCTION", "FUNCTION_BLOCK", "ORGANIZATION_BLOCK"):
            code = False
        elif code and word in ("IF", "ELSIF", "WHILE", "UNTIL"):
            closing = {"IF": ("THEN",), "ELSIF": ("THEN",), "WHILE": ("DO",), "UNTIL": ("END_REPEAT",)}[word]
            end = next((n for n in range(at + 1, len(tokens)) if tokens[n][1].upper() in closing), None)
            if end is not None:
                tree = expression(context, tokens[at + 1:end], current)
                if tree is not None:
                    conditions.append({"line": line_of(offset), "tree": tree})
        elif code and kind in ("local", "quoted") and tokens[at - 1][1] != ".":
            chain, written, after, fine = chains(tokens, at)
            called = after < len(tokens) and tokens[after][1] == "("
            found = fine and not called and place(context, chain, current)
            if found:
                line = line_of(offset)
                if (line, found[0]) not in seen:
                    seen.add((line, found[0]))
                    items.append({"line": line, "text": written, "name": found[0], "type": found[1]})
                at = after
                continue
        at += 1
    chosen = instance if instance in offered else offered[0] if offered else None
    return {"instances": offered, "instance": chosen, "items": items, "conditions": conditions}


def monitor_ladder(workspace, path, data, instance=None):
    """{"instances", "instance", "operands": {text as drawn: {name, type}}} of a LAD block's XML."""
    text = data.decode("utf-8-sig", errors="replace")
    blocks = ladder.read(data)
    context = Context(workspace, path, "", 1, 1)
    operands, offered, chosen = {}, [], None
    for block in blocks:
        context.block = block
        found = instances(context, block)
        offered += found
        current = instance if instance in found else found[0] if found else None
        chosen = chosen or current
        written = []
        for network in block.networks:
            written += [o.text for o in network.operands.values()]
            written += [p.instance.text for p in network.parts.values() if p.instance is not None]
        for one in written:
            tokens = lex(one)
            if not tokens or tokens[0][0] not in ("local", "quoted"):
                continue
            chain, _, after, fine = chains(tokens, 0)
            if not fine or after != len(tokens):
                continue
            where = place(context, chain, current)
            if where:
                operands[one] = {"name": where[0], "type": where[1]}
            else:  # an instance (a timer): its members are read under it
                base = instance_path(context, chain, current)
                if base:
                    operands[one] = {"name": base, "type": ""}
    return {"instances": offered, "instance": chosen, "operands": operands, "text": bool(text)}


def instance_path(context, chain, instance):
    kind, value, _ = chain[0]
    names = [f'"{bare(part)}"' for _, part, _ in chain]
    if kind == "local":
        return ".".join([instance, *names]) if instance and context.block.kind == "FB" else None
    return ".".join(names) if bare(value).upper() in context.symbols.blocks else None
