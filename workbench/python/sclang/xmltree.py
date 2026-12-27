"""A small XML tree with line numbers (ElementTree drops them), and names without namespaces."""
from dataclasses import dataclass, field
from xml.parsers import expat


@dataclass
class Node:
    tag: str
    attrs: dict
    line: int
    column: int
    children: list = field(default_factory=list)
    text: str = ""

    def find(self, *path):
        """The first descendant along the path of tag names, or None."""
        node = self
        for tag in path:
            node = next((c for c in node.children if c.tag == tag), None)
            if node is None:
                return None
        return node

    def all(self, tag):
        return [c for c in self.children if c.tag == tag]

    def iter(self, tag=None):
        for child in self.children:
            if tag is None or child.tag == tag:
                yield child
            yield from child.iter(tag)

    def findtext(self, *path):
        node = self.find(*path)
        return node.text.strip() if node is not None else None


def local(name):
    return name.rsplit("}", 1)[-1].rsplit(":", 1)[-1] if "}" in name or ":" in name else name


def parse(data):
    """The root Node of XML text or bytes. Raises ValueError for XML that cannot be read."""
    parser = expat.ParserCreate(namespace_separator="}")
    stack, root = [], []

    def start(name, attrs):
        node = Node(local(name), {local(k): v for k, v in attrs.items()},
                    parser.CurrentLineNumber, parser.CurrentColumnNumber + 1)
        (stack[-1].children if stack else root).append(node)
        stack.append(node)

    def end(name):
        stack.pop()

    def text(data):
        if stack:
            stack[-1].text += data

    parser.StartElementHandler, parser.EndElementHandler, parser.CharacterDataHandler = start, end, text
    try:
        parser.Parse(data, True)
    except expat.ExpatError as error:
        raise ValueError(str(error)) from None
    if not root:
        raise ValueError("no element")
    return root[0]
