#!/usr/bin/env python3
"""Tests for yutu-bench with made-up frame-time logs and a fake /proc + /sys tree."""

import importlib.machinery
import importlib.util
import io
import json
import os
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "yutu-bench")
loader = importlib.machinery.SourceFileLoader("yutu_bench", SCRIPT)
spec = importlib.util.spec_from_loader("yutu_bench", loader)
B = importlib.util.module_from_spec(spec)
loader.exec_module(B)

HEADER = ("os,cpu,gpu,ram,kernel,driver,cpuscheduler\n"
          "Yutu,Test CPU,Test GPU,32,6.18,595,lavd\n"
          "fps,frametime,cpu_load,gpu_load,cpu_temp,gpu_temp,elapsed\n")


def w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


class Bench(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def log(self, name, times):
        p = os.path.join(self.d, name)
        w(p, HEADER + "".join("%.1f,%.3f,10,90,50,60,%d\n" % (1000 / t, t, i) for i, t in enumerate(times)))
        return p

    def test_stats_lows(self):
        # 990 frames at 10 ms, 10 frames at 50 ms: the 1% low is the 99th percentile frame (10 ms -> 100 fps
        # would hide the hitches, so 1000 frames with 10 slow ones put the 99th percentile on 10 ms and the
        # 99.9th on 50 ms).
        st = B.stats([10.0] * 990 + [50.0] * 10)
        self.assertEqual(st["frames"], 1000)
        self.assertEqual(st["low1_fps"], 100.0)
        self.assertEqual(st["low01_fps"], 20.0)
        self.assertEqual(st["worst_ms"], 50.0)
        self.assertAlmostEqual(st["avg_fps"], 1000 * 1000 / 10400, places=1)

    def test_reads_overlay_log_and_rejects_others(self):
        p = self.log("a.csv", [16.7] * 100)
        self.assertEqual(len(B.read_frametimes(p)), 100)
        bad = os.path.join(self.d, "bad.csv")
        w(bad, "a,b\n1,2\n")
        with self.assertRaises(ValueError):
            B.read_frametimes(bad)

    def test_compare_noise_and_real_change(self):
        a = [self.log("a%d.csv" % i, [10.0 + i * 0.1] * 500) for i in range(3)]
        b_same = [self.log("s%d.csv" % i, [10.05 + i * 0.1] * 500) for i in range(3)]
        b_fast = [self.log("f%d.csv" % i, [8.0 + i * 0.1] * 500) for i in range(3)]
        out = io.StringIO()
        self.assertEqual(B.cmd_compare(a, b_same, out)["avg_fps"]["verdict"], "within noise")
        self.assertEqual(B.cmd_compare(a, b_fast, out)["avg_fps"]["verdict"], "better")
        out = io.StringIO()
        B.cmd_compare(a[:1], b_fast[:1], out)
        self.assertIn("fewer than 3 runs", out.getvalue())

    def test_mark_and_diff(self):
        root = os.path.join(self.d, "root")
        home = os.path.join(self.d, "home")
        env = {"HOME": home}

        def state(stall, cpu_uj, bat_uwh, psi):
            w(root + "/proc/vmstat", "nr_free_pages 5\ncompact_stall %d\nthp_fault_alloc 7\npswpin 0\n" % stall)
            w(root + "/proc/pressure/memory", "some avg10=0.00 avg60=0.00 avg300=0.00 total=%d\n"
              "full avg10=0.00 avg60=0.00 avg300=0.00 total=0\n" % psi)
            w(root + "/sys/kernel/mm/transparent_hugepage/enabled", "always [madvise] never")
            w(root + "/sys/class/powercap/intel-rapl:0/energy_uj", str(cpu_uj))
            w(root + "/sys/class/powercap/intel-rapl:0:0/energy_uj", "999999999")
            w(root + "/sys/class/power_supply/BAT0/type", "Battery")
            w(root + "/sys/class/power_supply/BAT0/energy_now", str(bat_uwh))
            # a wireless pad's battery is not the computer's and is never counted
            w(root + "/sys/class/power_supply/pad-battery/type", "Battery")
            w(root + "/sys/class/power_supply/pad-battery/scope", "Device")
            w(root + "/sys/class/power_supply/pad-battery/energy_now", str(bat_uwh // 2 + cpu_uj % 7))
        state(10, 1000000, 50000000, 2000)
        out = io.StringIO()
        self.assertEqual(B.main(["mark", "before"], out=out, environ=env, root=root), 0)
        path = os.path.join(home, ".local/state/yutu/bench/before.json")
        with open(path) as f:
            m = json.load(f)
        m["time"] -= 10.0                        # pretend the run took 10 s
        with open(path, "w") as f:
            json.dump(m, f)
        state(25, 251000000, 49972222, 7000)     # 250 J in 10 s = 25 W; battery 27778 uWh = 100 J -> 10 W
        B.main(["mark", "after"], out=out, environ=env, root=root)
        out = io.StringIO()
        B.main(["diff", "before", "after", "--json"], out=out, environ=env, root=root)
        d = json.loads(out.getvalue())
        self.assertEqual(d["compact_stall"], 15)
        self.assertEqual(d["memory_pressure_some_ms"], 5.0)
        self.assertEqual(d["thp"], ["madvise", "madvise"])
        self.assertAlmostEqual(d["average_watts"]["cpu:intel-rapl:0"], 25.0, delta=0.2)
        self.assertAlmostEqual(d["average_watts"]["battery:BAT0"], 10.0, delta=0.2)
        self.assertNotIn("cpu:intel-rapl:0:0", d["average_watts"])
        self.assertNotIn("battery:pad-battery", d["average_watts"])

    def test_run_sets_logging_and_compare_takes_folders(self):
        seen = {}

        def fake(argv, env):
            seen["argv"], seen["env"] = argv, env
            return 0
        env = {"HOME": self.d, "MANGOHUD_CONFIG": "fps_only"}
        out = io.StringIO()
        self.assertEqual(B.main(["run", "lavd", "--seconds", "30", "--", "game", "-x"], out=out, environ=env,
                                runner=fake), 0)
        folder = os.path.join(self.d, ".local/state/yutu/bench/runs/lavd")
        self.assertEqual(seen["argv"], ["game", "-x"])
        self.assertEqual(seen["env"]["MANGOHUD"], "1")
        self.assertEqual(seen["env"]["MANGOHUD_CONFIG"],
                         "fps_only,output_folder=%s,autostart_log=5,log_duration=30" % folder)
        self.assertTrue(os.path.isdir(folder))
        self.assertEqual(B.main(["run", "x"], out=io.StringIO(), environ=env, runner=fake), 2)
        a = os.path.join(self.d, "A")
        os.makedirs(a)
        for i in range(3):
            self.log("A/r%d.csv" % i, [10.0] * 100)
        w(os.path.join(a, "r0_summary.csv"), "not,a,log\n")
        self.assertEqual(len(B.expand([a])), 3)

    def test_bad_mark_name(self):
        out = io.StringIO()
        self.assertEqual(B.main(["mark", "../x"], out=out, environ={"HOME": self.d}), 2)


class Failures(unittest.TestCase):
    """Every way a run can go wrong ends in one clear line on stderr and a non-zero exit: never a traceback,
    never an empty answer that looks like a result."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.env = {"HOME": self.d, "XDG_STATE_HOME": os.path.join(self.d, "state")}

    def tearDown(self):
        self.tmp.cleanup()

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        rc = B.main(list(argv), out=out, err=err, environ=self.env)
        return rc, out.getvalue(), err.getvalue()

    def test_empty_folder_is_an_error_not_an_empty_answer(self):
        empty = os.path.join(self.d, "empty")
        os.makedirs(empty)
        for argv in (["summary", empty], ["compare", "--a", empty, "--b", empty]):
            rc, out, err = self.run_main(*argv)
            self.assertEqual(rc, 1, argv)
            self.assertIn("no frame-time logs", err)
            self.assertEqual(out, "")

    def test_missing_file(self):
        rc, out, err = self.run_main("summary", os.path.join(self.d, "nope.csv"))
        self.assertEqual(rc, 1)
        self.assertIn("nope.csv: no such file or folder", err)
        self.assertNotIn("Errno", err)

    def test_not_a_log(self):
        p = os.path.join(self.d, "junk.csv")
        w(p, "garbage\n")
        rc, out, err = self.run_main("summary", "--json", p)
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("not a frame-time log", err)

    def test_missing_and_damaged_marks(self):
        rc, out, err = self.run_main("diff", "before", "after")
        self.assertEqual(rc, 1)
        self.assertIn("no mark named before (save one first with: yutu-bench mark before)", err)
        w(os.path.join(self.d, "state", "yutu", "bench", "before.json"), "{bad")
        rc, out, err = self.run_main("diff", "before", "after")
        self.assertEqual(rc, 1)
        self.assertIn("the mark before is damaged", err)
        w(os.path.join(self.d, "state", "yutu", "bench", "before.json"), "[1, 2]")
        rc, out, err = self.run_main("diff", "before", "after")
        self.assertIn("is not a yutu-bench mark", err)

    def test_mark_where_nothing_can_be_written(self):
        blocker = os.path.join(self.d, "state")
        w(blocker, "a file where the folder should be")
        rc, out, err = self.run_main("mark", "before")
        self.assertEqual(rc, 1)
        self.assertIn("state/yutu: not a directory", err)
        self.assertNotIn("Errno", err)
        self.assertEqual(out, "")

    def test_usage_errors_go_to_stderr(self):
        rc, out, err = self.run_main("mark", "../x")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("a mark name is", err)
        rc, out, err = self.run_main("run", "x")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("usage: yutu-bench run", err)


class Stutter(unittest.TestCase):
    def test_counts_hitches(self):
        times = [10.0] * 597 + [25.0, 40.0, 19.0]          # 2 frames over 2 x the 10 ms median
        self.assertEqual(B.stutters(times), 2)
        st = B.stats(times)
        self.assertEqual(st["stutters"], 2)
        self.assertEqual(st["stutters_per_min"], round(2 / (sum(times) / 60000.0), 1))

    def test_fewer_stutters_is_better(self):
        self.assertEqual(B.verdict([5.0, 6.0, 7.0], [1.0, 1.5, 2.0], higher_is_better=False), "better")
        self.assertEqual(B.stutters([]), 0)


if __name__ == "__main__":
    unittest.main()
