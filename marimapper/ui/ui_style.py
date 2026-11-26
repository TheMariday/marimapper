from viser.theme import TitlebarButton, TitlebarImage, TitlebarConfig

REPOSITORY = "https://github.com/TheMariday/marimapper/"

# deliberate
HELP = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

# #034AA6, the blue from the logo
BRAND_COLOR = (3, 74, 166)


# a connect button says what pressing it will do; no colour while busy
CONNECT = "green"
DISCONNECT = "red"
CONNECTING = None


def connect_colour(connected: bool, busy: bool):
    return CONNECTING if busy else (DISCONNECT if connected else CONNECT)


def connect_label(connected: bool, busy: bool) -> str:
    if busy:
        return (
            "Disconnecting, please wait..."
            if connected
            else "Connecting, please wait..."
        )
    return "Disconnect" if connected else "Connect"


def draw_connect(button, connected: bool, busy: bool, ready: bool, scanning: bool):
    """The camera's and the backend's Connect: one shape, so they stay alike.

    ready: something is chosen to connect to.
    """
    button.label = connect_label(connected, busy)
    button.color = connect_colour(connected, busy)
    button.disabled = scanning or busy or not (ready or connected)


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
