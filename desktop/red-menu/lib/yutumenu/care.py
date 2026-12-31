"""The server's answers for web/js/care.js. The page chooses one of these words; it never gives a path,
a file name or a program."""

import os

from . import health, loading, report, safety, updates

MAX_PAGE_LINES = 30
_page_lines = [0]


def act(system, op, args):
    env = getattr(system, "env", None) or os.environ
    mode = getattr(system, "mode", "linux")
    args = args if isinstance(args, dict) else {}
    if op == "care-start-ok":
        return {"ok": safety.confirm(env)}
    if op == "care-log":
        if _page_lines[0] < MAX_PAGE_LINES:
            _page_lines[0] += 1
            safety.log(env, "page: " + str(args.get("line") or "")[:300])
        return {"ok": True}
    if op == "care-updates":
        return updates.view(env, mode)
    if op == "care-launch-progress":
        return loading.view(env)
    if op == "care-loaded":                          # the cup is full (or the reports stopped): the menu steps aside
        hide = getattr(system, "on_hide", None)
        following = loading.waiting()
        loading.end()
        if hide and following:
            hide(0.15)
        return {"ok": True}
    if op == "care-health":
        return health.view(mode, env)
    if op == "care-report":
        return report.save(env, mode)
    return {"ok": False, "error": "The menu asked for something this computer does not know."}
