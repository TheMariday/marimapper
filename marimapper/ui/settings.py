"""A setting a backend or camera needs to be told, and the widget that asks for it."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Setting:
    """One thing to be told. The default decides the widget; choices make it a
    dropdown, or a slider if they are a range."""

    name: str
    label: str
    default: object = ""
    hint: str = ""
    choices: tuple | range = ()


def kind_of(setting: Setting) -> type:
    if isinstance(setting.default, bool):
        return bool
    if isinstance(setting.default, int):
        return int
    return str


def starting_value(setting: Setting, saved: dict):
    """What was saved for this setting, if it is still the right kind."""
    value = saved.get(setting.name)
    if setting.choices:
        # a default that isn't a choice would stop the widget being built
        default = setting.default
        if default not in setting.choices:
            default = setting.choices[0]
        # True == 1, and so would be found in a range
        fits = type(value) is type(default) and value in setting.choices
        return value if fits else default
    kind = kind_of(setting)
    # bool is an int, and a checkbox's True is not a port number
    if isinstance(value, kind) and (kind is bool or not isinstance(value, bool)):
        return value
    return setting.default if kind is not str else str(setting.default)


def widget_for(gui, setting: Setting, saved: dict = None):
    value = starting_value(setting, saved or {})
    kind = kind_of(setting)
    if setting.choices and isinstance(setting.choices, range):
        return gui.add_slider(
            setting.label,
            min=setting.choices[0],
            max=setting.choices[-1],
            step=setting.choices.step,
            initial_value=value,
            hint=setting.hint,
        )
    if setting.choices:
        return gui.add_dropdown(
            setting.label, setting.choices, initial_value=value, hint=setting.hint
        )
    if kind is bool:
        return gui.add_checkbox(setting.label, value, hint=setting.hint)
    if kind is int:
        return gui.add_number(setting.label, value, hint=setting.hint)
    return gui.add_text(setting.label, value, hint=setting.hint)
