"""Local host preferences and management of the installed game integration."""
from dataclasses import asdict, dataclass, replace
import json
import tkinter as tk
from tkinter import messagebox

from conquest_menu import ACCENT, DIM, EDGE, GOLD, INK, PANEL
import native_runtime
from slots import atomic_json


@dataclass(frozen=True)
class Automation:
    auto_load: bool = True
    auto_map: bool = True
    auto_invite: bool = True

    @classmethod
    def read(cls, out):
        try:
            values = json.loads((out / 'settings.json').read_text(encoding='utf8'))
        except FileNotFoundError:
            return cls()
        except (OSError, ValueError):
            return cls(False, False, False)
        if not isinstance(values, dict):
            return cls(False, False, False)
        # Previous builds always invited friends. Preserve that behavior only
        # for a valid legacy file, never for a damaged or partial preference.
        legacy = all(isinstance(values.get(key), bool) for key in ('auto_load', 'auto_map'))
        return cls(values.get('auto_load') is True, values.get('auto_map') is True,
                   values.get('auto_invite', legacy) is True)

    def change(self, out, field, enabled):
        choice = replace(self, **{field: enabled})
        atomic_json(out / 'settings.json', asdict(choice))
        return choice


def in_session(app):
    return bool(app.net.connected or app.connecting or app.invite or app.waiting
                or app.round_id or app.preparing or app.planner)


def change_installation(app, out, root, install):
    if app.sandbox or in_session(app):
        raise ValueError('Leave the lobby and close GoH first.')
    if not root:
        raise ValueError('Could not locate GoH in your Steam libraries.')
    if not install and not messagebox.askyesno(
            'Uninstall game integration?',
            'Remove the Joint Command DLL and local companion from GoH?\n\n'
            'Your campaigns, armies and settings will stay on this PC. '
            'Automatic installation will stay off until you choose Reinstall.',
            parent=app, default=messagebox.NO):
        return
    action = native_runtime.reinstall if install else native_runtime.uninstall
    app.settings_notice = action(root, out)
    app.setup_notice = ''
    app.native_enabled = install and native_runtime.available(root)
    app.render()


def draw(app, root, out):
    u = app.u
    def group(title):
        app.label(root, title, 20, ACCENT, True, pady=(0, u(6)))
        box = app.frame(root, PANEL, pad=11, fill='x', pady=(0, u(10)))
        box.configure(highlightthickness=1, highlightbackground=EDGE)
        return box

    def toggle(key, title, detail):
        if options.winfo_children():
            app.frame(options, EDGE, fill='x', pady=u(8)).configure(height=1)
        row = app.frame(options, fill='x')
        active = getattr(app.automation, key)
        def select(value):
            app.automation = app.automation.change(out, key, value)
            app.settings_notice = ''
            app.render()
        choices = app.frame(row, side='right')
        for value, label in ((True, 'On'), (False, 'Off')):
            button = app.button(choices, label, lambda v=value: select(v), active == value)
            button.configure(width=3, padx=u(7), fg=GOLD if active == value else DIM)
        text = app.frame(row, side='left', fill='x', expand=True)
        app.label(text, title, 17, INK, True)
        app.label(text, detail, 14, DIM, wrap=405, pady=(u(3), 0))

    options = group('HOST AUTOMATION')
    toggle('auto_load', 'Load campaign save', 'Load the prepared save with Open GOH.')
    toggle('auto_map', 'Map selection and lobby', 'Open the lobby after you confirm a map.')
    toggle('auto_invite', 'Auto Steam invites', 'Invite your party when the lobby opens.')
    if app.transfer.active:
        app.label(options, 'Changes apply next time you click Open GOH.', 14, GOLD, pady=(u(8), 0))

    box = group('GAME INTEGRATION')
    if app.sandbox:
        app.label(box, 'Installation is unavailable in the sandbox.', 15, DIM)
    else:
        disabled = native_runtime.disabled(out)
        installed = app.native_enabled and not disabled
        status = 'Uninstalled' if disabled else 'Installed' if installed else 'Runtime unavailable'
        if not in_session(app):
            app.button(box, 'Reinstall' if disabled else 'Uninstall',
                       lambda: change_installation(app, out, app.art_root, disabled), side='right')
        text = app.frame(box, side='left', fill='x', expand=True)
        app.label(text, status, 17, INK, True)
        detail = ('Leave the lobby to change the installation.' if in_session(app) else
                  'Reinstall to restore automatic loading and squad transfers.' if disabled else
                  'Remove the DLL and local companion. Your saves and armies stay on this PC.')
        app.label(text, detail, 14, DIM, wrap=405, pady=(u(3), 0))
    notice = app.error or app.settings_notice or app.setup_notice
    if notice:
        app.label(root, notice, 14, GOLD, wrap=570)
