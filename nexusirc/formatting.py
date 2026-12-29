"""Render IRC formatting as escaped Qt rich text."""
import colorsys
from functools import lru_cache
from html import escape
import re

# 00–15 match the TLS Script theme. 16–98 use the extended IRC palette.
PALETTE = tuple("#" + color for color in """
ffffff 0d0000 00007f 009300 ff0000 7f0000 9c009c fc7f00
ffff00 00fc00 009393 00ffff 0000fc ff00ff 7f7f7f d2d2d2
470000 472100 474700 324700 004700 00472c 004747 002747 000047 2e0047 470047 47002a
740000 743a00 747400 517400 007400 007449 007474 004074 000074 4b0074 740074 740045
b50000 b56300 b5b500 7db500 00b500 00b571 00b5b5 0063b5 0000b5 7500b5 b500b5 b5006b
ff0000 ff8c00 ffff00 b2ff00 00ff00 00ffa0 00ffff 008cff 0000ff a500ff ff00ff ff0098
ff5959 ffb459 ffff71 cfff60 6fff6f 65ffc9 6dffff 59b4ff 5959ff c459ff ff66ff ff59bc
ff9c9c ffd39c ffff9c e2ff9c 9cff9c 9cffdb 9cffff 9cd3ff 9c9cff dc9cff ff9cff ff94d3
000000 131313 282828 363636 4d4d4d 656565 818181 9f9f9f bcbcbc e2e2e2 ffffff
""".split())
TOKEN = re.compile(r"\x03(?:[0-9]{1,2}(?:,[0-9]{1,2})?)?|\x04(?:[0-9a-fA-F]{6}(?:,[0-9a-fA-F]{6})?)?|[\x00-\x1f\x7f]")
STYLES = {
    "\x02": "font-weight:bold", "\x1d": "font-style:italic",
    "\x1f": "text-decoration:underline", "\x1e": "text-decoration:line-through",
    "\x11": "font-family:monospace",
}

def _rgb(color):
    return tuple(component / 255 for component in bytes.fromhex(color[1:]))


@lru_cache(maxsize=2048)
def _luminance(color):
    def linear(c):
        return c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
    r, g, b = map(linear, _rgb(color))
    return .2126 * r + .7152 * g + .0722 * b


def contrast(first, second):
    low, high = sorted((_luminance(first), _luminance(second)))
    return (high + .05) / (low + .05)


@lru_cache(maxsize=2048)
def readable_color(foreground, background):
    """Keep the IRC hue and find a lightness meeting WCAG's normal text contrast."""
    if contrast(foreground, background) >= 4.5:
        return foreground
    hue, start, saturation = colorsys.rgb_to_hls(*_rgb(foreground))
    white, black = "#ffffff", "#000000"
    lighten = contrast(white, background) > contrast(black, background)
    best = white if lighten else black
    end = 1.0 if lighten else 0.0
    # Give corrected colors extra headroom for small, antialiased chat text.
    target = 6.0 if contrast(best, background) >= 6.0 else 4.5
    for _ in range(10):
        middle = (start + end) / 2
        rgb = colorsys.hls_to_rgb(hue, middle, saturation)
        candidate = "#" + bytes(round(v * 255) for v in rgb).hex()
        if contrast(candidate, background) >= target:
            end, best = middle, candidate
        else:
            start = middle
    return best


def active_codes(text):
    """Return the active style toggles and palette indices for the input cursor."""
    styles = set()
    fg = bg = 99
    for token in TOKEN.findall(text):
        if token in STYLES or token == "\x16":
            styles.symmetric_difference_update({token})
        elif token in ("\x0f", "\x03", "\x04"):
            if token == "\x0f":
                styles.clear()
            fg = bg = 99
        elif token.startswith("\x03"):
            front, comma, back = token[1:].partition(",")
            fg = int(front)
            if comma:
                bg = int(back)
    return "".join(sorted(styles)), fg, bg


def render(text, *, foreground="#dce4f0", background="#101520", links=()):
    """Render IRC styles and optional web links indexed by visible characters."""
    out = []
    current = set()
    fg = bg = ""
    pos = 0
    visible = 0
    ranges = iter(links)
    link = next(ranges, None)

    def write(value, href):
        styles = [style for code, style in STYLES.items() if code in current]
        if fg or bg or href:
            default = "#75baff" if href else foreground
            styles.append("color:" + readable_color(fg or default, bg or background))
        if bg:
            styles.append("background-color:" + bg)
        safe = escape(value)
        if styles:
            safe = f'<span style="{";".join(styles)}">{safe}</span>'
        if href:
            title = "Abrir canal" if href.startswith("channel:") else "Link externo"
            safe = f'<a href="{escape(href)}" title="{title}" style="text-decoration:underline">{safe}</a>'
        out.append(safe)

    def segment(value):
        nonlocal visible, link
        # A style change may split the visible URL, but each part has the same destination.
        end = visible + len(value)
        index = 0
        while visible < end:
            finish, href = end, None
            if link:
                start, stop, target = link
                if visible < start:
                    finish = min(start, end)
                else:
                    finish, href = min(stop, end), target
                    if finish == stop:
                        link = next(ranges, None)
            length = finish - visible
            write(value[index:index + length], href)
            visible = finish
            index += length

    for match in TOKEN.finditer(text):
        segment(text[pos:match.start()])
        pos = match.end()
        token = match.group()
        if token in STYLES:
            current.symmetric_difference_update({token})
        elif token == "\x16":
            fg, bg = bg or background, fg or foreground
        elif token in ("\x0f", "\x03", "\x04"):
            if token == "\x0f":
                current.clear()
            fg = bg = ""
        elif token.startswith(("\x03", "\x04")):
            def color(arg):
                if token[0] == "\x04":
                    return "#" + arg
                return PALETTE[int(arg)] if int(arg) < 99 else ""
            front, comma, back = token[1:].partition(",")
            fg = color(front)
            if comma:
                bg = color(back)
    segment(text[pos:])
    return "".join(out)
