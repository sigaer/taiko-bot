"""What the player is wearing, and the brand colours recalculated for the equipped palette."""
from colorsys import hls_to_rgb, rgb_to_hls
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True, slots=True)
class ThemeDisplay:
    """Catalog ids per slot; an empty slot is the original look."""
    palette: str = ''
    background: str = ''
    frame: str = ''
    expression: str = ''
    outfit: str = ''


# hue and saturation factor of the dark brand tones, then of the light ones.
PALETTES = {
    'gift_palette_mint': (155, 1.35, 150, 2.4), 'gift_palette_dusk': (268, .72, 278, 2.0),
    'palette_indigo': (218, 1.05, 214, 2.2), 'palette_grape': (292, .78, 300, 1.7),
    'palette_tea': (26, .95, 36, 2.2), 'palette_rose': (345, .95, 345, 2.0),
    'winter_palette': (204, 1.25, 202, 2.6), 'spring_palette': (330, .82, 340, 2.8),
    'summer_palette': (232, .98, 40, 2.4), 'autumn_palette': (14, 1.0, 28, 2.6),
    'star_palette': (256, 1.0, 248, 2.2),
}


def rgb(value):
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))


def luminance(value):
    channels = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
                for c in (v / 255 for v in (rgb(value) if isinstance(value, str) else value))]
    return .2126 * channels[0] + .7152 * channels[1] + .0722 * channels[2]


def contrast(a, b):
    low, high = sorted((luminance(a), luminance(b)))
    return (high + .05) / (low + .05)


@lru_cache(maxsize=1024)
def tint(palette, value):
    """A brand green in the palette's hue at the same luminance, so every page keeps its text contrast.

    Star-sand gold, bond coral, white and any other hue carry meaning and stay as they are.
    """
    if palette not in PALETTES or not isinstance(value, str):
        return value
    h, l, s = rgb_to_hls(*(v / 255 for v in rgb(value)))
    if s < .02 or not 135 <= h * 360 <= 190:
        return value
    target = luminance(value)
    dark_hue, dark, light_hue, light = PALETTES[palette]
    hue, strength = (light_hue, light) if target > .3 else (dark_hue, dark)
    low, high = 0.0, 1.0
    for _ in range(18):
        middle = (low + high) / 2
        found = tuple(round(v * 255) for v in hls_to_rgb(hue / 360, middle, min(1, s * strength)))
        low, high = (middle, high) if luminance(found) < target else (low, middle)
    return '#%02X%02X%02X' % found
