"""Turns findings into GitHub annotations, which appear beside the line in the pull request.

Run as a filter, it reads Checkstyle output.
"""
import os
import re
import sys


def command(level, path, line, message, title):
    def data(value):
        return str(value).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")

    def prop(value):
        return data(value).replace(":", "%3A").replace(",", "%2C")

    return f"::{level} file={prop(path)},line={int(line)},title={prop(title)}::{data(message)}"


def from_checkstyle(text, workspace):
    m = re.match(r"\[(?:ERROR|WARN)\]\s+(.+?):(\d+)(?::\d+)?: (.*)$", text)
    if not m:
        return None
    path = os.path.relpath(m.group(1), workspace) if os.path.isabs(m.group(1)) else m.group(1)
    return command("error", path, m.group(2), m.group(3), "Lint")


def main():
    workspace = os.environ.get("GITHUB_WORKSPACE", os.getcwd())
    for raw in sys.stdin:
        text = raw.rstrip("\n")
        print(text.replace("::", ": :"))
        note = from_checkstyle(text, workspace)
        if note:
            print(note)


if __name__ == "__main__":
    main()
