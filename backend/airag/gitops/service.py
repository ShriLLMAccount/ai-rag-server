"""Git integration with defensive configuration.

Imported repositories are untrusted. Git can execute commands from repository
configuration (``core.fsmonitor``, ``core.hooksPath``, hooks, ``filter.*``,
``diff.*.textconv``, ``core.sshCommand``, ``include.path`` …). Mitigations:

* every git invocation uses an isolated ``HOME``, ``GIT_CONFIG_NOSYSTEM``,
  ``GIT_CONFIG_GLOBAL=/dev/null`` and ``-c`` overrides that disable hooks,
  fsmonitor, pagers, editors, external diff and credential helpers;
* ``.git/config`` is rewritten to a minimal safe form after clone/init and
  verified before each operation (dangerous keys -> operation refused);
* clones use HTTPS only, an allow-listed host, a public-IP check, no
  redirects, no submodule recursion and an empty template directory;
* the sandbox mounts ``.git`` read-only and the file API refuses ``.git``;
* push requires explicit confirmation, refuses protected branches, and the
  token is passed to that single git process via ``GIT_ASKPASS`` only.
"""

from __future__ import annotations

import contextlib
import fnmatch
import ipaddress
import os
import re
import shlex
import shutil
import socket
import subprocess
import tempfile
import threading
import weakref
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..config import Settings
from ..core import netpolicy, resources
from ..core.connections import OUTSIDE, Connections
from ..workspace.service import WorkspaceError, WorkspaceService

SAFE_OVERRIDES = [
    "core.hooksPath=/dev/null",
    "core.fsmonitor=false",
    "core.untrackedCache=false",
    "core.pager=cat",
    "core.editor=true",
    "core.sshCommand=false",
    "credential.helper=",
    "protocol.allow=never",
    "protocol.https.allow=always",
    "protocol.file.allow=never",
    "protocol.ext.allow=never",
    "http.followRedirects=false",
    "submodule.recurse=false",
    "safe.directory=*",
    "init.defaultBranch=main",
    "commit.gpgSign=false",
    "tag.gpgSign=false",
    "gc.auto=0",
    "maintenance.auto=false",
]

DANGEROUS_KEY_PATTERNS = [
    "core.fsmonitor", "core.hookspath", "core.sshcommand", "core.gitproxy", "core.editor", "core.pager",
    "core.askpass", "core.worktree", "core.attributesfile", "core.excludesfile", "core.alternaterefscommand",
    "filter.*", "diff.*.command", "diff.*.textconv", "diff.external", "merge.*.driver", "include.*",
    "includeif.*", "credential.*", "uploadpack.*", "receive.*", "sequence.editor", "gpg.*", "http.*proxy*",
    "http.sslcainfo", "http.sslverify", "url.*.insteadof", "url.*.pushinsteadof", "remote.*.uploadpack",
    "remote.*.receivepack", "remote.*.proxy", "remote.*.vcs", "fetch.fsck*", "transfer.fsck*", "pager.*",
    "alias.*", "sendemail.*", "instaweb.*", "web.browser", "browser.*", "mergetool.*", "difftool.*",
    "status.*", "safe.*", "extensions.worktreeconfig",
]


NO_PUSH = ("pushing uses the credential of this server, which belongs to its owner, and this account may not use it. Nothing was sent. The commit is here and stays. "
           "An administrator can allow it on the machine itself: ")


