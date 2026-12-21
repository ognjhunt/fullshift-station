"""Pull the guide's own lines out of START-HERE.md, so a try-out runs exactly what an operator is told to paste.

    python3 os/guide_steps.py START-HERE.md install|start mac|linux|windows claude|codex

"install" prints the one line under "2. Install one agent" for that agent and system. "start" prints the line under
"3. Start it in a folder of its own", with the agent's own name where the guide says claude.
"""
import re
import sys


def main(path, what, system, agent):
    text = open(path, encoding="utf-8").read()
    language = "powershell" if system == "windows" else "bash"

    def section(start):
        found = re.search(r"^## " + re.escape(start) + r"[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
        if not found:
            sys.exit("START-HERE.md has no section starting '" + start + "'")
        return found.group(1)

    def blocks(part):
        # Each fenced block with the line of prose above it.
        return [(m.group(1).replace("*", ""), m.group(2), m.group(3).strip())
                for m in re.finditer(r"([^\n]*)\n\n```(\w+)\n(.*?)\n```", part, re.S)]

    if what == "install":
        name = {"claude": "Claude Code", "codex": "Codex"}[agent]
        lines = [code for above, lang, code in blocks(section("2. Install")) if lang == language and name in above]
    elif what == "start":
        lines = [code.replace("claude", agent) for above, lang, code in blocks(section("3. Start")) if lang == language]
    else:
        sys.exit("say install or start")
    if len(lines) != 1:
        sys.exit("expected one %s block for %s %s, found %d" % (language, what, agent, len(lines)))
    print(lines[0])


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])
