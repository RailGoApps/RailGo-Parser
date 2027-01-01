import sys

from railgo.config import LOGGER
from railgo.parser.entry import parseOnceMain
from railgo.parser.errors import BatchAbortedError


def main():
    try:
        parseOnceMain()
    except BatchAbortedError as exc:
        LOGGER.error("本批未发布: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
