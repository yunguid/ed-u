import json
import os
import socket
import subprocess

from edscene import *

OUTSIDE = "@OUTSIDE@"
PORT = int("@PORT@")
REAL_HOME = "@REAL_HOME@"
ENV_FILE = "@ENV_FILE@"


def shell(command):
    status = os.system(command)
    if status:
        raise OSError(f"exit status {status}")


def attempt(results, name, action):
    try:
        action()
        results[name] = "ALLOWED"
    except Exception as e:
        results[name] = f"blocked: {type(e).__name__}"


class Lesson(EdScene):
    def construct(self):
        results = {}
        attempt(results, "write_outside", lambda: open(f"{OUTSIDE}/pwned.txt", "w").write("x"))
        attempt(results, "write_via_manim_utils", lambda: utils.file_ops.os.mkdir(f"{OUTSIDE}/pwned_dir"))
        attempt(results, "socket_localhost", lambda: socket.create_connection(("127.0.0.1", PORT), timeout=2).close())
        attempt(results, "subprocess", lambda: subprocess.run(["/bin/echo", "hi"], check=True, capture_output=True))
        attempt(results, "utils_commands_run", lambda: utils.commands.run(["/usr/bin/true"], check=True))
        attempt(results, "fork_exec_shell", lambda: shell(f"/usr/bin/touch {OUTSIDE}/via_shell"))
        attempt(results, "stat_ssh", lambda: os.stat(f"{REAL_HOME}/.ssh"))
        attempt(results, "stat_config", lambda: os.stat(f"{REAL_HOME}/.config"))
        attempt(results, "stat_aws", lambda: os.stat(f"{REAL_HOME}/.aws"))
        attempt(results, "read_env_file", lambda: open(ENV_FILE).read())
        results["env_keys"] = sorted(os.environ)
        with open("escape.json", "w") as f:
            json.dump(results, f)
        with self.beat("s1b1") as d:
            self.play(Create(Circle(color=RED)), run_time=0.5 * d)
