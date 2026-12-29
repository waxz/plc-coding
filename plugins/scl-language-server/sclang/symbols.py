"""What a project declares: blocks and data types (from their sources) and tags."""
from .parser import ELEMENTARY, parse


def declared_type(text):
    """The type written in a tag table: "Bool", '"MyType"' or something composite. A plain word may be a PLC data type
    without its quotes: its members are known all the same, and addresses.type_problem() says what is wrong."""
    text = (text or "").strip()
    if text.upper() in ELEMENTARY:
        return ELEMENTARY[text.upper()]
    if len(text) > 2 and text[0] == text[-1] == '"':
        return ("named", text[1:-1], True)
    if text.isidentifier():
        return ("named", text, False)
    return None


class Symbols:
    def __init__(self):
        self.blocks, self.types, self.tags = {}, {}, {}
        self.addresses = {}  # tag NAME -> its absolute address as written, "%I0.0"
        self.complete = False  # True when tags are known too, so that a missing name means something

    def add_blocks(self, blocks):
        for block in blocks:
            (self.types if block.kind == "UDT" else self.blocks)[block.name.upper()] = block

    def add_source(self, text):
        self.add_blocks(parse(text))

    def with_blocks(self, blocks):
        """These blocks instead of the stored ones of the same name: the text being edited."""
        other = Symbols()
        other.blocks, other.types = dict(self.blocks), dict(self.types)
        other.tags, other.complete, other.addresses = self.tags, self.complete, self.addresses
        other.add_blocks(blocks)
        return other

    def names(self):
        return {n.lower() for n in (*self.blocks, *self.types, *self.tags)}
