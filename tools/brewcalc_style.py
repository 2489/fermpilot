"""Copy from BrewCalc's style.css the rules that the page uses, unchanged, so that both look the same (FC17).

    python tools/brewcalc_style.py ../wild-brewer/docs/assets/apps/brewcalc

Run it again when BrewCalc's look has changed, then compare the two side by side. It only reads BrewCalc.
A rule is taken if every class and id in it occurs in the page's own files.
"""

import re
import sys
from pathlib import Path

PAGE = Path(__file__).parent.parent / "fermctl" / "page"
RULE = re.compile(r"(@media[^{]+|@keyframes[^{]+)\{((?:[^{}]*\{[^{}]*\})*)\s*\}|([^{}@]+)\{([^{}]*)\}")
OWN = {"add", "ask", "found", "pitch", "plan", "plans", "profiles", "sub", "total"}     # words of the program that are also classes of BrewCalc's


def used() -> set[str]:
    text = "".join((PAGE / f).read_text(encoding="utf-8") for f in ("index.html", "page.js", "runs.js", "settings.js", "programme.js", "graph.js", "theme.js"))
    return set(re.findall(r"[A-Za-z][\w-]*", text)) - OWN


def pick(css: str, names: set[str]) -> list[str]:
    out = []
    for m in RULE.finditer(css):
        if m[1]:
            if m[1].startswith("@keyframes"):
                out.append(" ".join(m[0].split()))
            elif inside := pick(m[2], names):
                out.append(f"{m[1].strip()}{{{''.join(inside)}}}")
            continue
        wanted = [s.strip() for s in re.split(r",(?![^()]*\))", m[3]) if set(re.findall(r"[.#]([A-Za-z][\w-]*)", s)) <= names]
        if wanted:
            out.append(f"{','.join(wanted)}{{{' '.join(m[4].split())}}}")
    return out


def main() -> int:
    source = Path(sys.argv[1])
    css = re.sub(r"/\*.*?\*/", "", (source / "style.css").read_text(encoding="utf-8"), flags=re.S)
    version = re.search(r'APP_VERSION = "([^"]+)"', (source / "version.js").read_text(encoding="utf-8"))[1]
    rules = pick(css, used())
    (PAGE / "brewcalc.css").write_text(f"/* From BrewCalc {version}, by tools/brewcalc_style.py. Do not edit: what is new is in page.css. */\n"
                                       + "\n".join(rules) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(rules)} rules of BrewCalc {version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
