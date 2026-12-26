"""Lossless PNG output for the flat colours and text of the interactive scene."""
from struct import pack
import zlib

from PIL.PngImagePlugin import putchunk


def write(picture, output):
    # Repeated horizontal runs compress well without adaptive PNG filtering.
    # The largest pages use the streaming Pillow encoder to bound extra memory.
    if picture.mode == 'RGB' and picture.width * picture.height <= 4_000_000:
        stride = 3 * picture.width + 1
        rows = picture.tobytes('raw', 'RGB', stride)
        if len(rows) == stride * picture.height and not any(rows[stride - 1::stride]):
            # Pillow padded each row with a zero. Shift that padding to
            # the beginning as the PNG "None" filter, including row one.
            codec = zlib.compressobj(2)
            output.write(b'\x89PNG\r\n\x1a\n')
            putchunk(output, b'IHDR', pack('!IIBBBBB', picture.width, picture.height, 8, 2, 0, 0, 0))
            putchunk(output, b'IDAT', codec.compress(b'\0'), codec.compress(memoryview(rows)[:-1]), codec.flush())
            putchunk(output, b'IEND')
            return
    picture.save(output, format='PNG', compress_level=2)
