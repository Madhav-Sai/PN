"""A hardened, bounded expat reader shared by the scanner-report parsers (M8-01).

No DOCTYPE at all (Nessus and Greenbone reports never carry one; Burp's inline
element declarations are the one opt-in exception), so no entities, parameter
entities, notations or external resolution. Depth, element count, attribute length
and collected text are bounded. Errors never echo
input content.
"""

from xml.parsers import expat

from apps.parser.errors import ParseError

MAX_DEPTH = 32
MAX_ELEMENTS = 2_000_000
MAX_ATTRIBUTE = 1024
MAX_TEXT = 4096
# Roots of supported formats whose files carry an inline DTD (Burp Suite issues).
INLINE_DTD_ROOTS = frozenset({"issues"})


def fail(rule: str, where: str = "") -> ParseError:
    return ParseError(f"{rule} at {where}" if where else rule)


def _forbid(*_: object) -> None:
    raise fail("forbidden_xml_construct")


def _no_external(*_: object) -> int:
    raise fail("forbidden_xml_construct")


class Reader:
    """Subclasses override start/end. Each element's direct text is collected only
    when wants_text says so, so mixed content keeps parent and child text apart."""

    def __init__(self) -> None:
        self.path: list[str] = []
        self.elements = 0
        self.buffers: list[list[str] | None] = []
        self.sizes: list[int] = []

    def start(self, name: str, attributes: dict[str, str]) -> None:
        raise NotImplementedError

    def end(self, name: str, text: str | None) -> None:
        raise NotImplementedError

    def wants_text(self, name: str) -> bool:
        return False

    def _start(self, name: str, attributes: dict[str, str]) -> None:
        self.elements += 1
        if self.elements > MAX_ELEMENTS:
            raise fail("too_many_elements")
        if len(self.path) >= MAX_DEPTH:
            raise fail("too_deep")
        if any(len(value) > MAX_ATTRIBUTE for value in attributes.values()):
            raise fail("attribute_too_long")
        self.path.append(name)
        self.start(name, attributes)
        self.buffers.append([] if self.wants_text(name) else None)
        self.sizes.append(0)

    def _characters(self, data: str) -> None:
        buffer = self.buffers[-1] if self.buffers else None
        if buffer is None:
            return
        self.sizes[-1] += len(data)
        if self.sizes[-1] > MAX_TEXT:
            raise fail("text_too_long", "/" + "/".join(self.path))
        buffer.append(data)

    def _end(self, name: str) -> None:
        buffer = self.buffers.pop()
        self.sizes.pop()
        self.end(name, None if buffer is None else "".join(buffer).strip())
        self.path.pop()


def read(
    data: bytes,
    reader: Reader,
    not_this_format: str,
    roots: tuple[str, ...] = (),
    *,
    declarations: bool = False,
) -> None:
    """`roots`: this format's root elements. A DOCTYPE naming another root (real
    Nmap output starts with <!DOCTYPE nmaprun>) is another tool's file: a format
    mismatch, so the evidence stays quarantined for the right adapter (P-09
    review). Any other DOCTYPE, including one with entities or an external DTD, is
    refused as before. Either way
    parsing stops at the declaration, before any internal subset is read.

    `declarations=True` (Burp Suite, whose exports carry an inline DTD): this
    format's own root may have an internal subset of element and attribute
    declarations. An external DTD is still refused, and any entity or notation
    declaration inside the subset still fails, so nothing can be expanded or fetched.
    """
    if not isinstance(data, bytes | bytearray):
        raise fail(not_this_format)

    def doctype(
        name: str, system_id: object, public_id: object, has_subset: object
    ) -> None:
        internal = not system_id and not public_id
        bare = internal and not has_subset
        # Another known format's root (Nmap's bare DOCTYPE, Burp's inline DTD) is a
        # format mismatch. This handler runs before any subset is read, so it is
        # never parsed; an unknown root with a subset is still refused.
        foreign = bare or (internal and name in INLINE_DTD_ROOTS)
        if roots and foreign and name not in roots:
            raise fail(not_this_format)
        if declarations and internal and name in roots:
            return
        raise fail("forbidden_xml_construct")

    parser = expat.ParserCreate()
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.StartDoctypeDeclHandler = doctype
    parser.EntityDeclHandler = _forbid
    parser.UnparsedEntityDeclHandler = _forbid
    parser.NotationDeclHandler = _forbid
    parser.ExternalEntityRefHandler = _no_external
    parser.StartElementHandler = reader._start
    parser.EndElementHandler = reader._end
    parser.CharacterDataHandler = reader._characters
    try:
        parser.Parse(bytes(data), True)
    except expat.ExpatError:
        raise fail("invalid_xml") from None
