import functools
import os

from . import config


@functools.cache
def load(name):
    with open(os.path.join(config.PROMPT_DIR, f"{name}.txt"), encoding="utf-8") as f:
        return f.read()
