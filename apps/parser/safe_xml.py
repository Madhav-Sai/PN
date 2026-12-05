"""A hardened, bounded expat reader shared by the scanner-report parsers (M8-01).

No DOCTYPE at all (Nessus and Greenbone reports never carry one), so no internal
subset, entities, parameter entities, notations or external resolution. Depth,
element count, attribute length and collected text are bounded. Errors never echo
input content.
"""

from xml.parsers import expat

from apps.parser.errors import ParseError

MAX_DEPTH = 32
MAX_ELEMENTS = 2_000_000
MAX_ATTRIBUTE = 1024
MAX_TEXT = 4096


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
    data: bytes, reader: Reader, not_this_format: str, roots: tuple[str, ...] = ()
) -> None:
    """`roots`: this format's root elements. A DOCTYPE naming another root (real
    Nmap output starts with <!DOCTYPE nmaprun>) is another tool's file: a format
    mismatch, so the evidence stays quarantined for the right adapter (P-09
    review). Any other DOCTYPE, including one with entities or an external DTD, is
    refused as before. Either way
    parsing stops at the declaration, before any internal subset is read."""
    if not isinstance(data, bytes | bytearray):
        raise fail(not_this_format)

    def doctype(
        name: str, system_id: object, public_id: object, has_subset: object
    ) -> None:
        bare = not system_id and not public_id and not has_subset
        if roots and bare and name not in roots:
            raise fail(not_this_format)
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
