#!/usr/bin/env python3
"""Tests for the Terminal's shell start (desktop/full-moon/skel/.zshrc.pre, shipped in /etc/skel and so in
the live user's home).

Runs on any computer with Python 3 (the zsh tests are skipped when zsh is not installed):
    python3 -m unittest discover -s os/archiso/tests

Build #16 VM check: the Terminal's prompt took about 2 s. Yutu's shell is zsh with the system setup
/etc/zsh/zshrc (package grml-zsh-config), which builds the completion index (compinit) before the first
prompt; in a new home (every live start) that reads about a thousand files from the live medium.
~/.zshrc.pre (read by that setup first) puts compinit off until the prompt is drawn.

The system setup is not in this repository, so FAKE_SYSTEM_RC below does the same steps in the same order
(read ~/.zshrc.pre, autoload compinit, call compinit -d FILE, then grmlcomp, which returns at once when
there is no index, then more compdef calls).
"""

import os
import pty
import subprocess
import select
import shutil
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
ZSHRC_PRE = os.path.join(REPO, "desktop", "full-moon", "skel", ".zshrc.pre")
ZSH = shutil.which("zsh")

FAKE_SYSTEM_RC = r"""
PS1='P> '
[[ -r ${ZDOTDIR:-${HOME}}/.zshrc.pre ]] && source ${ZDOTDIR:-${HOME}}/.zshrc.pre
function zrcautoload () {
    emulate -L zsh
    local fdir ffile=$1
    local -i ffound=0
    for fdir in ${fpath} ; do [[ -e ${fdir}/${ffile} ]] && (( ffound = 1 )); done
    (( ffound == 0 )) && return 1
    autoload -U ${ffile} || return 1
}
typeset -ga ls_options grep_options
GRML_OSTYPE=$(uname -s)
if ls --color=auto / >/dev/null 2>&1; then ls_options+=( --color=auto ); fi
if ls --version |& grep -q 'GNU' >/dev/null 2>&1 && ls -v / >/dev/null 2>&1; then ls_options+=( -v ); fi
if grep --color=auto -q "a" <<< "a" >/dev/null 2>&1; then grep_options+=( --color=auto ); fi
print "PROBES=$GRML_OSTYPE:${(j:,:)ls_options}:${(j:,:)grep_options}:${+functions[ls]}"
COMPDUMPFILE=${COMPDUMPFILE:-${ZDOTDIR:-${HOME}}/.zcompdump}
if zrcautoload compinit ; then
    compinit -d ${COMPDUMPFILE}
    print "COMPINIT_RC=$? INDEX_AT_START=${+_comps}"
fi
function grmlcomp () {
    (( ${+_comps} )) || return 1
    zstyle ':completion:*' yutu-test-style grml
    for compcom in ls yutuonlycmd ; do
        [[ -z ${_comps[$compcom]} ]] && compdef _gnu_generic ${compcom}
    done; unset compcom
    compdef _hosts yutuupgrade
}
grmlcomp
function _yutu_test_screen () { : }
compdef -k _yutu_test_screen complete-word '^xS'
function _yutu_test_dig () { : }
compdef _yutu_test_dig dig
"""

PROBE = ("print -u2 -r -- STDERR_$((6*7)); print -r -- R:${+_comps}:${_comps[yutuupgrade]-}:${_comps[ls]-}:${_comps[yutuonlycmd]-}:"
         "${+functions[_yutu_compinit_now]}:${+_yutu_compdef_queue}:${#${(f)\"$(zle -F)\"}}:"
         "$(bindkey '^xS'):${_comps[dig]-}:$(zstyle -s ':completion:*' yutu-test-style v; print -r -- $v):"
         "${+functions[uname]}${+functions[ls]}${+functions[grep]}${+functions[_yutu_standins_off]}:${#precmd_functions}:END\r")


