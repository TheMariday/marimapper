"""Every colour that says something, in one place, so they all say it alike.

Red, green and yellow are the brand colours; blue and the greys are our own.

LEDs, in the 3D view and as dots on a camera's image plane:
    green   reconstructed
    blue    interpolated (gap filled)
    yellow  seen by one camera alone, not reconstructed
    red     seen by more than one camera, but still not reconstructed; or
            merged: placed twice, from cameras that disagreed

Cameras:
    grey    turned off
    yellow  not placed, and too little overlap with the others to be
    red     not placed, though it overlaps the others enough
    white   placed in the map
    bold    the scan running now, in whichever of those it is

The scan strip:
    grey        not reached yet
    mid grey    reached, not found
    white       lit right now, never dimmed; marked the same in the Capture tab
    green       found
"""

GREEN = (13, 129, 66)  # #0D8142
BLUE = (70, 150, 255)
YELLOW = (242, 231, 30)  # #F2E71E
RED = (209, 43, 47)  # #D12B2F
GREY = (110, 110, 110)
WHITE = (240, 240, 240)
# the LED lit right now: its stripe, and its mark in the Capture tab
LIT = (250, 250, 250)

# the brand's red and green are dark enough already for white button text
GREEN_BUTTON = GREEN
RED_BUTTON = RED
# #034AA6, the blue from the logo: viser's theme colour too, so a button
# given no colour is the same blue as one given this
BLUE_BUTTON = (3, 74, 166)

# cameras, in the 3D view and on their rows in the Scans tab
CAMERA_PLACED = WHITE
CAMERA_UNPLACEABLE = RED  # overlaps the others enough, still not placed
CAMERA_POOR_OVERLAP = YELLOW  # too little overlap to be placed
CAMERA_DISABLED = GREY  # turned off in the Scans tab

# LEDs another camera must also have seen before this one counts as overlapping
GOOD_OVERLAP = 20

# the frustum's lines, in world units: thicker for the scan running now
CAMERA_LINE = 0.02
ACTIVE_CAMERA_LINE = 0.07

# the scan strip; each stays apart from the next once every other one is dimmed
STRIP_SKIPPED = (45, 45, 45)  # inside the span, but nobody asked for it
STRIP_PENDING = (100, 100, 100)  # asked for, not reached yet
STRIP_MISSED = (140, 140, 140)  # reached, not found
STRIP_LIT = LIT
STRIP_FOUND = GREEN

# where each MVR fixture's beam points, in the View folder's MVR fixtures
MVR_BEAM = (255, 170, 60)
