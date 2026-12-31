"""stores.py: the store client's and the launcher's folders, links and covers, with fake folders only.
Every folder and file name of a store comes from stores.py's own constants, so no store word is written here.
Run: python3 -m unittest discover -s desktop/moon-terrace/tests -p "test_stores.py"
"""

import hashlib
import importlib
import json
import os
import shlex
import shutil
import sys
import tempfile
import time
import tracemalloc
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "desktop", "full-moon", "system", "usr", "local", "lib", "yutu-dock"))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonterrace import library, model, stores  # noqa: E402


def kv(obj, depth=0):
    """A dict -> the client's key-values text (test helper)."""
    pad = "\t" * depth
    out = []
    for k, v in obj.items():
        if isinstance(v, dict):
            out.append('%s"%s"\n%s{\n%s%s}\n' % (pad, k, pad, kv(v, depth + 1), pad))
        else:
            out.append('%s"%s"\t\t"%s"\n' % (pad, k, str(v).replace("\\", "\\\\").replace('"', '\\"')))
    return "".join(out)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def manifest(app_id, name, flags=4, **extra):
    state = {"appid": app_id, "name": name, "StateFlags": flags, "installdir": name}
    state.update(extra)
    return kv({stores.CLIENT_STATE_KEY: state})


def peak_bytes(fn, *args):
    """(result, the most memory Python held at once while fn ran)."""
    tracemalloc.start()
    try:
        out = fn(*args)
        return out, tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def account_config(apps, size=3200000):
    """An account config of about `size` characters, the shape of a real one: the last-played block (apps
    {id: LastPlayed}) and a big section of other records, some with escaped quotes (test helper)."""
    t = "\t"
    path = stores.CLIENT_LAST_PLAYED_PATH
    head, tail = [], []
    for d, k in enumerate(path):
        head.append(t * d + '"%s"\n' % k + t * d + "{\n")
    d = len(path)
    body = []
    for i, (app_id, when) in enumerate(sorted(apps.items())):
        body.append(t * d + '"%s"\n%s{\n' % (app_id, t * d))
        for key, val in ((stores.CLIENT_LAST_PLAYED_KEY, when), ("Playtime", i * 7), ("Playtime2wks", 0),
                         ("LaunchOptions", "yutu-game %command%")):
            body.append(t * (d + 1) + '"%s"\t\t"%s"\n' % (key, val))
        body.append(t * (d + 1) + '"cloud"\n' + t * (d + 1) + "{\n" + t * (d + 2) + '"last_sync_state"\t\t"ok"\n'
                    + t * (d + 1) + "}\n" + t * d + "}\n")
    for dd in range(d - 1, -1, -1):
        tail.append(t * dd + "}\n")
    text = "".join(head + body + tail[:-1])
    filler, i = [t + '"friends"\n' + t + "{\n"], 0
    used = len(text) + len(filler[0])
    while used < size:
        rec = (t * 2 + '"%d"\n' % (9000000 + i) + t * 2 + "{\n" + t * 3 + '"name"\t\t"Friend \\"%d\\""\n' % i
               + t * 3 + '"avatar"\t\t"%040x"\n' % (i * 2654435761) + t * 2 + "}\n")
        filler.append(rec)
        used += len(rec)
        i += 1
    filler.append(t + "}\n")
    return text + "".join(filler) + tail[-1]


def nest(path, leaf):
    """{"a": {"b": ... leaf}} from a tuple of keys."""
    out = leaf
    for k in reversed(path):
        out = {k: out}
    return out