@unittest.skipUnless(ZSH, "zsh is not installed")
class DeferredCompinit(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        shutil.copy(ZSHRC_PRE, os.path.join(self.home, ".zshrc.pre"))
        with open(os.path.join(self.home, ".zshrc"), "w") as f:
            f.write(FAKE_SYSTEM_RC)

    def run_shell(self, env_extra=None, timeout=20):
        """Interactive zsh on a pty. Returns (output text, seconds to prompt, probe line)."""
        env = {"HOME": self.home, "ZDOTDIR": self.home, "TERM": "xterm-256color", "PATH": os.environ["PATH"],
               "LANG": "C.UTF-8"}
        env.update(env_extra or {})
        t0 = time.monotonic()
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(self.home)
            os.execve(ZSH, ["zsh", "-d", "-i"], env)   # -d: no /etc/zsh* files of this computer
        buf, prompt, sent = b"", None, False
        deadline = t0 + timeout
        try:
            while time.monotonic() < deadline:
                r, _, _ = select.select([fd], [], [], 0.02)
                if r:
                    try:
                        buf += os.read(fd, 65536)
                    except OSError:
                        break
                if prompt is None and b"\x1b[?2004h" in buf:
                    prompt = time.monotonic() - t0
                if not sent and (prompt is not None or time.monotonic() - t0 > 5):
                    os.write(fd, PROBE.encode())
                    sent = True
                if any(l.startswith(b"R:") and l.endswith(b":END") for l in buf.replace(b"\r", b"").split(b"\n")):
                    break
            os.write(fd, b"exit\r")
            time.sleep(0.2)
        finally:
            try:
                os.kill(pid, 9)
            except OSError:
                pass
            os.waitpid(pid, 0)
            os.close(fd)
        text = buf.decode("utf-8", "replace").replace("\r", "")
        probe = [l for l in text.split("\n") if l.startswith("R:") and l.endswith(":END")]
        return text, prompt, (probe[-1] if probe else "")

    def fields(self, probe):
        self.assertTrue(probe, "the probe command never ran")
        return probe.split(":")[1:-1]

    def test_prompt_comes_before_the_completion_index(self):
        text, prompt, probe = self.run_shell()
        self.assertIsNotNone(prompt, text)
        self.assertIn("COMPINIT_RC=0 INDEX_AT_START=0", text)   # put off, and the system setup sees success
        self.assertNotIn("command not found", text)
        self.assertNotIn("name=", text)                          # no stray typeset output
        self.assertIn("STDERR_42", text)                         # the shell's error output still works

    def test_index_built_after_the_prompt_and_compdef_calls_replayed(self):
        text, _, probe = self.run_shell()
        comps, upgrade, ls, only, handler, queue, watches, key, dig, style, _, _ = self.fields(probe)
        self.assertEqual(comps, "1", text)                 # compinit ran
        self.assertEqual(upgrade, "_hosts")                # plain compdef replayed
        self.assertNotEqual(ls, "_gnu_generic")            # never replaces a completion zsh already has
        self.assertEqual(only, "_gnu_generic")             # but fills in one that is missing
        self.assertTrue(key.endswith(" _yutu_test_screen"), key)   # compdef -k replayed
        self.assertEqual(dig, "_yutu_test_dig")            # a compdef that replaces zsh's own is replayed as made
        self.assertEqual(style, "grml")      # the system's completion settings (grmlcomp) are set
        self.assertEqual(handler, "0")                     # the one-off callback removed itself
        self.assertEqual(queue, "0")
        self.assertTrue(os.path.isfile(os.path.join(self.home, ".zcompdump")))

    def test_no_fd_watch_left(self):
        _, _, probe = self.run_shell()
        watches = self.fields(probe)[6]
        # ${#${(f)"$(zle -F)"}}: lines in the list of fd watches (an empty list gives 0 or 1, never more).
        self.assertIn(watches, ("0", "1"))

    def test_eager_switch_builds_it_at_start(self):
        text, prompt, probe = self.run_shell({"YUTU_ZSH_EAGER_COMPINIT": "1"})
        self.assertIn("COMPINIT_RC=0 INDEX_AT_START=1", text)
        self.assertEqual(self.fields(probe)[1], "_hosts")
        self.assertEqual(self.fields(probe)[9], "grml")


@unittest.skipUnless(ZSH, "zsh is not installed")
class StandIns(DeferredCompinit):
    """The system setup's start-up checks get Yutu's answers without starting a program (26 Dec 2026)."""

    def test_checks_answered_as_on_yutu(self):
        text, _, _ = self.run_shell()
        self.assertIn("PROBES=Linux:--color=auto,-v:--color=auto:1", text)   # stand-in ls was in place then

    def test_gone_by_the_first_prompt(self):
        text, _, probe = self.run_shell()
        standins, hooks = self.fields(probe)[10:12]
        self.assertEqual(standins, "0000", text)       # uname, ls, grep and the hook itself are gone
        self.assertEqual(hooks, "0")

    def test_switch_off(self):
        text, _, probe = self.run_shell({"YUTU_ZSH_NO_STANDINS": "1"})
        probes = [l for l in text.split("\n") if l.startswith("PROBES=")]
        self.assertTrue(probes and probes[0].endswith(":0"), text)   # the real ls answered (no stand-in)
        self.assertEqual(self.fields(probe)[10], "0000")

    def test_real_commands_still_work_through_them(self):
        """Every other use goes to the real program, while they are in place."""
        script = (f"source {ZSHRC_PRE!r}; [[ -o interactive ]] || exit 9; "
                  "print -r -- U:$(uname -a | cut -c1-3):$(print -l b a | grep -c a):$(ls -d /):"
                  "${+functions[ls]}")
        out = subprocess.run([ZSH, "-d", "-f", "-i", "-c", script], capture_output=True, text=True,
                             env={"HOME": self.home, "PATH": os.environ["PATH"], "TERM": "dumb"}, timeout=20)
        line = [l for l in out.stdout.splitlines() if l.startswith("U:")]
        self.assertTrue(line, out.stdout + out.stderr)
        _, uname, count, ls, defined = line[0].split(":")
        self.assertEqual(defined, "1")                   # the stand-ins were in place
        self.assertTrue(uname, line)                     # uname -a went to the real program
        self.assertEqual(count, "1")                     # grep -c a counted one line
        self.assertEqual(ls, "/")


class FileShape(unittest.TestCase):
    def test_session_warms_the_shell(self):
        """The desktop session starts the shell once, quietly and late, so the first Terminal finds it cached."""
        with open(os.path.join(REPO, "desktop", "full-moon", "skel", ".config", "hypr", "hyprland.lua"),
                  encoding="utf-8") as f:
            lines = [l for l in f if "script -qec 'zsh -i'" in l and l.strip().startswith("run(")]
        self.assertEqual(len(lines), 1)
        for part in ("sleep 20", "nice -n 19", "printf ' exit", "TERM=xterm-256color", ">/dev/null 2>&1"):
            self.assertIn(part, lines[0])

    def test_present_and_guarded(self):
        with open(ZSHRC_PRE, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("-o interactive", text)              # scripts and zsh -c are not touched
        self.assertIn("YUTU_ZSH_EAGER_COMPINIT", text)
        self.assertIn('zle -F "$fd"', text)                 # the watch is removed in the callback
        self.assertIn("unfunction _yutu_compinit_now", text)


if __name__ == "__main__":
    unittest.main()
