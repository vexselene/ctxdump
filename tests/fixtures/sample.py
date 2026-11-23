"""Sample module used to exercise ctxdump."""

import os
from dataclasses import dataclass

MAX_RETRIES = 3


@dataclass
class Config:
    """Runtime configuration."""

    name: str
    retries: int = MAX_RETRIES

    def describe(self) -> str:
        """Return a one-line summary."""
        parts = [self.name]
        parts.append(str(self.retries))
        text = " ".join(parts)
        return text

    def _validate(self) -> bool:
        if not self.name:
            return False
        return self.retries > 0

    @property
    def label(self):
        return self.name.upper()


def load(path: str, retries: int = 3) -> str:
    """Read a file, retrying on failure."""
    attempt = 0
    while attempt < retries:
        try:
            with open(path) as handle:
                return handle.read()
        except OSError:
            attempt += 1
    raise RuntimeError(path)


# Internal helper, not part of the API.
@staticmethod
def _helper(x):
    y = x + 1
    z = y * 2
    w = z - 1
    return w * 3


def tiny(x): return x + 1


class _Hidden:
    def run(self):
        return 1