class GitError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def askpass_script(hosts: list[str]) -> str:
    """GIT_ASKPASS helper that prints the push token only for a prompt naming one of ``hosts``.

    Git's prompts name the URL being authenticated (``Username for 'https://<host>': `` and, once a user name is
    known, a password prompt that adds ``<user>`` plus an at-sign before the host). The host must therefore be
    delimited (after ``//`` or the at-sign, followed by ``'``, ``/`` or ``:``) so that
    ``github.com.attacker.example`` does not match ``github.com``.
    """
    pats = []
    for h in hosts:
        if h:
            q = shlex.quote(h)
            pats += [f"*'//'{q}\"'\"*", f"*//{q}/*", f"*//{q}:*", f"*@{q}\"'\"*", f"*@{q}/*", f"*@{q}:*"]
    patterns = "|".join(pats) or "'no-host-approved'"
    return (f'#!/bin/sh\ncase "$1" in\n  {patterns}) ;;\n  *) exit 1 ;;\nesac\n'
            'case "$1" in\n  Username*) echo "x-access-token" ;;\n'
            '  *) printf "%s\\n" "$AIRAG_PUSH_TOKEN" ;;\nesac\n')


def _matches(key: str, patterns: list[str]) -> bool:
    k = key.lower()
    return any(fnmatch.fnmatch(k, p) for p in patterns)


