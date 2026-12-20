from railgo.config import *
from railgo.parser.pipe import *

def parseOnceMain():
    LOGGER.info("爬取主进程: 启动")
    resetWorks()
    launchMainPipe()

if __name__ == "__main__":
    parseOnceMain()
