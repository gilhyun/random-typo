"""Find eligible prose without changing offsets in the original text."""

import re


def is_prose_file(path):
    if path.name.upper() in {"AGENTS.MD", "CLAUDE.MD", "GEMINI.MD", "SKILL.MD"}:
        return False
    return (path.suffix.lower() in {".txt", ".text", ".md", ".markdown"}
            or path.name.upper() in {"README", "CHANGELOG"})


def mask(match_or_text):
    text = match_or_text.group() if isinstance(match_or_text, re.Match) else match_or_text
    return re.sub(r"[^\r\n]", "\x00", text)


# Comments and literal regions can span lines, including an unfinished block.
BLOCKS = re.compile(
    r"<!--.*?(?:-->|\Z)|(?P<triple>\"\"\"|''').*?(?:(?P=triple)|\Z)|"
    r"<(?P<tag>script|style|pre|code|textarea)\b[^>]*>.*?(?:</(?P=tag)\s*>|\Z)|"
    r"\{%\s*comment\s*%\}.*?(?:\{%\s*endcomment\s*%\}|\Z)|"
    r"\{#.*?(?:#\}|\Z)|%%.*?(?:%%|\Z)",
    re.IGNORECASE | re.DOTALL,
)
FENCE = re.compile(r"^`{3,}|^~{3,}")
CONTAINER = re.compile(r"^(?:(?:>\s*|(?:[-+*]|\d+[.)])[ \t]+))*")
CLOSING_FENCE = re.compile(r"(?P<quotes>(?: {0,3}> ?)*)(?P<indent> *)(?P<ticks>`{3,}|~{3,})[ \t]*")
INLINE_CODE = re.compile(r"(?<!`)(?P<ticks>`+)(?!`).*?(?:(?<!`)(?P=ticks)(?!`)|\Z)", re.DOTALL)
MARKUP = re.compile(
    r"<[A-Za-z/!][^>]*>|\]\([^\r\n]*\)|(?:https?://|mailto:)[^\s<>]+|"
    r"[\w.+-]+@[\w.-]+\.[\w.-]+", re.IGNORECASE,
)
LINE_COMMENT = re.compile(r"//[^\r\n]*|(?:^|[ \t])(?:#|--[ \t])[^\r\n]*", re.MULTILINE)
LITERALS = re.compile(
    r"\$\$.*?(?:\$\$|\Z)|(?<!\\)\$(?!\s)[^\r\n$]+?(?<!\\)\$|"
    r"\\\(.*?(?:\\\)|\Z)|\\\[.*?(?:\\\]|\Z)|"
    r"\\(?:cite[a-zA-Z]*|ref|label|url)(?:\[[^\]]*\])*\{[^}]*\}|"
    r"\[[^\]\r\n]*@[\w:.-]+[^\]\r\n]*\]|"
    r"(?:\$\{|\{\{?|%\{)\s*[\w.-]+\s*\}\}?",
    re.DOTALL,
)
CODE_LINE = re.compile(
    r"^\s*(?:[\[\]{}]|(?:import|from|def|class|function|func|let|const|var|"
    r"return|export|package|using|include|SELECT|INSERT|UPDATE|DELETE)\s)|"
    r"[{}]|=>|:=|;\s*$|\w[\w.]*\([^\r\n]*\)|^\s*[\w.-]+\s*=(?!=)"
)


def mask_block_comments(text):
    parts = []
    last = depth = 0
    for token in re.finditer(r"/\*|\*/", text):
        if token[0] == "/*":
            if depth == 0:
                parts.append(text[last:token.start()])
                last = token.start()
            depth += 1
        elif depth:
            depth -= 1
            if depth == 0:
                parts.append(mask(text[last:token.end()]))
                last = token.end()
    parts.append(mask(text[last:]) if depth else text[last:])
    return "".join(parts)


def visible_prose(text):
    text = mask_block_comments(BLOCKS.sub(mask, text))
    lines = text.splitlines(keepends=True)
    fence = None
    frontmatter = None
    for index, line in enumerate(lines):
        stripped = line.strip().lstrip("\ufeff")
        body = CONTAINER.sub("", stripped).lstrip()
        marker = FENCE.match(body)
        if index == 0 and stripped in {"---", "+++"}:
            frontmatter = stripped
            lines[index] = mask(line)
        elif frontmatter:
            lines[index] = mask(line)
            if stripped == frontmatter or (frontmatter == "---" and stripped == "..."):
                frontmatter = None
        elif fence:
            lines[index] = mask(line)
            ticks, quotes, indent_limit = fence
            close = CLOSING_FENCE.fullmatch(line.expandtabs(4).rstrip("\r\n"))
            if (close and close["ticks"].startswith(ticks) and close["quotes"].count(">") == quotes
                    and len(close["indent"]) <= indent_limit):
                fence = None
        elif marker:
            lead = line.expandtabs(4).split(marker[0], 1)[0]
            list_indent = len(lead.rsplit(">", 1)[-1]) if re.search(r"(?:[-+*]|\d+[.)])\s", lead) else 0
            fence = marker[0], lead.count(">"), list_indent + 3
            lines[index] = mask(line)
        elif line.expandtabs(4).startswith("    ") or stripped.startswith((">", "[//]", "[comment]")):
            lines[index] = mask(line)
        elif re.match(r"^\[[^\]]+\]:", stripped):
            lines[index] = mask(line)

    text = INLINE_CODE.sub(mask, "".join(lines))
    text = LINE_COMMENT.sub(mask, MARKUP.sub(mask, LITERALS.sub(mask, text)))
    return "".join(mask(line) if CODE_LINE.search(line) else line
                   for line in text.splitlines(keepends=True))
