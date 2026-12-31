"""Demonstrates an existing defect: files of a deleted project can stay on the disk for ever, while the interface says "Project deleted".

delete_project removes the row first and then the directory with shutil.rmtree(ignore_errors=True). If that does not succeed (a directory
without write permission, as Go's module cache makes them, or files of another user from a container) or the process ends in between, the
workspace stays. The hourly clean-up and `airag cleanup` know uploads and patch backups of deleted projects, but not workspaces; the manual
says that what deleted projects have left "is removed by itself, at the start and every hour".

    AIRAG_SRC=<repo> python workspace_after_project_deletion.py        (as root it starts itself again without CAP_DAC_OVERRIDE)
"""

import os
import shutil
import subprocess
import sys
import time

from pathlib import Path

from dbcommon import app, done, find, new_project, note, ok, temp_data, verdict

WORD = "zqwvkmarker"


def child(data: Path) -> None:
    with app(data) as (c, _):
        q = new_project(c, "other")
        ok(c.put(f"/api/projects/{q}/files/content", json={"path": "plan.md", "content": f"{WORD}\n"}))
        shutil.rmtree = lambda *a, **kw: os._exit(9)
        c.delete(f"/api/projects/{q}")


def main() -> None:
    from airag.ops import datadir

    with temp_data() as data:
        with app(data) as (c, ctx):
            p = new_project(c, "tool")
            ok(c.put(f"/api/projects/{p}/files/content", json={"path": "go/pkg/mod/lib/a.go", "content": f"// {WORD}\n"}))
            ok(c.put(f"/api/projects/{p}/files/content", json={"path": "main.go", "content": f"// {WORD}\n"}))
            os.chmod(data / "workspaces" / p / "go/pkg/mod/lib", 0o555)  # what `go mod download` in the project does
            r = c.delete(f"/api/projects/{p}")
            verdict(not (r.status_code == 200 and find(data, WORD, ignore=("airag.db",))), f"project with a read-only directory: answer {r.status_code} {r.text}, files left: {find(data, WORD, ignore=('airag.db',))}")
            verdict(c.delete(f"/api/projects/{p}").status_code == 200 or not find(data, WORD, ignore=("airag.db",)), "it can be tried again")
        # the same, but the process ends between the row and the directory
        r = subprocess.run([sys.executable, __file__, "child", str(data)], check=False)
        note(f"a second process deleted a project and ended abruptly in between: exit code {r.returncode}")
        old = time.time() - 7 * 86400
        for root, dirs, files in os.walk(data / "workspaces"):
            for n in [*dirs, *files]:
                os.utime(os.path.join(root, n), (old, old))
        with app(data) as (c, ctx):
            ctx.tidy()
            found = [x.name for x in datadir.leftovers(data, *ctx.known_files())]
            left = [x.name for x in (data / "workspaces").iterdir()]
            verdict(not left, f"a week later, after a new start and the clean-up: {len(left)} of 2 workspaces of deleted projects are still there; the clean-up knows {found}")
        os.chmod(data / "workspaces" / p / "go/pkg/mod/lib", 0o755)
    done()


if __name__ == "__main__":
    if os.geteuid() == 0 and not os.environ.get("AIRAG_AGAIN"):
        os.environ["AIRAG_AGAIN"] = "1"
        os.execvp("setpriv", ["setpriv", "--inh-caps=-all", "--bounding-set=-all", sys.executable, *sys.argv])
    child(Path(sys.argv[2])) if sys.argv[1:2] == ["child"] else main()