class Fake(unittest.TestCase):
    """A temporary home with an empty system export folder; never the real home."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="terrace-stores-")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.env = {"HOME": self.home, "XDG_DATA_DIRS": os.path.join(self.tmp, "sys"), "PATH": ""}
        self._export_root = stores.SYSTEM_EXPORT_ROOT
        stores.SYSTEM_EXPORT_ROOT = os.path.join(self.tmp, "varlib")
        stores._MEMO.clear()

    def tearDown(self):
        stores.SYSTEM_EXPORT_ROOT = self._export_root
        stores._MEMO.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # --- the client's layout
    def client_root(self, boxed=False):
        if boxed:
            root = os.path.join(self.home, ".var", "app", stores.CLIENT_SANDBOX_ID, "data", stores.CLIENT_DIR_NAME)
        else:
            root = os.path.join(model.data_home(self.env), stores.CLIENT_DIR_NAME)
        os.makedirs(os.path.join(root, stores.CLIENT_APPS_DIR), exist_ok=True)
        return root

    def add_manifest(self, folder, app_id, name, flags=4, **extra):
        return write(os.path.join(folder, stores.CLIENT_APPS_DIR, stores.CLIENT_MANIFEST_NAME % app_id),
                     manifest(app_id, name, flags, **extra))

    def library_list(self, root, folders):
        entries = {str(i): {"path": p, "label": ""} for i, p in enumerate(folders)}
        write(os.path.join(root, stores.CLIENT_APPS_DIR, stores.CLIENT_LIBRARY_LIST), kv({"libraryfolders": entries}))

    def local_config(self, root, account, times):
        apps = {k: {stores.CLIENT_LAST_PLAYED_KEY: t} for k, t in times.items()}
        path = os.path.join(root, stores.CLIENT_ACCOUNTS_DIR, account, *stores.CLIENT_LOCAL_CONFIG)
        write(path, kv(nest(stores.CLIENT_LAST_PLAYED_PATH, apps)))

    # --- the launcher's layout
    def launcher_root(self, boxed=True):
        if boxed:
            root = os.path.join(self.home, ".var", "app", stores.LAUNCHER_SANDBOX_ID, "config",
                                stores.LAUNCHER_DIR_NAME)
        else:
            root = os.path.join(model.config_home(self.env), stores.LAUNCHER_DIR_NAME)
        os.makedirs(root, exist_ok=True)
        return root

    def launcher_list(self, root, runner, data):
        write(os.path.join(root, stores.LAUNCHER_RUNNERS[runner][1]), json.dumps(data))

    def launcher_cache(self, root, runner, data):
        write(os.path.join(root, stores.LAUNCHER_RUNNERS[runner][2]), json.dumps(data))


class KeyValues(unittest.TestCase):

    def test_nested_values_escapes_comments_and_conditions(self):
        text = ('// a comment\n"Top"\n{\n\t"name"\t\t"Say \\"hi\\" \\\\ ok"\n\t"plain"\tword [$COND]\n'
                '\t"inner"\n\t{\n\t\t"x"\t"1"\n\t}\n\t"name"\t"second"\n}\n')
        self.assertEqual(stores.parse_keyvalues(text),
                         {"Top": {"name": 'Say "hi" \\ ok', "plain": "word", "inner": {"x": "1"}}})

    def test_broken_text_gives_nothing(self):
        good = kv({"A": {"b": "1", "c": {"d": "2"}}})
        self.assertEqual(stores.parse_keyvalues(good), {"A": {"b": "1", "c": {"d": "2"}}})
        for cut in range(1, len(good) - 1):
            truncated = good[:cut]
            self.assertEqual(stores.parse_keyvalues(truncated), {}, "truncated at %d" % cut)
        for bad in ('"a" "b" }', '}', '"a" {', '"lonely"', '{ "a" "b" }', None, 42, b'"a" "b"'):
            self.assertEqual(stores.parse_keyvalues(bad), {}, repr(bad))

    def test_depth_limit_is_32(self):
        def deep(n):
            return '"k" { ' * n + '"v" "1" ' + "} " * n
        self.assertNotEqual(stores.parse_keyvalues(deep(32)), {})
        self.assertEqual(stores.parse_keyvalues(deep(33)), {})

    def test_large_garbage_never_raises(self):
        junk = ("\x00\xff{{}}\"\\" * 5000)
        self.assertEqual(stores.parse_keyvalues(junk), {})

    def test_one_long_quoted_text_takes_no_memory_per_character(self):
        # a pattern that repeats a group per character held about 160 bytes per character: 190 MB for this 1 MiB
        n = 1 << 20
        cases = {'"k" "' + "a" * n + '"': {"k": ""},                       # longer than MAX_KV_VALUE: ""
                 '"k" "' + "a" * n: {},                                    # never closes
                 '"k" "' + "\\n" * (n // 2) + '"': {"k": ""},             # escapes all the way
                 '"k" "' + '\\"' * (n // 2) + '"': {"k": ""},             # escaped quotes all the way
                 '"k" "' + "\\" * n: {}}                                  # backslashes, no end
        for text, want in cases.items():
            got, peak = peak_bytes(stores.parse_keyvalues, text)
            self.assertEqual(got, want, text[:12])
            self.assertLess(peak, 4 * n, "%r... held %d bytes" % (text[:12], peak))

    def test_escapes_and_quotes_inside_values(self):
        text = '"a" "x\\\\" "b" "\\"q\\"" "c" "tab\\there" "d" "\\\\\\"" "e" "%s"' % ("y" * stores.MAX_KV_VALUE)
        self.assertEqual(stores.parse_keyvalues(text),
                         {"a": "x\\", "b": '"q"', "c": "tab\there", "d": '\\"', "e": "y" * stores.MAX_KV_VALUE})
        self.assertEqual(stores.parse_keyvalues('"e" "%s"' % ("y" * (stores.MAX_KV_VALUE + 1))), {"e": ""})

    def test_item_and_token_limits(self):
        ok = "".join('"k%d" "v"\n' % i for i in range(stores.MAX_KV_ITEMS))
        self.assertEqual(len(stores.parse_keyvalues(ok)), stores.MAX_KV_ITEMS)
        self.assertEqual(stores.parse_keyvalues(ok + '"one" "more"\n'), {})
        self.assertEqual(stores.MAX_KV_TOKENS, 4 * stores.MAX_KV_ITEMS)
        same = '"k" "v"\n' * (stores.MAX_KV_TOKENS // 2 + 1)                # few keys, too many tokens
        self.assertEqual(stores.parse_keyvalues(same), {})

    def test_find_block_reads_only_the_path(self):
        apps = {str(1000 + i): 1700000000 + i for i in range(550)}
        text = account_config(apps)
        self.assertGreater(len(text), 3000000)
        path = stores.CLIENT_LAST_PLAYED_PATH
        block = stores.find_block(text, path)
        self.assertEqual(len(block), 550)
        self.assertEqual(block["1549"][stores.CLIENT_LAST_PLAYED_KEY], "1700000549")
        self.assertEqual(block, stores._walk(stores.parse_keyvalues(text), path))     # the same as reading it all
        t0 = time.perf_counter()
        stores.find_block(text, path)
        self.assertLess((time.perf_counter() - t0) * 1000.0, model.LIBRARY_BUDGET_MS / 2.0)
        # keys compared without case; a key that holds text, not a block, is passed over
        inner = [(path[1].lower(), "text")] + list(nest(path[1:-1] + (path[-1].title(),), {"1": {"a": "b"}}).items())
        odd = kv({path[0].upper(): dict(inner)})
        self.assertNotEqual(path[1].lower(), path[1])
        self.assertEqual(stores.find_block(odd, path), {"1": {"a": "b"}})
        cut = text[:text.index('"1549"')]
        self.assertEqual(stores.find_block(cut, path), {})                     # the block never closes
        self.assertEqual(stores.find_block("nothing here", path), {})
        self.assertEqual(stores.find_block(None, path), {})


class ClientGames(Fake):

    def test_two_library_folders(self):
        root = self.client_root()
        second = os.path.join(self.tmp, "drive2", "games")
        os.makedirs(os.path.join(second, stores.CLIENT_APPS_DIR))
        self.library_list(root, [root, second, "relative/folder", os.path.join(self.tmp, "missing"),
                                 second + "/../games"])
        self.add_manifest(root, "440", "Kiln Fortress")
        self.add_manifest(second, "570", "Salt Road Couriers")
        games = stores.find_client_games(self.env)
        self.assertEqual(sorted((g.key, g.title) for g in games),
                         [("client:440", "Kiln Fortress"), ("client:570", "Salt Road Couriers")])
        for g in games:
            self.assertEqual((g.source, g.runner), (model.SOURCE_CLIENT, ""))
        watched = stores.watch_dirs(self.env)
        self.assertIn(os.path.join(root, stores.CLIENT_APPS_DIR), watched)
        self.assertIn(os.path.join(second, stores.CLIENT_APPS_DIR), watched)

    def test_older_library_list_shape(self):
        root = self.client_root()
        second = os.path.join(self.tmp, "old")
        os.makedirs(os.path.join(second, stores.CLIENT_APPS_DIR))
        write(os.path.join(root, stores.CLIENT_APPS_DIR, stores.CLIENT_LIBRARY_LIST),
              kv({"LibraryFolders": {"TimeNextStatsReport": "1", "1": second}}))
        self.add_manifest(second, "10", "Paper Fleet Admiral")
        self.assertEqual([g.key for g in stores.find_client_games(self.env)], ["client:10"])

    def test_state_flag_4(self):
        root = self.client_root()
        for app_id, flags in (("1", 4), ("2", 6), ("3", 1030), ("4", 2), ("5", 0), ("6", 1024), ("7", "x"),
                              ("8", -4)):
            self.add_manifest(root, app_id, "Game %s" % app_id, flags)
        self.assertEqual(sorted(g.ref for g in stores.find_client_games(self.env)), ["1", "2", "3"])

    def test_tool_names_are_the_designs(self):
        # 5.3 row 1 names three tools; their names are pinned by a hash so no store word is written here
        self.assertEqual(hashlib.sha256("\n".join(stores.TOOL_PREFIXES).encode("utf-8")).hexdigest(),
                         "20400d1ef35f05f41fe8b51cca903223f462a89492273beb9579fc122ff0c523")
        self.assertEqual(hashlib.sha256("\n".join(stores.CLIENT_LAST_PLAYED_PATH).encode("utf-8")).hexdigest(),
                         "e03ac0f7ac305052b3c6afcf895c76925cf8fc19ff000d517d2273d71ebf10ca")
        self.assertEqual(stores.CLIENT_INSTALLED_FLAG, 4)

    def test_tool_filter(self):
        root = self.client_root()
        for i, prefix in enumerate(stores.TOOL_PREFIXES):
            self.add_manifest(root, str(100 + i), prefix + " 9.0")
        self.add_manifest(root, "200", "Moth and Meridian")
        self.add_manifest(root, "201", "The " + stores.TOOL_PREFIXES[0])     # starts otherwise: a game
        self.assertEqual(sorted(g.ref for g in stores.find_client_games(self.env)), ["200", "201"])
        self.assertTrue(all(stores.is_tool(p) for p in stores.TOOL_PREFIXES))

    def test_bad_records_are_skipped(self):
        root = self.client_root()
        apps = os.path.join(root, stores.CLIENT_APPS_DIR)
        self.add_manifest(root, "1", "Good One")
        good = manifest("2", "Cut Short")
        write(os.path.join(apps, stores.CLIENT_MANIFEST_NAME % "2"), good[:len(good) // 2])      # truncated
        write(os.path.join(apps, stores.CLIENT_MANIFEST_NAME % "3"), manifest("999", "Wrong Id"))
        write(os.path.join(apps, stores.CLIENT_MANIFEST_NAME % "4"), "\x00\x01 not a record {{{")
        write(os.path.join(apps, stores.CLIENT_MANIFEST_NAME % "5"), manifest("5", "   "))       # no name
        write(os.path.join(apps, stores.CLIENT_MANIFEST_NAME % "6"),
              manifest("6", "Huge", note="x" * model.MAX_SMALL_FILE_BYTES))
        os.symlink(os.path.join(apps, stores.CLIENT_MANIFEST_NAME % "1"),
                   os.path.join(apps, stores.CLIENT_MANIFEST_NAME % "7"))                      # a link
        os.mkdir(os.path.join(apps, stores.CLIENT_MANIFEST_NAME % "8"))                         # a folder
        write(os.path.join(apps, "-" + stores.CLIENT_MANIFEST_NAME % "9"), manifest("9", "Dash"))
        write(os.path.join(apps, stores.CLIENT_MANIFEST_NAME % "10" + ".tmp"), manifest("10", "Temp"))
        write(os.path.join(apps, stores.CLIENT_MANIFEST_NAME % "11"), manifest("11", "Bad\x07Title\u202e"))
        self.assertEqual(sorted((g.ref, g.title) for g in stores.find_client_games(self.env)),
                         [("1", "Good One"), ("11", "Bad Title")])

    def test_broken_library_list_still_reads_the_root(self):
        root = self.client_root()
        write(os.path.join(root, stores.CLIENT_APPS_DIR, stores.CLIENT_LIBRARY_LIST), '"libraryfolders" { "0" {')
        self.add_manifest(root, "3", "Vault of Quiet Bells")
        self.assertEqual([g.ref for g in stores.find_client_games(self.env)], ["3"])

    def test_last_played_from_every_account(self):
        root = self.client_root()
        self.add_manifest(root, "440", "Kiln Fortress")
        self.add_manifest(root, "570", "Salt Road Couriers")
        self.add_manifest(root, "620", "Heron Over Granite")
        self.local_config(root, "1001", {"440": 1700000000, "570": 1600000000})
        self.local_config(root, "1002", {"440": 1500000000, "570": 1650000000, "620": "garbage"})
        played = {g.ref: g.last_played for g in stores.find_client_games(self.env)}
        self.assertEqual(played, {"440": 1700000000, "570": 1650000000, "620": 0})
        never = {g.ref: g.never for g in stores.find_client_games(self.env)}
        self.assertEqual((never["440"], never["570"]), (False, False))

    def test_never_played_only_where_the_store_says_so(self):
        root = self.client_root()
        self.add_manifest(root, "440", "Kiln Fortress")
        self.add_manifest(root, "570", "Salt Road Couriers")
        self.assertEqual([g.never for g in stores.find_client_games(self.env)], [False, False])    # no list at all
        self.local_config(root, "1001", {"440": 1700000000})
        self.assertEqual({g.ref: g.never for g in stores.find_client_games(self.env)}, {"440": False, "570": True})

    def test_linked_and_sandboxed_roots_count_once(self):
        root = self.client_root()
        link = os.path.join(self.home, *stores.CLIENT_HOME_LINK)
        os.makedirs(os.path.dirname(link))
        os.symlink(root, link)
        self.add_manifest(root, "1", "One")
        self.assertEqual(len(stores.client_roots(self.env)), 1)
        boxed = self.client_root(boxed=True)
        self.add_manifest(boxed, "1", "One again")
        self.add_manifest(boxed, "2", "Two")
        self.assertEqual(len(stores.client_roots(self.env)), 2)
        self.assertEqual(sorted((g.ref, g.title) for g in stores.find_client_games(self.env)),
                         [("1", "One"), ("2", "Two")])

    def test_no_home_no_games(self):
        self.client_root()
        for env in ({}, {"HOME": ""}, {"HOME": "relative"}):
            self.assertEqual(stores.find_client_games(env), [])
            self.assertEqual(stores.find_launcher_games(env), [])


class LauncherGames(Fake):

    def four_lists(self, root):
        self.launcher_list(root, "a", {"Alpha": {"app_name": "Alpha", "title": "Tin Comet Rally", "is_dlc": False},
                                       "AlphaDlc": {"app_name": "AlphaDlc", "title": "Extra", "is_dlc": True},
                                       "bad id!": {"title": "Bad"}})
        self.launcher_cache(root, "a", {"library": [{"app_name": "Alpha", "title": "Ignored",
                                                     "art_square": "https://img.example/a-tall.jpg",
                                                     "art_cover": "https://img.example/a-wide.jpg"}]})
        self.launcher_list(root, "b", {"installed": [{"appName": "1207", "version": "2"},
                                                     {"appName": "1300"}, "not a record", 5]})
        self.launcher_cache(root, "b", {"games": [{"app_name": "1207", "title": "The Ninth Kiln",
                                                   "art_square": "javascript:alert(1)"}]})
        self.launcher_list(root, "c", [{"id": "prod.abc-123", "version": "1"}])
        self.launcher_cache(root, "c", {"library": [{"app_name": "prod.abc-123", "title": "Skiff of the Lower Sky"}]})
        self.launcher_list(root, "side", {"games": [{"app_name": "own1", "title": "Copper Orchard",
                                                     "art_cover": "https://img.example/own.png"}]})

    def test_the_four_lists(self):
        root = self.launcher_root()
        self.four_lists(root)
        games = {g.key: g for g in stores.find_launcher_games(self.env)}
        self.assertEqual(sorted(games), ["launcher/a:Alpha", "launcher/b:1207", "launcher/b:1300",
                                         "launcher/c:prod.abc-123", "launcher/side:own1"])
        self.assertEqual(games["launcher/a:Alpha"].title, "Tin Comet Rally")
        self.assertEqual(games["launcher/b:1207"].title, "The Ninth Kiln")
        self.assertEqual(games["launcher/b:1300"].title, model.TEXT_UNNAMED_GAME)      # no title anywhere, no folder
        self.assertEqual(games["launcher/c:prod.abc-123"].title, "Skiff of the Lower Sky")
        self.assertEqual(games["launcher/side:own1"].title, "Copper Orchard")
        self.assertEqual(games["launcher/a:Alpha"].hint,
                         "https://img.example/a-tall.jpg\nhttps://img.example/a-wide.jpg")
        self.assertEqual(games["launcher/b:1207"].hint, "")                      # only http or https
        self.assertEqual(games["launcher/side:own1"].hint, "https://img.example/own.png")
        for g in games.values():
            self.assertEqual(g.source, model.SOURCE_LAUNCHER)
            self.assertIn(g.runner, model.RUNNERS)
            self.assertLessEqual(len(g.hint), model.MAX_HINT)
        watched = stores.watch_dirs(self.env)
        self.assertEqual(len([w for w in watched if w.startswith(root)]), 4)

    def test_a_game_without_a_title_is_called_after_its_folder(self):
        root = self.launcher_root()
        self.launcher_list(root, "b", {"installed": [
            {"appName": "1300", "install_path": "/games/Tin Comet Rally"}, {"appName": "1301", "install_path": "/x/1301"}]})
        self.assertEqual({g.ref: g.title for g in stores.find_launcher_games(self.env)},
                         {"1300": "Tin Comet Rally", "1301": model.TEXT_UNNAMED_GAME})

    def test_malformed_and_truncated_lists(self):
        root = self.launcher_root()
        self.four_lists(root)
        full = json.dumps({"installed": [{"appName": "1207"}]})
        write(os.path.join(root, stores.LAUNCHER_RUNNERS["b"][1]), full[:-5])            # truncated
        write(os.path.join(root, stores.LAUNCHER_RUNNERS["c"][1]), "[" * 100000)        # too deep
        write(os.path.join(root, stores.LAUNCHER_RUNNERS["side"][1]), '{"games": "nope"}')
        write(os.path.join(root, stores.LAUNCHER_RUNNERS["a"][2]), "\xff\xfe garbage")  # broken cache
        games = stores.find_launcher_games(self.env)
        self.assertEqual([(g.key, g.title, g.hint) for g in games], [("launcher/a:Alpha", "Tin Comet Rally", "")])

    def test_native_folder_and_both(self):
        native = self.launcher_root(boxed=False)
        self.launcher_list(native, "a", {"N": {"app_name": "N", "title": "Native One"}})
        self.assertEqual([g.key for g in stores.find_launcher_games(self.env)], ["launcher/a:N"])
        argv = stores.launch_argv(model.SOURCE_LAUNCHER, "a", "N", self.env)
        self.assertEqual(argv[0], stores.LAUNCHER_PROGRAM)
        boxed = self.launcher_root(boxed=True)
        self.launcher_list(boxed, "a", {"N": {"app_name": "N", "title": "Boxed One"}})
        self.assertEqual([(g.key, g.title) for g in stores.find_launcher_games(self.env)],
                         [("launcher/a:N", "Boxed One")])
        self.assertEqual(stores.launch_argv(model.SOURCE_LAUNCHER, "a", "N", self.env)[:3],
                         (stores.SANDBOX_PROGRAM, "run", stores.LAUNCHER_SANDBOX_ID))


class Json(Fake):

    def test_too_many_values_is_turned_away_before_parsing(self):
        path = os.path.join(self.tmp, "list.json")
        write(path, "[" + ",".join(["{}"] * (stores.MAX_JSON_VALUES + 1)) + "]")
        got, peak = peak_bytes(stores.read_json, path)
        self.assertIsNone(got)
        self.assertLess(peak, 3 * os.path.getsize(path))       # parsed, it held about 36 MB
        write(path, "[" + ",".join(["{}"] * 1000) + "]")
        self.assertEqual(len(stores.read_json(path)), 1000)
        write(path, json.dumps({"k%d" % i: 1 for i in range(stores.MAX_JSON_VALUES + 1)}))
        self.assertIsNone(stores.read_json(path))

    def test_read_text_limits(self):
        path = write(os.path.join(self.tmp, "a.txt"), "abc\xff")
        self.assertEqual(stores.read_text(path, 10), "abc\xff")
        self.assertIsNone(stores.read_text(path, 4))
        self.assertIsNone(stores.read_text(self.tmp, 10))                     # a folder
        link = os.path.join(self.tmp, "link.txt")
        os.symlink(path, link)
        self.assertIsNone(stores.read_text(link, 10))
        self.assertEqual(stores.read_text(link, 10, follow=True), "abc\xff")
        with open(path, "wb") as f:
            f.write(b"ok\xff\xfe")
        self.assertEqual(stores.read_text(path, 10), "ok\ufffd\ufffd")


class Links(Fake):

    def test_client_link(self):
        self.client_root()
        argv = stores.launch_argv(model.SOURCE_CLIENT, "", "440", self.env)
        self.assertEqual(argv, (stores.CLIENT_PROGRAM, stores.CLIENT_LINK % "440"))
        self.assertNotIn("yutu-game", argv)

    def test_client_link_when_only_sandboxed(self):
        self.client_root(boxed=True)
        self.assertEqual(stores.launch_argv(model.SOURCE_CLIENT, "", "440", self.env),
                         (stores.SANDBOX_PROGRAM, "run", stores.CLIENT_SANDBOX_ID, stores.CLIENT_LINK % "440"))

    def test_launcher_link(self):
        for runner in model.RUNNERS:
            argv = stores.launch_argv(model.SOURCE_LAUNCHER, runner, "Game-1.x", self.env)
            self.assertEqual(argv[:3], (stores.SANDBOX_PROGRAM, "run", stores.LAUNCHER_SANDBOX_ID))
            self.assertEqual(argv[3:5], stores.LAUNCHER_FLAGS)
            self.assertEqual(argv[5], stores.LAUNCHER_LINK % ("Game-1.x", stores.LAUNCHER_RUNNERS[runner][0]))
            self.assertEqual(len(argv), 6)
            self.assertNotIn("yutu-game", argv)

    def test_bad_targets(self):
        bad = ((model.SOURCE_CLIENT, "", "abc"), (model.SOURCE_CLIENT, "", "1;rm"), (model.SOURCE_CLIENT, "a", "1"),
               (model.SOURCE_LAUNCHER, "z", "x"), (model.SOURCE_LAUNCHER, "a", "x y"),
               (model.SOURCE_LAUNCHER, "a", "x&runner=b"), (model.SOURCE_MENU, "", "org.example.Game"),
               ("other", "", "1"), (model.SOURCE_CLIENT, "", ""))
        for source, runner, ref in bad:
            self.assertIsNone(stores.launch_argv(source, runner, ref, self.env), (source, runner, ref))

    def test_expected_windows_is_any(self):
        self.assertEqual(stores.expected_windows(model.SOURCE_CLIENT, "", "440"), ())
        self.assertEqual(stores.expected_windows(model.SOURCE_LAUNCHER, "a", "x"), ())

    def test_duplicate_entries(self):
        client = " ".join(shlex.quote(a) for a in stores.launch_argv(model.SOURCE_CLIENT, "", "440", self.env))
        launcher = " ".join(shlex.quote(a) for a in stores.launch_argv(model.SOURCE_LAUNCHER, "b", "12", self.env))
        self.assertTrue(stores.is_duplicate_entry("x", {"Exec": client}))
        self.assertTrue(stores.is_duplicate_entry("y", {"Exec": launcher}))
        self.assertTrue(stores.is_duplicate_entry(stores.CLIENT_OWN_ENTRIES[0], {"Exec": "x"}))
        self.assertTrue(stores.is_duplicate_entry(stores.LAUNCHER_SANDBOX_ID, {"Exec": "x"}))
        self.assertFalse(stores.is_duplicate_entry("org.example.Game", {"Exec": "example-game --full"}))
        self.assertFalse(stores.is_duplicate_entry("org.example.Game", None))

    def test_record_key(self):
        self.assertEqual(stores.record_key("/x/" + stores.CLIENT_MANIFEST_NAME % "440"), "client:440")
        for p in ("/x/" + stores.CLIENT_MANIFEST_NAME % "440" + ".tmp", "/x/" + stores.LAUNCHER_RUNNERS["a"][1],
                  "/x/other.acf", None, 5, ""):
            self.assertIsNone(stores.record_key(p), p)

    def test_menu_export_folders(self):
        dirs = stores.extra_menu_dirs(self.env)
        self.assertEqual(dirs[0], os.path.join(self.home, ".local", "share", *stores.SANDBOX_USER_EXPORTS
                                               + ("applications",)))
        self.assertEqual(dirs[1], os.path.join(stores.SYSTEM_EXPORT_ROOT, "exports", "share", "applications"))
        self.assertTrue(stores.extra_icon_dirs(self.env)[0].endswith(os.path.join("share", "icons")))


class Covers(Fake):

    def test_client_order_and_both_layouts(self):
        root = self.client_root()
        self.local_config(root, "1001", {})
        self.local_config(root, "1002", {})
        game = model.Game("client:440", model.SOURCE_CLIENT, "", "440", "Kiln Fortress")
        got = stores.cover_candidates(game, self.env)
        self.assertEqual([c.kind for c in got], [model.COVER_OWNER_ART, model.COVER_OWNER_ART,
                                                 model.COVER_STORE_CACHE, model.COVER_STORE_CACHE])
        acct = os.path.join(root, stores.CLIENT_ACCOUNTS_DIR)
        self.assertEqual(got[0].path, os.path.join(acct, "1001", "config", "grid", "440p.png"))
        self.assertEqual(got[1].path, os.path.join(acct, "1002", "config", "grid", "440p.png"))
        self.assertEqual(got[2].path, os.path.join(root, "appcache", "librarycache", "440", "library_600x900.jpg"))
        self.assertEqual(got[3].path, os.path.join(root, "appcache", "librarycache", "440_library_600x900.jpg"))

    def test_launcher_cache_names(self):
        root = self.launcher_root()
        url = "https://img.example/a-tall.jpg"
        game = model.Game("launcher/a:Alpha", model.SOURCE_LAUNCHER, "a", "Alpha", "Tin Comet Rally",
                          hint=url + "\nftp://no\n" + url + "2")
        got = stores.cover_candidates(game, self.env)
        self.assertEqual(got, [model.Cover(model.COVER_LAUNCHER_CACHE, os.path.join(
            root, stores.LAUNCHER_IMAGES, hashlib.sha256(url.encode()).hexdigest()))])

    def test_menu_and_odd_games_have_none(self):
        self.client_root()
        for g in (model.Game("menu:x", model.SOURCE_MENU, "", "x", "X"),
                  model.Game("client:../1", model.SOURCE_CLIENT, "", "../1", "X"), None):
            self.assertEqual(stores.cover_candidates(g, self.env), [])


class WithLibrary(Fake):
    """The library over real fake store folders: duplicates, the time budget, the re-read gate."""

    def menu_entry(self, app_id, exec_line, name=None):
        write(os.path.join(model.data_home(self.env), "applications", app_id + ".desktop"),
              "[Desktop Entry]\nType=Application\nName=%s\nExec=%s\nCategories=Game;\n" % (name or app_id, exec_line))

    def test_store_shortcuts_are_not_listed_twice(self):
        root = self.client_root()
        self.add_manifest(root, "440", "Kiln Fortress")
        lroot = self.launcher_root()
        self.launcher_list(lroot, "a", {"Alpha": {"app_name": "Alpha", "title": "Tin Comet Rally"}})
        client = " ".join(shlex.quote(a) for a in stores.launch_argv(model.SOURCE_CLIENT, "", "440", self.env))
        launcher = " ".join(shlex.quote(a) for a in stores.launch_argv(model.SOURCE_LAUNCHER, "a", "Alpha", self.env))
        self.menu_entry("shortcut-kiln", client, "Kiln Fortress")
        self.menu_entry("shortcut-alpha", launcher, "Tin Comet Rally")
        self.menu_entry(stores.CLIENT_OWN_ENTRIES[0], "store-client %U")
        self.menu_entry("org.example.Chess", "example-chess", "Moon Chess")
        keys = sorted(g.key for g in library.read_all(self.env))
        self.assertEqual(keys, ["client:440", "launcher/a:Alpha", "menu:org.example.Chess"])

    def build_500(self):
        root = self.client_root()
        apps = os.path.join(root, stores.CLIENT_APPS_DIR)
        for i in range(250):
            write(os.path.join(apps, stores.CLIENT_MANIFEST_NAME % (1000 + i)),
                  manifest(str(1000 + i), "Client Game %d" % i, LastUpdated="1700000000", SizeOnDisk="123456789",
                           buildid="9", LastOwner="1", AutoUpdateBehavior="0"))
        # an account config of real size (3.2 MB): the client rewrites it when a game ends, just as the menu returns
        write(os.path.join(root, stores.CLIENT_ACCOUNTS_DIR, "1001", *stores.CLIENT_LOCAL_CONFIG),
              account_config({str(1000 + i): 1700000000 + i for i in range(250)}))
        lroot = self.launcher_root()
        self.launcher_list(lroot, "a", {"G%d" % i: {"app_name": "G%d" % i, "title": "Launcher Game %d" % i,
                                                    "install_path": "/games/G%d" % i} for i in range(100)})
        self.launcher_list(lroot, "b", {"installed": [{"appName": str(5000 + i)} for i in range(100)]})
        self.launcher_cache(lroot, "b", {"games": [{"app_name": str(5000 + i), "title": "Shelf Game %d" % i,
                                                    "art_square": "https://img.example/%d.jpg" % i}
                                                   for i in range(100)]})
        for i in range(50):
            self.menu_entry("org.example.Game%d" % i, "example-game-%d --full" % i, "Menu Game %d" % i)

    def test_500_games_inside_the_budget(self):
        self.build_500()
        best = None
        for _ in range(3):
            stores._MEMO.clear()             # every run reads every file, as the first show does
            t0 = time.perf_counter()
            games = library.read_all(self.env)
            ms = (time.perf_counter() - t0) * 1000.0
            best = ms if best is None else min(best, ms)
        self.assertEqual(len(games), 500)
        self.assertEqual(games[0].key, "client:1249")                    # most recently played first
        self.assertEqual(games[0].last_played, 1700000249)
        # budget 50 ms (5.3) with every file read cold, the best of three runs (about 15 ms on the test machine)
        self.assertLess(best, model.LIBRARY_BUDGET_MS, "500 games took %.1f ms" % best)

    def test_100_rewrites_of_one_record_cause_at_most_one_reread(self):
        root = self.client_root()
        apps = os.path.join(root, stores.CLIENT_APPS_DIR)
        self.add_manifest(root, "1", "Known Game")
        known = set(g.key for g in library.read_all(self.env))
        gate = library.ReadGate()
        path = os.path.join(apps, stores.CLIENT_MANIFEST_NAME % "77")
        rereads, now = 0, 1000.0
        for i in range(100):
            # a download writes a temporary file and moves it over the record, again and again
            write(path + ".tmp", manifest("77", "Downloading", flags=1026 if i < 99 else 4))
            os.replace(path + ".tmp", path)
            for event, p in (("created", path + ".tmp"), ("changed", path + ".tmp"), ("moved", path),
                             ("changed", path)):
                if gate.want(event, p, known, now):
                    rereads += 1
                    known = set(g.key for g in library.read_all(self.env))
            now += 0.5 if i % 2 else 30.0     # spread over far more than 10 s
        self.assertEqual(rereads, 1)
        known_path = os.path.join(apps, stores.CLIENT_MANIFEST_NAME % "1")
        self.assertFalse(library.ReadGate().want("created", known_path, {"client:1"}, now))


class Imports(unittest.TestCase):

    def test_imports_without_gtk(self):
        saved = {n: sys.modules.get(n) for n in ("gi", "cairo", "moonterrace.stores", "yutudock")}
        try:
            sys.modules["gi"] = None         # any import of these now fails
            sys.modules["cairo"] = None
            sys.modules["yutudock"] = None
            sys.modules.pop("moonterrace.stores", None)
            mod = importlib.import_module("moonterrace.stores")
            self.assertTrue(callable(mod.find_client_games))
        finally:
            for n, m in saved.items():
                if m is None:
                    sys.modules.pop(n, None)
                else:
                    sys.modules[n] = m
            import moonterrace
            moonterrace.stores = sys.modules["moonterrace.stores"]


if __name__ == "__main__":
    unittest.main()
