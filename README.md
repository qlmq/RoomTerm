# RoomTerm

English | [日本語](docs/README.ja.md)

A terminal for Windows whose panes you can dock and arrange freely (an early prototype).

![RoomTerm with an editor, a test run and a Git log in docked panes](docs/images/screenshot.png)

## Requirements

- Windows 11 on an x64 PC. Other versions of Windows have not been tried. ARM PCs are not supported, since the terminal library included is for x64 only
- A recent version of [uv](https://docs.astral.sh/uv/getting-started/installation/), which takes care of Python 3.15 and the libraries

## Getting started

```powershell
git clone https://github.com/qlmq/RoomTerm.git
cd RoomTerm
uv run roomterm
```

Without Git, choose "Download ZIP" under "Code" on GitHub, extract it, and run the last command in its folder.

The first start takes a while, since the libraries have to be downloaded.

After that, double-click `make-shortcut.bat` to create a shortcut in this folder that starts RoomTerm without a console window. It asks whether to create one on the desktop and in the Start menu too. Run it again after moving the folder or recreating `.venv`.

To open folders from Explorer, turn on "Open in RoomTerm" on the "General" page of the settings, which adds it to their right-click menu. In Windows 11, it is under "Show more options". Turn it on again after moving the folder of RoomTerm. `explorer-menu.bat` adds and removes it too, without starting RoomTerm.

Starting RoomTerm while it is running opens a new window. Otherwise, all windows of the last time are restored.

To update, quit RoomTerm, run `git pull`, and start it once with `uv run roomterm`, which updates the libraries too. If you downloaded the ZIP, extract the new one and move your `data/` folder, which has the settings and layouts, into it.

To remove RoomTerm, delete its folder and the shortcuts. If you added it to the menu of Explorer, remove it there first in the settings or with `explorer-menu.bat`. That entry in the registry is the only thing RoomTerm stores anywhere else.

## Usage

| Action | Default keys |
|---|---|
| New tab | Ctrl+Shift+T, or double-click the free part of a tab bar |
| Split right | Ctrl+Shift+D |
| Split down | Ctrl+Shift+E |
| Close pane (ends its shell) | Ctrl+Shift+W, or middle-click its tab |
| Reopen closed tab | Middle-click the free part of a tab bar |
| Show or hide the tab list | Ctrl+Shift+L |
| Larger or smaller text in the pane | Ctrl++ or Ctrl+-, or Ctrl+mouse wheel |
| Text size as in the settings | Ctrl+0 |
| Settings | Ctrl+, |
| Copy | Ctrl+C with a selection, or right-click |
| Paste | Ctrl+V, or right-click without a selection |

All keys except those for copying and pasting can be changed on the "Shortcuts" page of the settings. There you can also assign keys to the other commands of the menus, such as reopening a closed tab, renaming a tab, opening a new window or restarting, which have none by default. Programs in the terminal no longer get the keys you assign.

### Text size

The keys change the size of the text in the current pane only, and Ctrl+mouse wheel in the pane under the mouse pointer, as in Windows Terminal. The key with the + works without Shift too. The pane keeps its size for the next start and in sessions, whatever the settings say, until you press Ctrl+0. New panes have the size from the settings.

Programs that use the mouse themselves get the wheel. Hold Shift as well to change the size there.

### Selecting and pasting

Double-click to select a word, triple-click for a line, and hold Alt while dragging for a rectangle. In programs that use the mouse themselves, such as Vim, hold Shift to select text.

Copied files, including new screenshots of the Snipping Tool, are pasted as their paths. Files dropped on a terminal are too, except in administrator windows, where Windows does not allow it.

An image that is not a file, such as one copied in a browser, is saved in `data/pasted-images/` and pasted as the path of that file. RoomTerm deletes these images after a week.

### Tabs and windows

Middle-click the free part of a tab bar to reopen the tab closed last, and again for the ones before, up to 20 for each window. A reopened tab has its name, shell and folder, but the shell is started anew. In a window without panes, double-click and middle-click work anywhere.

What a double-click and a middle-click do, on a tab and on the free part of a tab bar, can be changed on the "Mouse" page of the settings.

Drag a tab to move it, to group it with other tabs, or to detach it. The tab's context menu can detach it as well.

To rename a tab, double-click it or choose "Rename tab..." from its context menu. Leave the name empty to go back to the automatic one. Names are kept for the next start and in sessions.

Click the icon at the top left for a menu of the window and RoomTerm itself. "Rename window..." gives the window a name, which the taskbar shows so that you can tell your windows apart. It is kept like the names of tabs.

The menu also restarts or quits RoomTerm. Both apply to all windows. The window's close button closes only that window.

On the "General" page of the settings, you can have RoomTerm ask before restarting, quitting or closing a window. For windows, you can limit this to those with more than one pane, and extend it to detached windows. Closing the last window also counts as quitting. Windows without panes close without this question.

To move a tab to another window, choose "Move to another window" from its context menu and then the window, or a new one. The shell goes on running, with everything in it. A window left without panes closes. Dragging works only within a window.

### Tab position

The "Appearance" page of the settings has whether tabs are above the terminal, below it or hidden. Single panes can differ: choose "Tab position" from the context menu of the tab, of the free part of its tab bar, or of the pane in the tab list. "Tab position..." in the menu of the icon at the top left does the same for the current pane, which also helps when nothing else is shown to click on.

- Panes set to "Same as in the settings", as all are at first, follow the settings when these change.
- Tabs that are grouped share one position. A pane you add to a group takes over that of the group, and one you take out keeps it.
- The positions are kept for the next start and in sessions.

A pane that is alone in a detached window has no tab, whatever you choose.

### Tab list

The tab list shows all panes of a window, one below the other, with lines between the groups of tabs. Turn it on for all windows on the "Appearance" page of the settings, or for one window with "Show tab list" in the menu of the icon at the top left.

- Click a pane to go to it. Double-click, middle-click and right-click do the same as on its tab.
- Drag a pane within the list to sort the tabs or to move it to another group, or onto the panes to split them there. Outside the window it is detached.
- Drag the heading of the list to have it at another side of the window or between the panes, or to detach it. It keeps its size when that of the window changes.

Each window keeps whether it shows the list, and where, for the next start and in sessions. With the list, you may want to hide the tabs themselves; see [Font and colors](#font-and-colors).

## Shells

The toolbar in the title bar has a button for each shell found on your computer: PowerShell, PowerShell 7, Command Prompt, every WSL distribution (not tested yet), and Git Bash.

- Click: open in a new tab
- Alt+click: open in a split to the right
- Shift+click: open in a new window
- Ctrl+click: open as administrator, in a new window
- Right-click: choose how to open it, or hide it from the toolbar

New tabs and splits use the same shell as the current pane. For new tabs, you can choose the default shell instead. That and the default shell itself can be changed on the "General" page of the settings.

New panes start in your home folder, or in another one that you choose as the initial folder on the same page. WSL always starts in its own home folder.

Add your own shells in `data/profiles.json`. One with the same `name` as a shell that was found replaces it. `cwd`, a folder to start in instead of the initial folder, and `env`, environment variables to add, are optional. Restart RoomTerm to have changes take effect.

```json
{
  "profiles": [
    {"name": "Project", "command": ["pwsh.exe", "-NoLogo"], "cwd": "~/my-project", "env": {"MODE": "dev"}}
  ]
}
```

## Opening a folder

```powershell
.venv\Scripts\roomterm.exe [--window | --tab | --float | --right | --down] [FOLDER]
```

This opens a pane in the folder, or in the current one without `FOLDER`: in a new window, as a tab, in a detached window, or in a split to the right or down. All except `--window` use the window you used last. If RoomTerm is running already, the command ends at once. From another folder, type the full path of `roomterm.exe`.

Without one of the options, and from the menu of Explorer, folders open in a new window. This can be changed on the "General" page of the settings.

## Toolbar

Choose the buttons on the "Toolbar" page of the settings, which you also get to by right-clicking a button. Everything in the menus can be a button: besides the shells, for example "New tab", "Close pane", "Move tab to another window", "Sessions" and "Restart RoomTerm".

- Drag the buttons to change their order, to add them from the list at the right, or to remove them by dragging them there. A double-click adds or removes a button too.
- Separators and flexible spaces can be added as often as you like. What follows a flexible space moves to the right, like the settings button at first.
- The windows show each change at once; Cancel goes back.

Buttons for tabs and panes act on the current pane. In a window too narrow for all buttons, the rest are in the menu of an arrow button.

## Administrator windows

Shells with administrator rights get windows of their own, with a shield in the title bar and "Administrator:" in the title. All tabs and panes of such a window have these rights.

- Ctrl+click on a shell button, or "Open as administrator" in its context menu, opens that shell in a new window.
- "Reopen window as administrator" in the menu of the icon at the top left closes the window and opens it again with the same layout, shells, folders and Claude Code conversations. The shells are started anew. If you decline in the confirmation of Windows, the window stays as it is. Claude Code, and every command it runs, has administrator rights then.

Rights cannot be mixed within a window: any program could then control the administrator's shell through a window that has no such rights.

Administrator windows are not saved, and so not restored at the next start. A window you reopened as administrator is kept in the session manager under "Saved automatically". Its layout also comes back at the next start if it was the last window, but without resuming Claude Code. Restarting and quitting apply to the windows opened together: administrator windows are separate from the others, and from each other. They use the same settings; changes show in the others when they are started again.

## Claude Code

RoomTerm is not made for any one program, but it has some extras for [Claude Code](https://claude.com/claude-code):

- The tab it runs in has its mark as the icon. The mark turns while Claude Code is working, has a blue dot while it waits for your answer or permission, and a turning green ring while only a command goes on in the background.
- Its conversations are restored with the windows, reopened tabs and sessions. RoomTerm runs `claude --resume` in the same folder, without the options Claude Code was started with.
- What was in its input box can come back too: turn on "Bring back the input after a restart" on the "General" page of the settings. A text you had not sent yet is put into the box again, but not sent. If the box was empty, the suggestion shown there comes back, which Tab or → accepts. Text that does not fit in the box, or with pasted images or shortened pastes, is not kept.
- While Claude Code is working, RoomTerm asks before you close its pane or window, restart or quit.
- Shift+Enter starts a new line. You can change that in the [key bindings of Claude Code](https://code.claude.com/docs/en/keybindings). Other programs that ask for it can tell Shift+Enter and Ctrl+Enter from Enter too.
- Images, whether copied themselves or as files, and new screenshots become `[Image #1]` when you paste them. Image files can also be dropped on the terminal.

To know about the conversations and what Claude Code is doing, RoomTerm reads the session information in `~/.claude`, but does not change it or send it anywhere. With the setting above, the text in the input box is saved in `data/` with the layout.

## Font and colors

All of this is on the "Appearance" page of the settings, with a preview:

- Color scheme: for all windows, except those with their own.
- Terminal, what is inside the panes: the font and its size (single panes can have [another size](#text-size)), its antialiasing (grayscale as in Windows Terminal, or ClearType), and the shape and blinking of the cursor.
- Window: the font of the interface (menus, settings and other dialogs), and the tabs. For these you can choose whether they are above the terminal, below it or hidden (single panes can [differ](#tab-position)), the font (that of the interface unless you choose another), the height, and whether they show their close button always, only under the mouse pointer, or never. In windows that show more than one pane, a line around the current pane and its tab marks where you type; it can be turned off.

The color scheme and what is under "Window" are tried on the window as you select them; Cancel goes back. What is under "Terminal" changes only the preview until you choose OK, which applies it to the open panes too.

There are 60 color schemes: Campbell, the default of Windows Terminal and of RoomTerm, and others such as Nord, Catppuccin, Dracula, GitHub and Nightfox. They color not only the terminal but also the title bar, tabs, menus and settings. Text too close to its background is adjusted to stay readable.

To tell windows apart, give each its own color scheme, with the button beside the settings or "Color scheme..." in the menu of the icon at the top left. Each one you select in the list is shown on the window at once. Enter or a click elsewhere keeps it, Esc goes back. The window has its color scheme again when it is restored, until you choose "Same as in the settings".

To add a color scheme, add it to `src/roomterm/color_schemes.json` in the same format (`window` has the colors outside the terminal).

## Saving and restoring

The position, virtual desktop and names of the open windows and the layout, tab names, shells and current folders of their panes are saved to `data/session.json` and restored at the next start. They are saved on exit, and every 30 seconds if anything changed. Windows you closed earlier are not restored, except those closed within 3 seconds before the last one. A window whose virtual desktop no longer exists opens on the current one.

The shells are started anew, so running programs and the contents of the screen do not come back.

The shells tell RoomTerm their current folder with an invisible sequence each time they show the prompt; their configuration files are not changed. This works with PowerShell, PowerShell 7, Command Prompt and Git Bash, but not yet with WSL. Network folders (`\\server\...`) are not restored.

To go back to the initial layout, delete `data/session.json` while RoomTerm is closed.

All settings and layouts are kept in `data/` in the folder of RoomTerm, which Git ignores.

Unexpected errors are written to `data/errors.log`, which helps when reporting a problem. The file stays on your computer. It can contain names of folders, so look through it before you share it.

## Session manager

Choose "Sessions..." from the menu of the icon at the top left. Double-click a window or session, or press Enter, to open it.

- Open windows: switches to the window. "Save with a name..." turns it into a saved session.
- Saved sessions: follow the changes of their windows while they are open, and stay until you delete them.
- Saved automatically: the state every 15 minutes, when a window was closed, and on exit. The latest 10 of each are kept. Giving one a name turns it into a saved session.

"Save all windows..." keeps all open windows together in one saved session, which also opens them together. Windows opened later are not part of it: save again with the same name to replace it. A window follows only the session it was saved in last; an earlier one stays as it was then.

Each session is a file in `data/sessions/`.

## Languages

The interface is in English by default. Choose another language on the "General" page of the settings; it applies from the next start. A Japanese translation is included.

Translations are in `src/roomterm/translations/<language code>.json`, with the English text as the key and the name of the language in `_language`. A new file shows up in the settings by itself.

```powershell
uv run python -m roomterm.translation_check                # report missing and unused entries, and mismatched {}
uv run python -m roomterm.translation_check --missing fr   # print the missing entries as JSON
```

## Source files

The main files in `src/roomterm/`:

- `conpty.py`: calls the Windows pseudo console (ConPTY) API
- `pty_session.py`: starts a shell and passes on its input and output
- `terminal_widget.py`: a terminal pane, which connects the screen to a shell. The one for the next pane is prepared in the background; its shell starts only when the pane is opened
- `terminal_view.py`, `terminal_font.py`, `terminal_glyphs.py`: draws the screen, and handles keys and the mouse
- `ghostty_vt.py`: calls `libghostty-vt`, which interprets the output of the shells
- `pasted_images.py`: saves pasted images that are not files
- `window_manager.py`: manages the windows, and saves and restores them together
- `main_window.py`: a single window, with docking by `PySide6-QtAds`
- `single_instance.py`, `open_request.py`: has a second start open a window or a folder in the RoomTerm already running
- `error_log.py`: keeps unexpected errors in `data/errors.log`
- `explorer_menu.py`: adds RoomTerm to the menu of folders in Explorer
- `elevation.py`: starts RoomTerm as administrator, for windows with these rights
- `native_frame.py`, `title_bar.py`: the title bar combined with the toolbar. The frame, shadow and snapping stay those of Windows
- `appearance.py`, `color_schemes.json`: font, colors, cursor and tabs
- `theme.py`, `icons/`: colors, styles and icons outside the terminal
- `tab_list.py`: the list of all panes of a window
- `scheme_list.py`: the list of the color schemes, in the settings and for a single window
- `i18n.py`, `translations/`: translations
- `session_store.py`: saves and loads the layout
- `virtual_desktops.py`: finds out the virtual desktop of a window, and shows it there again
- `session_library.py`, `session_dialog.py`: named and automatic sessions, and the session manager
- `shell_integration.py`: has the shells tell their current folder
- `claude_sessions.py`: finds the Claude Code sessions running in the panes, to show what they are doing and to resume them at the next start
- `claude_input.py`: reads the input box of Claude Code off the screen
- `shells.py`, `profiles.py`: finding and defining shells
- `settings_dialog.py`, `settings.py`: the settings window, and saving the settings
- `shortcuts.py`: the commands for keyboard shortcuts and the toolbar, and their keys
- `toolbar.py`: which buttons the toolbar has
- `clicks.py`: the clicks on tabs and tab bars, and what they can do

`vendor/` has `libghostty-vt`, the terminal library of [Ghostty](https://ghostty.org), as distributed for Windows (MIT; the version and source are in `versions.json`).

## Tests

```powershell
uv run pytest
```

The tests open real windows and shells, but on a hidden desktop of Windows, so you can keep working meanwhile. Add `--visible` to see the windows.

## License

[MIT License](LICENSE)

See [docs/THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md) for the sources and licenses of the color schemes and `libghostty-vt`, and for the libraries installed separately (PySide6 and PySide6-QtAds, both available under the LGPL).
