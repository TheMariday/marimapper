from viser.theme import TitlebarButton, TitlebarImage, TitlebarConfig

from marimapper.led import Colors

REPOSITORY = "https://github.com/TheMariday/marimapper/"

# deliberate
HELP = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

# #034AA6, the blue from the logo
BRAND_COLOR = (3, 74, 166)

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
        return tuple(c + (t - c) * amount for c, t in zip(rgb, towards))

    low, high = 0.0, 1.0
    for _ in range(40):
        middle = (low + high) / 2
        overshot = (luminance(mixed(middle)) > want) == (towards == (255, 255, 255))
        low, high = (low, middle) if overshot else (middle, high)
    return tuple(round(c) for c in mixed((low + high) / 2))


def hex_color(rgb) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


# the map's LED colours, for numbers in the panel: as easy to read as its text
RECONSTRUCTED_TEXT = hex_color(as_bright_as(Colors.GREEN))
GAP_FILLED_TEXT = hex_color(as_bright_as(Colors.AQUA))
MERGED_TEXT = hex_color(as_bright_as(Colors.MAGENTA))


def colored(text, color: str, tag: str = "strong") -> str:
    """Text in a colour, bold or (tag "em") italic, for markdown: viser passes
    the HTML through."""
    return f'<span style="color: {color}"><{tag}>{text}</{tag}></span>'


def colored_number(number: int, color: str) -> str:
    """A bold number in a colour."""
    return colored(number, color)


# a connect button says what pressing it will do; no colour while busy
CONNECT = "green"
DISCONNECT = "red"
CONNECTING = None


def connect_colour(connected: bool, busy: bool):
    return CONNECTING if busy else (DISCONNECT if connected else CONNECT)


# (off, turning on, on, turning off)
CONNECT_LABELS = ("Connect", "Connecting...", "Disconnect", "Disconnecting...")
SCAN_LABELS = ("Start Scan", "Starting...", "Stop Scan", "Stopping...")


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
):
    """Connect for the camera and the backend, and Start Scan: one shape, so
    they stay alike. Green to turn on, red to turn off, grey while it does.

    ready: it can be turned on. blocked: not now, whatever it is.
    """
    button.label = toggle_label(on, busy, labels)
    button.color = connect_colour(on, busy)
    button.disabled = blocked or busy or not (ready or on)


# viser orders by this: below whatever settings are added above it
BELOW_EVERYTHING = 1e6


class Color:
    WARNING = (255, 128, 128)
    ERROR = (255, 0, 0)
    DEFAULT = (0, 0, 128)
    YES = (0, 255, 0)
    PENDING = (128, 128, 128)  # asked for, not reached yet
    SKIPPED = (56, 56, 56)  # inside the span, but nobody asked for it
    NO = (255, 0, 0)
    CONFIRM = YES


def populate_theme(gui):
    buttons = (
        TitlebarButton(
            text="Help",
            icon="Description",
            href=HELP,
        ),
        TitlebarButton(
            text="Github",
            icon="GitHub",
            href=REPOSITORY,
        ),
    )
    image = TitlebarImage(
        image_url_light="https://gcdnb.pbrd.co/images/egyusIRKgbWg.png?o=1",
        image_url_dark="https://gcdnb.pbrd.co/images/egyusIRKgbWg.png?o=1",
        image_alt="marimapper Logo",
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
