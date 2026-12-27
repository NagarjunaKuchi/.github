"""The single report comment on a pull request. Each job rewrites only its own section."""
import re


def block(name, text=""):
    return f"<!-- s:{name} -->\n{text}\n<!-- /s:{name} -->"


def set_block(body, name, text):
    pattern = re.compile(rf"<!-- s:{name} -->.*?<!-- /s:{name} -->", re.S)
    if pattern.search(body):
        return pattern.sub(lambda _: block(name, text), body, count=1)
    return body.rstrip() + "\n\n" + block(name, text) + "\n"
