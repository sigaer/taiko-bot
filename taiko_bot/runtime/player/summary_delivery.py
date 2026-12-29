"""Bound the official-QQ summary payload without changing the stored report."""
from io import BytesIO

from PIL import Image

# Delivery budget, not a statement of a QQ API limit. The actual report template
# produces ~5.5 MB RGBA PNGs that can send successfully but display as broken.
MAX_SUMMARY_DELIVERY_BYTES = 2 * 1024 * 1024


def prepare_summary_image(image: bytes, *, official: bool) -> bytes:
    if not official or len(image) <= MAX_SUMMARY_DELIVERY_BYTES:
        return image
    with Image.open(BytesIO(image)) as source:
        if source.mode == 'RGB':
            return encode_summary_jpeg(source)
        rgba = source.convert('RGBA')
        rgb = Image.new('RGB', source.size, 'white')
        rgb.paste(rgba, mask=rgba.getchannel('A'))
        return encode_summary_jpeg(rgb)


def encode_summary_jpeg(rgb: Image.Image) -> bytes:
    """Use the same full-resolution 4:4:4 quality ladder for fresh and cached reports."""
    for quality in (92, 88, 84, 80, 76, 72, 68, 64, 60):
        output = BytesIO()
        rgb.save(output, format='JPEG', quality=quality, optimize=True, subsampling=0)
        payload = output.getvalue()
        if len(payload) <= MAX_SUMMARY_DELIVERY_BYTES:
            return payload
    raise ValueError('Summary image exceeds the delivery budget')
