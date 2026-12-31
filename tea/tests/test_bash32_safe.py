"""Every bash script that can run on the development Mac, or that its tests run there, uses only what bash 3.2
has: that is the bash macOS ships, and the Mac runs the test suites and the vm/ tools with it. Bash 4+ syntax
there fails only at run time, on the Mac, after CI (bash 5) said all was well.

Not checked (they only ever run on Arch Linux, under its bash 5):
  os/archiso/airootfs/   the live USB and its installer
  os/build.sh            the image build, inside the build machine
A test that runs a function from those under bash must skip itself on bash < 4.

Run: python3 -m unittest discover -s tea/tests
"""

import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_shellcheck_all import ROOT, shell_scripts  # noqa: E402

LINUX_ONLY = ("os/archiso/airootfs/", "os/build.sh")
BASH = re.compile(rb"^#!\s*\S*/(?:env\s+)?bash\b")

# (pattern, what it is, what to use instead)
BASH4 = [
    (r"\b(?:declare|local|typeset)\s+-[a-zA-Z]*A", "associative array (declare -A)",
     'names between spaces in a string: seen=" "; [[ "$seen" == *" $x "* ]]'),
    (r"\b(?:declare|local|typeset)\s+-[a-zA-Z]*n\b", "name reference (declare -n)", "pass values, or eval with care"),
    (r"\b(?:mapfile|readarray)\b", "mapfile / readarray", 'while IFS= read -r line; do a+=("$line"); done < <(...)'),
    (r"\$\{[A-Za-z_][A-Za-z0-9_]*(?:\[[^]]*\])?(?:,,?|\^\^?)\}", "case change (${x,,} / ${x^^})",
     "tr '[:upper:]' '[:lower:]', or a case pattern like [yY]*"),
    (r"\|&", "|& (pipe both outputs)", "2>&1 |"),
    (r"&>>", "&>> (append both outputs)", ">>file 2>&1"),
    (r";;&|;&\s*$", "case fall-through (;& / ;;&)", "separate case branches"),
    (r"\bcoproc\b", "coproc", "a named pipe (mkfifo)"),
    (r"\$\{[^}]*@[QEPAaKUuLk]\}", "${x@Q} transformations", "printf %q"),
    (r"\[\s*-\d+\s*\]\}", "negative array index", '${a[${#a[@]}-1]}'),
    (r"\bshopt\s+-s\s+(?:globstar|lastpipe|direxpand)\b", "bash 4 shopt option", "find, or a plain loop"),
    (r"\bwait\s+-n\b", "wait -n", "wait PID"),
    (r"\$\{?EPOCH(?:SECONDS|REALTIME)\b", "EPOCHSECONDS", "date +%s"),
    (r"%\([^)]*\)T", "printf %(...)T", "date"),
    (r"\{\d+\.\.\d+\.\.\d+\}", "brace range with a step", "seq, or a C-style for loop"),
]
COMPILED = [(re.compile(p), name, fix) for p, name, fix in BASH4]


def code_lines(text):
    """(line number, line) for each line that is not a comment or inside a here-document."""
    heredoc = None
    for n, line in enumerate(text.splitlines(), 1):
        if heredoc:
            if line.strip() == heredoc:
                heredoc = None
            continue
        if line.lstrip().startswith("#"):
            continue
        m = re.search(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?", line)
        if m and "<<<" not in line:
            heredoc = m.group(1)
        yield n, line


def findings(text):
    out = []
    for n, line in code_lines(text):
        for rx, name, fix in COMPILED:
            if rx.search(line):
                out.append((n, name, fix, line.strip()))
    return out


def checked_scripts():
    result = []
    for rel in shell_scripts():
        if rel.startswith(LINUX_ONLY) or rel.startswith("_backup_"):   # local copies, ignored by git
            continue
        with open(os.path.join(ROOT, rel), "rb") as fh:
            if BASH.match(fh.readline(200)):
                result.append(rel)
    return result


class Bash32Safe(unittest.TestCase):
    @unittest.skipUnless(os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "vm")),
                         "needs the separate vm folder, which is not in the public copy")
    def test_checks_the_tools_that_run_on_the_mac(self):
        scripts = checked_scripts()
        for rel in ("tea/bin/tieguanyin", "vm/build-iso.sh", "desktop/full-moon/system/usr/local/bin/yutu-idle"):
            self.assertIn(rel, scripts)
        self.assertNotIn("os/archiso/airootfs/usr/local/bin/yutu-install", scripts)

    def test_no_bash4_syntax(self):
        bad = []
        for rel in checked_scripts():
            with open(os.path.join(ROOT, rel), encoding="utf-8", errors="replace") as fh:
                for n, name, fix, line in findings(fh.read()):
                    bad.append("%s:%d: %s -> use %s\n    %s" % (rel, n, name, fix, line))
        self.assertEqual(bad, [], "bash 4+ syntax in scripts that must also run under bash 3.2:\n" + "\n".join(bad))

    def test_the_detector_itself(self):
        hits = lambda s: [f[1] for f in findings(s)]
        self.assertTrue(hits("local -A seen=()"))
        self.assertTrue(hits("declare -gA map"))
        self.assertTrue(hits("mapfile -t a < f"))
        self.assertTrue(hits('[[ "${ans,,}" == y ]]'))
        self.assertTrue(hits("cmd |& tee log"))   # brandlint: ok (a sample shell line, not a product)
        self.assertTrue(hits('echo "${a[-1]}"'))
        self.assertTrue(hits('printf "%(%F)T" -1'))
        # fine in bash 3.2: plain arrays, here-strings, comments, here-document text, ${x,} lookalikes
        self.assertEqual(hits('a=(); a+=("x"); read -r x <<<"$y"'), [])
        self.assertEqual(hits("# mapfile is bash 4 only"), [])
        self.assertEqual(hits("cat <<EOF\nuse mapfile here\nEOF\necho ok"), [])
        self.assertEqual(hits('local x="${1:-}" y=${#a[@]}'), [])
        self.assertEqual(hits("declare -a list=()"), [])


if __name__ == "__main__":
    unittest.main()
