"""How far the camera may move during a scan before whoever is scanning is asked.

At the end of a scan the first LED found is lit again. How far it has moved
is measured as a share of the picture's width, the same across resolutions.
"""

OFF = "Off"

# a new project's tolerance. The camera loop keeps its own fallback, the same
# number, for callers that don't say: the UI tells it the project's every scan.
NORMAL = 0.01

# how far, of the picture's width -> what the dropdown calls it
LEVELS = {
    0.005: "Strict",
    NORMAL: "Normal",
    0.02: "Loose",
    0.04: "Very loose",
}


def percent(share: float, places: int = 1) -> str:
    """0.023 as 2.3%, 0.01 as 1%; at most places after the point."""
    number = f"{share * 100:.{places}f}".rstrip("0").rstrip(".")
    return (number or "0") + "%"


def tolerance_label(tolerance: float) -> str:
    """Normal (1%); a tolerance that isn't one of the levels, just 3%."""
    name = LEVELS.get(tolerance)
    return f"{name} ({percent(tolerance)})" if name else percent(tolerance)


def label(check: bool, tolerance: float) -> str:
    """The dropdown entry for the project's setting."""
    return tolerance_label(tolerance) if check else OFF


def choices(tolerance: float) -> tuple:
    """What the dropdown offers: off and the levels, and a saved tolerance that
    is none of them, so a project file edited by hand still shows what it holds."""
    offered = [OFF] + [tolerance_label(level) for level in sorted(LEVELS)]
    if tolerance not in LEVELS:
        offered.append(tolerance_label(tolerance))
    return tuple(offered)


def tolerance_from(chosen: str):
    """The tolerance a dropdown entry stands for; None for off."""
    if chosen == OFF:
        return None
    for level in LEVELS:
        if tolerance_label(level) == chosen:
            return level
    # "3%", or "Normal (1%)": the number in it
    return float(chosen.rstrip(")").split("(")[-1].removesuffix("%")) / 100
