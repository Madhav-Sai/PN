"""Errors shared by parsers and the registry."""


class ParseError(Exception):
    """The input is not valid for this parser. The message must not echo input content."""
