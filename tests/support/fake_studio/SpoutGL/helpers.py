"""Part of the SpoutGL stand-in (the real package has a helpers module too)."""


def isBufferEmpty(buffer):
    return not any(memoryview(buffer).cast("B"))
