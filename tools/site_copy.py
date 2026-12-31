"""Copy the drawing of the two graphs to the web site, unchanged, so that its Fermenting page shows what this page shows (FC78).

    python tools/site_copy.py ../wild-brewer            copy
    python tools/site_copy.py ../wild-brewer --check    say whether the site has them as they are here

Run it again when graph.js or programme.js has changed, then look at the site's page. It writes these two files and nothing else.
"""

import sys
from pathlib import Path

PAGE = Path(__file__).parent.parent / "fermctl" / "page"
TO = "docs/assets/js/fermenter"
FILES = ("graph.js", "programme.js")
WORD = "// Copied from the fermentation controller by its tools/site_copy.py. Do not edit it here.\n"


def main(args: list[str]) -> int:
    site = Path(args[0]) / TO if args else None
    if site is None or not Path(args[0], "docs").is_dir():
        print(__doc__)
        return 2
    want = {f: WORD + (PAGE / f).read_text(encoding="utf-8") for f in FILES}
    other = [f for f, text in want.items() if not (site / f).exists() or (site / f).read_text(encoding="utf-8") != text]
    if "--check" in args:
        print("The site has them as they are here." if not other else f"Not the same: {', '.join(other)}")
        return 1 if other else 0
    site.mkdir(parents=True, exist_ok=True)
    for f in other:
        (site / f).write_text(want[f], encoding="utf-8", newline="\n")
    print(f"Copied: {', '.join(other)}" if other else "Nothing to copy: they are the same.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