class GitService:
    def __init__(self, settings: Settings, ws: WorkspaceService, connections: Connections | None = None) -> None:
        self.settings = settings
        self.connections = connections
        self.ws = ws
        self._home = tempfile.mkdtemp(prefix="airag-git-home-")
        self._template = tempfile.mkdtemp(prefix="airag-git-template-")
        # Both go when the service or the program ends; otherwise every start would leave two folders behind.
        self._cleanup = [weakref.finalize(self, shutil.rmtree, folder, ignore_errors=True) for folder in (self._home, self._template)]
        # True while a sandbox execution that could still rewrite this project's .git is running (set by the
        # execution service; see _quiesce).
        self.exec_active: Callable[[str], bool] = lambda project_id: False
        self._busy: set[str] = set()
        self._busy_lock = threading.Lock()

    def close(self) -> None:
        for remove in self._cleanup:
            remove()

    def is_busy(self, project_id: str) -> bool:
        """True while ``git init``/``clone`` runs for the project (executions must not start meanwhile)."""
        with self._busy_lock:
            return project_id in self._busy

    @contextlib.contextmanager
    def _exclusive(self, project_id: str) -> Iterator[None]:
        with self._busy_lock:
            self._busy.add(project_id)
        try:
            yield
        finally:
            with self._busy_lock:
                self._busy.discard(project_id)

    def _quiesce(self, project_id: str) -> None:
        """Refuse to run git while sandboxed code could rewrite ``.git`` underneath it.

        The sandbox mounts ``.git`` read-only only if the directory existed when the container started. An
        execution started without one can create ``.git/config`` (filter drivers, ``core.worktree`` ...) and
        swap it between our verification and the git process reading it, which would run its commands in the
        application. While such an execution is running, git is unavailable for that project (409).
        """
        if self.exec_active(project_id):
            raise GitError("an execution that started before this repository existed is still running and could"
                           " modify .git; wait for it to finish or cancel it", 409)

    # -- low-level runner -----------------------------------------------------------------------
    def _env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": self._home,
            "XDG_CONFIG_HOME": self._home,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": "/bin/false",
            "SSH_ASKPASS": "/bin/false",
            "GIT_SSH_COMMAND": "false",
            "GIT_PROTOCOL_FROM_USER": "0",
            "GIT_ALLOW_PROTOCOL": "https",
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_ATTR_NOSYSTEM": "1",
            "GIT_NO_REPLACE_OBJECTS": "1",
            "GIT_TEMPLATE_DIR": self._template,
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
        }
        if self.settings.git_allow_local_remotes:
            env["GIT_ALLOW_PROTOCOL"] = "https:file"
        if extra:
            env.update(extra)
        return env

    def _git(self, cwd: str | None, args: list[str], *, timeout: int = 60, extra_env: dict[str, str] | None = None,
             check: bool = True, max_output: int = 2_000_000, extra_config: list[str] | None = None) -> str:
        overrides = list(SAFE_OVERRIDES)
        if self.settings.git_allow_local_remotes:
            overrides = [o for o in overrides if not o.startswith("protocol.file.allow")] + ["protocol.file.allow=always"]
        overrides += extra_config or []
        cmd = ["git"]
        if cwd is not None and os.path.isdir(os.path.join(cwd, ".git")) and not os.path.islink(os.path.join(cwd, ".git")):
            # Never let repository configuration (core.worktree, a gitfile ...) redirect where git works.
            cmd += ["--git-dir", os.path.join(cwd, ".git"), "--work-tree", cwd]
        for o in overrides:
            cmd += ["-c", o]
        cmd += args
        try:
            p = subprocess.run(cmd, cwd=cwd, env=self._env(extra_env), capture_output=True, timeout=timeout,
                               check=False, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired as exc:
            raise GitError("git operation timed out", 504) from exc
        except FileNotFoundError as exc:
            raise GitError("git is not installed on the server", 503) from exc
        out = p.stdout[:max_output].decode("utf-8", "replace")
        if check and p.returncode != 0:
            err = p.stderr.decode("utf-8", "replace")[-800:]
            raise GitError(f"git {args[0]} failed: {err.strip()}", 400)
        return out

    def _writable(self, project_id: str) -> None:
        try:
            self.ws.check_writable(project_id)
        except WorkspaceError as exc:
            raise GitError(exc.message, exc.status) from exc

    def _repo(self, project_id: str) -> str:
        self._quiesce(project_id)
        root = self.ws.ensure(project_id)
        gd = Path(root) / ".git"
        if gd.is_symlink() or (gd.exists() and not gd.is_dir()):
            raise GitError(".git is not a directory (refusing to operate)", 400)
        if not gd.is_dir():
            raise GitError("workspace is not a git repository", 404)
        self.verify_config(project_id)
        return root

    # -- config hardening ---------------------------------------------------------------------------
    def config_entries(self, root: str) -> list[tuple[str, str]]:
        out = self._git(root, ["config", "--local", "--no-includes", "--list", "-z"], check=False)
        entries = []
        for item in out.split("\x00"):
            if not item:
                continue
            k, _, v = item.partition("\n")
            entries.append((k, v))
        return entries

    def verify_config(self, project_id: str) -> None:
        root = self.ws.root(project_id)
        bad = [k for k, _ in self.config_entries(root) if _matches(k, DANGEROUS_KEY_PATTERNS)]
        if bad:
            raise GitError(f"repository configuration contains unsafe keys {sorted(set(bad))[:10]};"
                           " use 'sanitize' to reset it", 409)
        hooks = Path(root) / ".git" / "hooks"
        if hooks.is_dir():
            for h in hooks.iterdir():
                if not h.name.endswith(".sample"):
                    raise GitError("repository contains active hooks; use 'sanitize' to remove them", 409)

    def sanitize(self, project_id: str) -> dict[str, Any]:
        """Rewrite .git/config to a minimal safe config and remove hooks/info/attributes."""
        self._writable(project_id)
        self._quiesce(project_id)
        root = self.ws.ensure(project_id)
        gd = Path(root) / ".git"
        if not gd.is_dir() or gd.is_symlink():
            raise GitError("workspace is not a git repository", 404)
        keep: list[tuple[str, str]] = []
        for k, v in self.config_entries(root):
            kl = k.lower()
            if re.fullmatch(r"remote\.[a-z0-9._-]+\.(url|fetch|pushurl)", kl) or \
               re.fullmatch(r"branch\.[^\s]+\.(remote|merge)", kl) or kl in ("user.name", "user.email"):
                if kl.endswith(("url", "pushurl")) and not self._remote_url_ok(v):
                    continue
                keep.append((k, v))
        lines = ["[core]", "\trepositoryformatversion = 0", "\tfilemode = true", "\tbare = false",
                 "\tlogallrefupdates = true"]
        cfg = gd / "config"
        tmp = gd / "config.airag-tmp"
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(tmp, cfg)
        for k, v in keep:
            self._git(root, ["config", "--local", k, v], check=False)
        removed = []
        hooks = gd / "hooks"
        if hooks.is_dir() and not hooks.is_symlink():
            for h in hooks.iterdir():
                if not h.name.endswith(".sample"):
                    if h.is_dir() and not h.is_symlink():
                        continue
                    h.unlink()
                    removed.append(h.name)
        for p in (gd / "info" / "attributes", gd / "info" / "sparse-checkout"):
            if p.exists() and not p.is_dir():
                p.unlink()
        return {"kept_keys": [k for k, _ in keep], "removed_hooks": removed}

    # -- URL policy -----------------------------------------------------------------------------
    def _remote_url_ok(self, url: str) -> bool:
        try:
            self.check_remote_url(url, resolve=False)
            return True
        except GitError:
            return False

    def check_remote_url(self, url: str, *, resolve: bool = True) -> str:
        self._validated_addresses(url, resolve=resolve)
        return url

    def _validated_addresses(self, url: str, *, resolve: bool = True) -> list[str]:
        """Validate ``url`` and return the public addresses its host resolved to (empty if not resolved)."""
        if self.settings.git_allow_local_remotes and (url.startswith("/") or url.startswith("file://")):
            return []
        p = urlparse(url)
        if p.scheme != "https" or not p.hostname:
            raise GitError("only https:// remote URLs are allowed")
        if p.username or p.password:
            raise GitError("credentials must not be embedded in remote URLs")
        host = p.hostname.lower()
        if host not in [h.lower() for h in self.settings.git_allowed_hosts]:
            raise GitError(f"host {host!r} is not in git_allowed_hosts")
        if not resolve:
            return []
        try:
            infos = socket.getaddrinfo(host, p.port or 443, proto=socket.IPPROTO_TCP)
        except OSError as exc:
            raise GitError(f"cannot resolve {host}") from exc
        addrs: list[str] = []
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if netpolicy.is_internal_address(ip):
                raise GitError(f"{host} resolves to a non-public address; refusing (SSRF protection)")
            if str(ip) not in addrs:
                addrs.append(str(ip))
        return addrs

    def remote_pin(self, url: str) -> list[str]:
        """Validate ``url`` and return git ``-c`` options pinning the checked addresses.

        git would otherwise resolve the host again when it connects, leaving a DNS-rebinding window between
        the check and the connection. ``http.curloptResolve`` (git >= 2.37) makes libcurl use exactly the
        addresses that were validated; TLS still verifies the certificate for the original host name.
        """
        # Before the name is looked up: that is a question to somebody else as well.
        if self.connections is not None and not url.startswith(("/", "file:")) and (why := self.connections.blocks(OUTSIDE)):
            raise GitError(f"{why}. Nothing was sent", 409)
        addrs = self._validated_addresses(url)
        if not addrs:
            return []
        p = urlparse(url)
        port = p.port or 443
        fmt = [a if ":" not in a else f"[{a}]" for a in addrs]
        return [f"http.curloptResolve={p.hostname.lower()}:{port}:{','.join(fmt)}"]

    # -- operations ------------------------------------------------------------------------------
    def init(self, project_id: str) -> dict[str, Any]:
        self._writable(project_id)
        self._quiesce(project_id)
        root = self.ws.ensure(project_id)
        if (Path(root) / ".git").exists():
            raise GitError("already a git repository", 409)
        with self._exclusive(project_id):
            self._git(root, ["init", "-q", f"--template={self._template}"])
            self.sanitize(project_id)
        return self.status(project_id)

    def clone(self, project_id: str, url: str, branch: str | None = None) -> dict[str, Any]:
        self._writable(project_id)
        self._quiesce(project_id)
        root = self.ws.ensure(project_id)
        if any(Path(root).iterdir()):
            raise GitError("workspace must be empty to clone into it", 409)
        pin = self.remote_pin(url)
        args = ["clone", "--no-recurse-submodules", f"--template={self._template}", "--depth", "50",
                "--no-tags", "-q"]
        if branch:
            if not re.fullmatch(r"[A-Za-z0-9._/-]{1,200}", branch) or branch.startswith("-"):
                raise GitError("invalid branch name")
            args += ["--branch", branch]
        args += ["--", url, root]
        with self._exclusive(project_id):
            self._git(None, args, timeout=600, extra_config=pin)
            self.sanitize(project_id)
            self.ws.changed(project_id)
        return self.status(project_id)

    def status(self, project_id: str) -> dict[str, Any]:
        root = self._repo(project_id)
        out = self._git(root, ["status", "--porcelain=v2", "--branch", "-z", "--untracked-files=normal"])
        branch, upstream, ahead, behind, head = None, None, 0, 0, None
        files: list[dict[str, Any]] = []
        records = iter(out.split("\x00"))
        for rec in records:  # fields are divided by one blank each, and the path at the end can have some of its own
            if rec.startswith("# branch.head "):
                branch = rec[len("# branch.head "):]
            elif rec.startswith("# branch.oid "):
                head = rec[len("# branch.oid "):]
            elif rec.startswith("# branch.upstream "):
                upstream = rec[len("# branch.upstream "):]
            elif rec.startswith("# branch.ab "):
                m = re.match(r"# branch.ab \+(\d+) -(\d+)", rec)
                if m:
                    ahead, behind = int(m.group(1)), int(m.group(2))
            elif rec.startswith(("1 ", "u ")):
                parts = rec.split(" ", 8 if rec[0] == "1" else 10)
                files.append({"path": parts[-1], "xy": parts[1]})
            elif rec.startswith("2 "):  # renamed: the old name is a record of its own
                parts = rec.split(" ", 9)
                files.append({"path": parts[-1], "xy": parts[1], "from": next(records, "")})
            elif rec.startswith("? "):
                files.append({"path": rec[2:], "xy": "??"})
        from ..workspace.safefs import PathError, normalize_rel

        for f in files:  # such a file is there, but nobody could name it to this server
            try:
                if "\ufffd" in f["path"] + f.get("from", ""):
                    raise PathError("its name is not UTF-8")
                for name in (f["path"], f.get("from")):
                    if name:
                        normalize_rel(name, exact=True)
            except PathError as exc:
                f["unusable"] = str(exc)
        return {"branch": branch, "head": head, "upstream": upstream, "ahead": ahead, "behind": behind,
                "files": files[:2000], "more": max(0, len(files) - 2000), "clean": not files}

    def log(self, project_id: str, limit: int = 50, path: str | None = None) -> list[dict[str, Any]]:
        """``path``: only commits that changed this file, also under the names it had before."""
        root = self._repo(project_id)
        only = []
        if path:
            from ..workspace.safefs import normalize_rel

            only = ["--follow", "--", normalize_rel(path)]
        out = self._git(root, ["log", f"-n{max(1, min(limit, 500))}", "--no-show-signature",
                               "--format=%H%x1f%an%x1f%ae%x1f%at%x1f%s%x1e", *only], check=False)
        commits = []
        for rec in out.split("\x1e"):
            rec = rec.strip()
            if not rec:
                continue
            h, an, ae, at, s = (rec.split("\x1f") + [""] * 5)[:5]
            commits.append({"sha": h, "author": an, "email": ae, "time": int(at or 0), "subject": s})
        return commits

    def commit_diff(self, project_id: str, sha: str) -> dict[str, Any]:
        """What one commit changed, compared with the one before it."""
        if not re.fullmatch(r"[0-9a-f]{7,64}", sha):
            raise GitError("invalid commit id")
        root = self._repo(project_id)
        head = self._git(root, ["show", "--no-show-signature", "--no-patch", "--format=%H%x1f%an%x1f%at%x1f%B", f"{sha}^{{commit}}"])
        full, author, at, message = (head.split("\x1f", 3) + [""] * 4)[:4]
        # -m --first-parent: a merge is shown as what it brought into the branch, not as nothing
        out = self._git(root, ["show", "--no-show-signature", "--format=", "-m", "--first-parent", "--no-ext-diff", "--no-textconv", "--no-color", full])
        return {"sha": full, "author": author, "time": int(at or 0), "message": message.strip(), "diff": out, "shortened": len(out) >= 2_000_000}

    def branches(self, project_id: str) -> list[dict[str, Any]]:
        root = self._repo(project_id)
        out = self._git(root, ["for-each-ref", "--format=%(refname:short)%1f%(objectname)%1f%(HEAD)",
                               "refs/heads"])
        res = []
        for line in out.splitlines():
            name, sha, head = (line.split("\x1f") + ["", "", ""])[:3]
            res.append({"name": name, "sha": sha, "current": head.strip() == "*",
                        "protected": self.is_protected(name)})
        return res

    def diff(self, project_id: str, *, staged: bool = False, path: str | None = None) -> str:
        root = self._repo(project_id)
        args = ["diff", "--no-ext-diff", "--no-textconv", "--no-color"]
        if staged:
            args.append("--cached")
        if path:
            from ..workspace.safefs import normalize_rel

            args += ["--", normalize_rel(path)]
        return self._git(root, args)

    def is_protected(self, branch: str) -> bool:
        return any(fnmatch.fnmatch(branch, p) for p in self.settings.git_protected_branches)

    def _valid_branch(self, name: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9._/-]{1,200}", name) or name.startswith(("-", "/")) or ".." in name \
                or name.endswith((".lock", "/", ".")):
            raise GitError("invalid branch name")
        return name

    def create_branch(self, project_id: str, name: str, checkout: bool = True) -> dict[str, Any]:
        self._writable(project_id)
        root = self._repo(project_id)
        name = self._valid_branch(name)
        if checkout:
            self._git(root, ["switch", "-c", name])
        else:
            self._git(root, ["branch", "--", name])
        return self.status(project_id)

    def checkout(self, project_id: str, name: str) -> dict[str, Any]:
        self._writable(project_id)
        root = self._repo(project_id)
        name = self._valid_branch(name)
        st = self.status(project_id)
        if not st["clean"]:
            raise GitError("working tree has uncommitted changes; commit or discard them first", 409)
        try:
            self._git(root, ["switch", "--no-guess", name])
        finally:
            self.ws.changed(project_id)
        return self.status(project_id)

    def _there_or_known(self, root: str, path: str) -> bool:
        """The old name of a renamed file can be out of both the folder and the index; naming it to ``git add`` would be an error."""
        return os.path.lexists(os.path.join(root, path)) or bool(self._git(root, ["--literal-pathspecs", "ls-files", "-z", "--", path], check=False))

    def commit(self, project_id: str, message: str, *, paths: list[str] | None = None, author_name: str = "",
               author_email: str = "") -> dict[str, Any]:
        self._writable(project_id)
        root = self._repo(project_id)
        if not message.strip() or len(message) > 10000:
            raise GitError("commit message required (max 10000 chars)")
        from ..workspace.safefs import PathError, normalize_rel

        only: list[str] = []
        if paths is not None:
            if not paths:
                raise GitError("choose the files that belong to the commit")
            try:
                named = [normalize_rel(p, exact=True) for p in paths]
            except PathError as exc:
                raise GitError(str(exc)) from exc
            changed = self.status(project_id)["files"]
            own = {f["path"] for f in changed}  # a new file with the old name of a renamed one is a change of its own, and may not have been chosen
            named += [f["from"] for f in changed if f.get("from") and f["path"] in named and f["from"] not in own]
            # Names are names here and no patterns: "[ab].py" is one file. And what an earlier attempt has left staged does not come along.
            self._git(root, ["--literal-pathspecs", "add", "--", *[p for p in named if self._there_or_known(root, p)]])
            if not os.path.exists(os.path.join(root, ".git", "MERGE_HEAD")):  # a merge can only be committed as a whole
                only = ["--", *named]
        else:
            self._git(root, ["add", "-A"])
        name = author_name or "airag user"
        email = author_email or "airag@localhost.invalid"
        env = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": name,
               "GIT_COMMITTER_EMAIL": email}
        self._git(root, [*(["--literal-pathspecs"] if only else []), "commit", "-q", "--no-verify", "-m", message, *only], extra_env=env)
        return {"commit": self.log(project_id, 1)[0], "status": self.status(project_id)}

    def push(self, project_id: str, branch: str, *, confirm: bool, remote: str = "origin", allowed: Callable[[], bool] = lambda: False) -> dict[str, Any]:
        """``allowed``: whether the person may use the credential of the server, which is its owner's (``AuthService.may_push``). Asked at the start, and again when everything is
        ready to be sent: looking up names and reading the repository take time, and the permission can be withdrawn meanwhile."""
        def permitted() -> None:
            if not allowed():
                raise GitError(NO_PUSH + resources.here("user allow-push NAME"), 403)

        permitted()
        if not confirm:
            raise GitError("push requires explicit confirmation", 400)
        root = self._repo(project_id)
        branch = self._valid_branch(branch)
        if self.is_protected(branch):
            raise GitError(f"refusing to push to protected branch {branch!r}", 403)
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", remote):
            raise GitError("invalid remote name")
        fetch_url = self._git(root, ["remote", "get-url", "--", remote]).strip()
        # git pushes to remote.<name>.pushurl when it is set, so every push URL must pass the same policy.
        push_urls = [u.strip() for u in self._git(root, ["remote", "get-url", "--push", "--all", "--", remote])
                     .splitlines() if u.strip()] or [fetch_url]
        pins: list[str] = []
        for u in dict.fromkeys([fetch_url, *push_urls]):
            pins += [p for p in self.remote_pin(u) if p not in pins]
        url = push_urls[0]
        token = os.environ.get(self.settings.git_push_token_env, "")
        extra: dict[str, str] = {}
        askpass = None
        if url.startswith("https://"):
            if not token:
                raise GitError(f"no push credential configured ({self.settings.git_push_token_env})", 400)
            hosts = sorted({(urlparse(u).hostname or "").lower() for u in push_urls if u.startswith("https://")})
            fd, askpass = tempfile.mkstemp(prefix="airag-askpass-", dir=self._home)
            with os.fdopen(fd, "w") as fh:
                fh.write(askpass_script(hosts))
            os.chmod(askpass, 0o700)
            extra = {"GIT_ASKPASS": askpass, "AIRAG_PUSH_TOKEN": token}
        try:
            permitted()
            self._git(root, ["push", "--no-verify", "--", remote, f"refs/heads/{branch}:refs/heads/{branch}"],
                      timeout=300, extra_env=extra, extra_config=pins)
        finally:
            if askpass:
                os.unlink(askpass)
        return {"ok": True, "remote": remote, "branch": branch}

    def pr_draft(self, project_id: str, base: str, head: str) -> dict[str, Any]:
        """Prepare (not create) pull-request text from commits between base and head."""
        root = self._repo(project_id)
        self._valid_branch(base)
        self._valid_branch(head)
        out = self._git(root, ["log", "--format=- %s", f"{base}..{head}", "--"], check=False)
        stat = self._git(root, ["diff", "--no-ext-diff", "--no-textconv", "--stat", f"{base}...{head}", "--"],
                         check=False)
        return {"title": f"Changes from {head}", "body": f"## Commits\n\n{out}\n## Files\n\n```\n{stat}```\n",
                "note": "Draft only. Creating the pull request requires a separate, explicit user action."}
