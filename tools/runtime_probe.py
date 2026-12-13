"""Report a usable interpreter; imported dependencies do not attach to a game."""
import struct
import sys
import numpy
import frida

if struct.calcsize('P') != 8:
    raise RuntimeError('native inspection requires 64-bit Python')
print(sys.executable)
