import base64
from pathlib import Path

import viser
from viser.theme import TitlebarButton, TitlebarImage, TitlebarConfig

from marimapper import palette

REPOSITORY = "https://github.com/TheMariday/marimapper/"

# donations, also listed in .github/FUNDING.yml
KOFI = "https://ko-fi.com/themariday"
GITHUB_SPONSORS = "https://github.com/sponsors/TheMariday"


# the theme's colour, which every button given no colour of its own takes
BRAND_COLOR = palette.BLUE_BUTTON

# the panel's text, and what it sits on: viser's dark theme, which is forced
PANEL_TEXT = (201, 201, 201)  # #c9c9c9
PANEL_BACKGROUND = (36, 36, 36)  # #242424


def luminance(rgb) -> float:
    """WCAG relative luminance: 0 for black, 1 for white."""

    def linear(channel):
        c = channel / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(channel) for channel in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def as_bright_as(rgb, target=PANEL_TEXT) -> tuple:
    """rgb's hue at target's brightness: mixed towards white if darker, black
    if brighter. On one background, the same brightness is the same contrast."""
    want = luminance(target)
    towards = (255, 255, 255) if luminance(rgb) < want else (0, 0, 0)

    def mixed(amount):
        return tuple(c + (t - c) * amount for c, t in zip(rgb, towards, strict=True))

    low, high = 0.0, 1.0
    for _ in range(40):
        middle = (low + high) / 2
        overshot = (luminance(mixed(middle)) > want) == (towards == (255, 255, 255))
        low, high = (low, middle) if overshot else (middle, high)
    return tuple(round(c) for c in mixed((low + high) / 2))


def hex_color(rgb) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


# the map's LED colours, for numbers in the panel: as easy to read as its text
RECONSTRUCTED_TEXT = hex_color(as_bright_as(palette.GREEN))
GAP_FILLED_TEXT = hex_color(as_bright_as(palette.BLUE))
MERGED_TEXT = GAP_FILLED_TEXT  # blue, as gap filled


def colored(text, color: str, tag: str = "strong") -> str:
    """Text in a colour, bold or (tag "em") italic, for markdown: viser passes
    the HTML through."""
    return f'<span style="color: {color}"><{tag}>{text}</{tag}></span>'


def colored_number(number: int, color: str) -> str:
    """A bold number in a colour."""
    return colored(number, color)


# a connect button says what pressing it will do; no colour while busy
CONNECT = palette.GREEN_BUTTON
DISCONNECT = palette.RED_BUTTON
CONNECTING = None

# Configure until it has been done once, then Reconfigure
CONFIGURE = palette.GREEN_BUTTON
RECONFIGURE = palette.BLUE_BUTTON


def connect_colour(connected: bool, busy: bool):
    return CONNECTING if busy else (DISCONNECT if connected else CONNECT)


# (off, turning on, on, turning off)
CONNECT_LABELS = ("Connect", "Connecting...", "Disconnect", "Disconnecting...")
SCAN_LABELS = ("Start Scan", "Starting...", "Stop Scan", "Stopping...")

# (off, on, busy): what pressing it will do, as the label says
CONNECT_ICONS = (viser.Icon.PLUG, viser.Icon.PLUG_X, viser.Icon.LOADER_2)
SCAN_ICONS = (viser.Icon.PLAYER_PLAY, viser.Icon.PLAYER_STOP, viser.Icon.LOADER_2)


def toggle_icon(on: bool, busy: bool, icons: tuple = CONNECT_ICONS):
    off, on_icon, busy_icon = icons
    return busy_icon if busy else (on_icon if on else off)


def toggle_label(on: bool, busy: bool, labels: tuple = CONNECT_LABELS) -> str:
    off, turning_on, on_label, turning_off = labels
    if busy:
        return turning_off if on else turning_on
    return on_label if on else off


def draw_toggle(
    button,
    on: bool,
    busy: bool,
    ready: bool,
    blocked: bool = False,
    labels: tuple = CONNECT_LABELS,
    icons: tuple = CONNECT_ICONS,
):
    """Connect for the camera and the backend, and Start Scan: one shape, so
    they stay alike. Green to turn on, red to turn off, grey while it does.

    ready: it can be turned on. blocked: not now, whatever it is.
    """
    button.label = toggle_label(on, busy, labels)
    button.color = connect_colour(on, busy)
    icon = toggle_icon(on, busy, icons)
    if button.icon != icon:  # setting it resends the svg
        button.icon = icon
    button.disabled = blocked or busy or not (ready or on)


# viser orders by this: below whatever settings are added above it
BELOW_EVERYTHING = 1e6


class Color:
    """Buttons and toasts, in palette's hues; and the scan strip's shades."""

    ERROR = palette.RED_BUTTON
    DEFAULT = palette.BLUE_BUTTON
    YES = palette.GREEN_BUTTON
    NO = palette.RED_BUTTON
    CONFIRM = YES

    SKIPPED = palette.STRIP_SKIPPED
    PENDING = palette.STRIP_PENDING
    MISSED = palette.STRIP_MISSED
    LIT = palette.STRIP_LIT
    FOUND = palette.STRIP_FOUND


# shipped with the package and sent inline, so it shows offline and can't go
# missing with an image host (the last one did)
LOGO_FILE = Path(__file__).parent.parent / "images" / "logo.png"


def logo_url() -> str:
    return "data:image/png;base64," + base64.b64encode(LOGO_FILE.read_bytes()).decode()


def populate_theme(gui):
    buttons = (
        TitlebarButton(
            text="Github",
            icon="GitHub",
            href=REPOSITORY,
        ),
        TitlebarButton(
            text="Donate",
            icon=None,
            href=KOFI,
        ),

        TitlebarButton(
            text="Sponsor",
            icon="GitHub",
            href=GITHUB_SPONSORS,
        ),
    )
    image = TitlebarImage(
        image_url_light=logo_url(),
        image_url_dark=logo_url(),
        image_alt="Marimapper logo",
        href=REPOSITORY,
    )

    gui.configure_theme(
        titlebar_content=TitlebarConfig(buttons=buttons, image=image),
        control_layout="floating",
        control_width="large",
        dark_mode=True,
        show_logo=True,
        show_share_button=True,
        brand_color=BRAND_COLOR,
    )
