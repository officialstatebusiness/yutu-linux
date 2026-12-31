#!/usr/bin/env python3
"""mkman: turn the short manual pages in tea/man/src/*.md into man pages (tea/man/man1/*.1).

    python3 tea/man/mkman.py            rebuild every page in tea/man/man1
    python3 tea/man/mkman.py --check    exit 1 if a built page is missing or out of date (used by the tests)
    python3 tea/man/mkman.py --out DIR  write the pages to DIR instead

The source is a small, fixed subset of Markdown, so the pages need no other tool to build:

    # NAME - one-line summary          first line: the page title
    ## SECTION                         a section (SYNOPSIS, DESCRIPTION, OPTIONS, FILES, SEE ALSO ...)
    plain lines                        a paragraph (a blank line ends it)
    - item                             a bullet item
    `--option ARG`                     a term on its own line, followed by
    : what it does                     its description (one or more lines starting with ': ' or '  ')
        four-space indent              a literal block (examples, commands)
    `code` and *word*                  bold and italic inside any line

Nothing else is special. Built pages are committed, so building the system image needs no build step.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "src")
OUT = os.path.join(HERE, "man1")
FOOTER = "Yutu"
MANUAL = "Yutu manual"
DATE = "2026-12-26"   # the day the pages were last reviewed; change it when they are


def escape(text):
    """Escape roff's special characters in plain text."""
    return text.replace("\\", "\\e")


def inline(text):
    """`code` -> bold (hyphens kept as minus signs, so options copy right), *word* -> italic."""
    out = []
    pos = 0
    for m in re.finditer(r"`([^`]+)`|\*([^*\s][^*]*)\*", text):
        out.append(escape(text[pos:m.start()]))
        if m.group(1) is not None:
            out.append("\\fB" + escape(m.group(1)).replace("-", "\\-") + "\\fR")
        else:
            out.append("\\fI" + escape(m.group(2)) + "\\fR")
        pos = m.end()
    out.append(escape(text[pos:]))
    return "".join(out)


def line_safe(text):
    """A roff text line must not start with a control character."""
    return "\\&" + text if text[:1] in (".", "'") else text


def convert(md, name_hint=""):
    lines = md.split("\n")
    title = lines[0]
    m = re.match(r"^# (\S+) - (.+)$", title)
    if not m:
        raise ValueError("%s: first line must be '# name - summary'" % name_hint)
    name, summary = m.group(1), m.group(2)
    out = ['.TH "%s" "1" "%s" "%s" "%s"' % (name.upper(), DATE, FOOTER, MANUAL),
           ".SH NAME", line_safe("%s \\- %s" % (escape(name).replace("-", "\\-"), escape(summary)))]
    i = 1
    para = []

    def new_paragraph():
        if not out[-1].startswith(".SH"):
            out.append(".PP")

    def flush():
        if para:
            new_paragraph()
            out.extend(line_safe(inline(p)) for p in para)
            del para[:]

    while i < len(lines):
        ln = lines[i]
        if ln.startswith("## "):
            flush()
            out.append('.SH "%s"' % escape(ln[3:].strip().upper()))
            i += 1
        elif not ln.strip():
            flush()
            i += 1
        elif ln.startswith("    "):
            flush()
            block = []
            while i < len(lines) and (lines[i].startswith("    ") or not lines[i].strip()):
                block.append(lines[i][4:])
                i += 1
            while block and not block[-1].strip():
                block.pop()
            new_paragraph()
            out += [".RS 4", ".nf"]
            out += [line_safe(escape(b).replace("-", "\\-")) for b in block]
            out += [".fi", ".RE"]
        elif ln.startswith("- "):
            flush()
            item = [ln[2:]]
            i += 1
            while i < len(lines) and lines[i].startswith("  ") and not lines[i].startswith("    "):
                item.append(lines[i].strip())
                i += 1
            out.append(".IP \\(bu 2")
            out.extend(line_safe(inline(p)) for p in item)
        elif i + 1 < len(lines) and lines[i + 1].startswith(": "):
            flush()
            out += [".TP", line_safe(inline(ln.strip()))]
            i += 1
            while i < len(lines) and (lines[i].startswith(": ") or lines[i].startswith("  ")):
                out.append(line_safe(inline(lines[i][2:].strip())))
                i += 1
        else:
            para.append(ln.strip())
            i += 1
    flush()
    return name, "\n".join(out) + "\n"


def sources():
    return sorted(f for f in os.listdir(SRC) if f.endswith(".md"))


def build_all():
    """{page file name: roff text} for every source."""
    pages = {}
    for f in sources():
        with open(os.path.join(SRC, f), encoding="utf-8") as fh:
            name, roff = convert(fh.read(), f)
        if name + ".md" != f:
            raise ValueError("%s: title names %r" % (f, name))
        pages[name + ".1"] = roff
    return pages


def usage(stream):
    stream.write("usage: mkman.py [--check | --out DIR]\n")


def main(argv):
    check, out = False, OUT
    args = list(argv)
    while args:
        a = args.pop(0)
        if a == "--check":
            check = True
        elif a == "--out":
            if not args:
                sys.stderr.write("mkman: --out needs a folder\n")
                usage(sys.stderr)
                return 2
            out = args.pop(0)
        elif a in ("-h", "--help"):
            usage(sys.stdout)
            return 0
        else:
            sys.stderr.write("mkman: unknown option %s\n" % a)
            usage(sys.stderr)
            return 2
    try:
        pages = build_all()
    except (ValueError, OSError, UnicodeDecodeError) as e:
        sys.stderr.write("mkman: %s (nothing was written)\n" % e)
        return 1
    if check:
        stale = []
        for fname, roff in pages.items():
            path = os.path.join(OUT, fname)
            if not os.path.exists(path) or open(path, encoding="utf-8").read() != roff:
                stale.append(fname)
        extra = sorted(set(os.listdir(OUT)) - set(pages)) if os.path.isdir(OUT) else []
        for f in stale:
            print("mkman: %s is out of date; run: python3 tea/man/mkman.py" % f)
        for f in extra:
            print("mkman: man1/%s has no source in tea/man/src" % f)
        return 1 if stale or extra else 0
    try:
        os.makedirs(out, exist_ok=True)
        for fname, roff in pages.items():
            with open(os.path.join(out, fname), "w", encoding="utf-8") as fh:
                fh.write(roff)
    except OSError as e:
        sys.stderr.write("mkman: cannot write the pages to %s: %s\n" % (out, e.strerror or e))
        return 1
    print("mkman: %d pages in %s" % (len(pages), out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
