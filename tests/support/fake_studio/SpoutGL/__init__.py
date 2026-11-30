"""A stand-in for SpoutGL (the Spout2 wrapper), used ONLY by the tests: one pretend sender called
"VTubeStudioSpout", 64x36 pixels, see-through except a half-transparent red square in the middle
(premultiplied, the way VTube Studio sends it). Strict like the real thing: receiving into a buffer of
the wrong size is refused, because the real one would write past its end."""
from . import enums, helpers                    # noqa: F401

__version__ = "0.0-test"
WIDTH, HEIGHT = 64, 36
SENDERS = {"VTubeStudioSpout"}


def picture(fmt):
    data = bytearray(WIDTH * HEIGHT * 4)
    for y in range(12, 24):
        for x in range(24, 40):
            i = (y * WIDTH + x) * 4
            red = (0, 0, 128, 128) if fmt == enums.GL_BGRA_EXT else (128, 0, 0, 128)
            data[i:i + 4] = bytes(red)
    return bytes(data)


class SpoutReceiver:
    def __init__(self):
        self.name, self.connected, self.updated, self.released = "", False, False, False

    def setReceiverName(self, name):
        self.name = str(name)

    def receiveImage(self, buffer, fmt, invert, host_fbo):
        if self.name not in SENDERS:
            return False
        if not self.connected:
            self.connected = self.updated = True         # the first call only learns the size
            return True
        if buffer is None:
            return False
        view = memoryview(buffer).cast("B")
        if len(view) != WIDTH * HEIGHT * 4:
            raise ValueError("buffer is the wrong size for the sender")
        view[:] = picture(fmt)
        return True

    def isUpdated(self):
        updated, self.updated = self.updated, False
        return updated

    def getSenderWidth(self):
        return WIDTH if self.connected else 0

    def getSenderHeight(self):
        return HEIGHT if self.connected else 0

    def releaseReceiver(self):
        self.released = True

    def waitFrameSync(self, name, ms):
        return True
