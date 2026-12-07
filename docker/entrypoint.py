"""Container entrypoint: seed the config folder as root, then drop to the fanoos user and run the command.

Pure Python on purpose: the slim base image may not ship setpriv/gosu.
"""

import os
import pwd
import shutil
import sys
from pathlib import Path

CONFIG = Path(os.environ.get("FANOOS_CONFIG_DIR", "/app/config"))
DATA = Path(os.environ.get("FANOOS_DATA_DIR", "/app/data"))
DEFAULTS = Path(os.environ.get("FANOOS_DEFAULTS_DIR", "/app/defaults"))
USER = os.environ.get("FANOOS_USER", "fanoos")


def seed() -> None:
    try:
        CONFIG.mkdir(parents=True, exist_ok=True)
        example = DEFAULTS / "watchlist.example.yaml"
        target = CONFIG / "watchlist.yaml"
        if not target.exists():
            shutil.copyfile(example, target)
            print(f"fanoos: created {target} from the example; edit it to set your assets", flush=True)
        if not (CONFIG / "watchlist.example.yaml").exists():
            shutil.copyfile(example, CONFIG / "watchlist.example.yaml")
        for f in CONFIG.glob("*.yaml"):
            f.chmod(f.stat().st_mode | 0o444)
    except OSError as exc:  # read-only mount etc.: run with whatever is there
        print(f"fanoos: could not seed {CONFIG}: {exc}", flush=True)


def own_data_dir() -> None:
    """The SQLite file lives here and must be writable by the fanoos user."""
    try:
        pw = pwd.getpwnam(USER)
        DATA.mkdir(parents=True, exist_ok=True)
        for p in [DATA, *DATA.iterdir()]:
            os.chown(p, pw.pw_uid, pw.pw_gid)
    except (KeyError, OSError) as exc:
        print(f"fanoos: could not prepare {DATA}: {exc}", flush=True)


def drop_privileges() -> None:
    if os.getuid() != 0:
        return
    try:
        pw = pwd.getpwnam(USER)
    except KeyError:
        print(f"fanoos: user {USER} not found, running as root", flush=True)
        return
    os.setgroups([])
    os.setgid(pw.pw_gid)
    os.setuid(pw.pw_uid)
    os.environ["HOME"] = pw.pw_dir or "/tmp"


def main() -> None:
    args = sys.argv[1:]
    if not args:
        sys.exit("fanoos: no command given")
    if os.getuid() == 0:
        seed()
        own_data_dir()
    drop_privileges()
    os.execvp(args[0], args)


if __name__ == "__main__":
    main()
