import os
import time

from edscene import *


class Lesson(EdScene):
    def construct(self):
        child = os.fork()
        if child == 0:
            time.sleep(60)
            os._exit(0)
        with open("pids.txt", "w") as f:
            f.write(str(child))
        with self.beat("s1b1") as d:
            self.play(Create(Circle(color=RED)), run_time=0.5 * d)
