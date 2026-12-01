"""Child process entry point: parse stdin with one registered parser, print JSON.

Exit codes: 0 parsed, 2 unknown parser, 3 invalid input. Anything else is a failure.
"""

import json
import sys

from apps.parser.registry import PARSERS, ParseError


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in PARSERS:
        return 2
    parser = PARSERS[sys.argv[1]]
    data = sys.stdin.buffer.read()
    try:
        output = parser.parse(data)
    except ParseError as error:
        sys.stdout.write(json.dumps({"error": str(error)[:200]}))
        return 3
    sys.stdout.write(
        json.dumps({"parser": parser.name, "version": parser.version, "output": output})
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
