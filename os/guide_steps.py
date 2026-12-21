"""Pull the guide's own lines out of the folder's pages, so a try-out runs exactly what an operator is told to paste.

    python3 os/guide_steps.py START-HERE.md first mac|linux|windows claude|codex
    python3 os/guide_steps.py USING.md again mac|linux|windows claude|codex

"first" prints the one line under "2. Paste one line": it installs the agent, makes the folder and starts the agent.
"again" prints the line under "Start your agent again": what an operator pastes on any later day.
"""
import re
import sys

SECTIONS = {"first": "2. Paste one line", "again": "Start your agent again"}
NAMES = {"claude": "Claude Code", "codex": "Codex"}


def main(path, what, system, agent):
    if what not in SECTIONS or agent not in NAMES or system not in ("mac", "linux", "windows"):
        sys.exit(__doc__)
    text = open(path, encoding="utf-8").read()
    language = "powershell" if system == "windows" else "bash"
    found = re.search(r"^## " + re.escape(SECTIONS[what]) + r"[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not found:
        sys.exit("%s has no section '%s'" % (path, SECTIONS[what]))
    # Each fenced block, with the line of prose above it saying whose it is.
    blocks = [(m.group(1).replace("*", ""), m.group(2), m.group(3).strip())
              for m in re.finditer(r"([^\n]*)\n\n```(\w+)\n(.*?)\n```", found.group(1), re.S)]
    lines = [code for above, lang, code in blocks if lang == language and above.startswith(NAMES[agent])]
    if len(lines) != 1 or "\n" in lines[0]:
        sys.exit("expected one single-line %s block for %s %s in %s, found %d" % (language, what, agent, path, len(lines)))
    print(lines[0])


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])
