import os
import time

from edscene import *


def sleeper(new_session):
    child = os.fork()
    if child == 0:
        if new_session:
            os.setsid()
        time.sleep(60)
        os._exit(0)
    return child


class Lesson(EdScene):
    def construct(self):
        children = [sleeper(False), sleeper(True)]
        with open("pids.txt", "w") as f:
            f.write(" ".join(str(p) for p in [os.getpid(), *children]))
        while True:
            pass
