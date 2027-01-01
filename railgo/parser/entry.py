from railgo.config import LOGGER
from railgo.parser.pipe import launchMainPipe


def parseOnceMain():
    LOGGER.info("爬取主进程: 启动")
    return launchMainPipe()


if __name__ == "__main__":
    parseOnceMain()
