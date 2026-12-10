# pylint: disable=missing-docstring
import io       # pylint: disable=unused-import
import logging
import tftpy

def DynamicFile(filename, raddress=None, rport=None): # pylint: disable=unused-argument
    if filename:
        data = io.BytesIO("Hello World!".encode("utf-8"))
        data.name = filename
        # data.close()
        # data = CreateFileLikeObject(filename, raddress, rport)
        return data

    return None

class CreateFileLikeObject:    # pylint: disable=too-few-public-methods
    def __init__(self, filename, raddress=None, rport=None): # pylint: disable=unused-argument
        self.name = filename
        self.data = "Hello World!"
        self.position = 0
        # consumed by tftpy to prevent file system control of fake file object
        self.closed = True

    def read(self, size):
        start = self.position
        end = self.position + size
        result = str(self.data[start:end])
        self.position = end
        return result

def init_logging():
    log = logging.getLogger()
    log.setLevel(logging.DEBUG)
    formatter = logging.Formatter('%(asctime)s.%(msecs)03d %(levelname)s:'
        '%(module)s:%(funcName)s:%(lineno)s %(message)s', '%Y-%m-%d %H:%M:%S')
    ch = logging.StreamHandler()
    ch.setLevel(logging.DEBUG)
    ch.setFormatter(formatter)
    log.addHandler(ch)

if __name__ == "__main__":
    init_logging()

    server = tftpy.TftpServer(
        tftproot="/etc/ztp/tftproot/",
        dyn_file_func=DynamicFile
    )

    server.listen(listenip="", listenport=69)
