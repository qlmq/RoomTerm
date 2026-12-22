"use strict";

const ANSI_COLORS = [
  "black", "red", "green", "yellow", "blue", "magenta", "cyan", "white",
  "brightBlack", "brightRed", "brightGreen", "brightYellow",
  "brightBlue", "brightMagenta", "brightCyan", "brightWhite",
];

// `json` is Appearance.to_json() in appearance.py.
function appearanceOptions(json, isPreview) {
  const { colors, ...options } = JSON.parse(json);
  const theme = {
    background: colors.background,
    foreground: colors.foreground,
    cursor: colors.cursor,
    cursorAccent: colors.background,
    selectionBackground: colors.selection,
    overviewRulerBorder: "#00000000",
    scrollbarSliderBackground: colors.foreground + "26",
    scrollbarSliderHoverBackground: colors.foreground + "40",
    scrollbarSliderActiveBackground: colors.foreground + "59",
  };
  ANSI_COLORS.forEach((name, index) => { theme[name] = colors.ansi[index]; });
  // The preview never has the focus, but should show the chosen cursor.
  const cursorInactiveStyle = isPreview ? options.cursorStyle : "outline";
  return { ...options, cursorInactiveStyle, theme };
}

// How long to wait for the page to get the size of its pane.
const SIZE_TIMEOUT_MS = 300;

// When to draw again after a change of the appearance.
const REDRAW_DELAY_MS = 100;

const MIN_COLS = 10;
const MIN_ROWS = 2;

new QWebChannel(qt.webChannelTransport, (channel) => {
  const host = channel.objects.host;

  const term = new Terminal({
    allowProposedApi: true, // Required by the Unicode 11 addon.
    disableStdin: host.isPreview,
    // Some schemes have colors that are close to their background, and PowerShell
    // uses those for what you type.
    minimumContrastRatio: 3,
    scrollback: 10000,
    overviewRuler: { width: 10 }, // Also sets the scrollbar width.
    windowsPty: { backend: "conpty", buildNumber: host.windowsBuild },
    ...appearanceOptions(host.appearance, host.isPreview),
  });
  const fit = new FitAddon.FitAddon();
  term.loadAddon(fit);
  term.loadAddon(new Unicode11Addon.Unicode11Addon());
  term.unicode.activeVersion = "11";
  term.open(document.getElementById("terminal"));

  try {
    const webgl = new WebglAddon.WebglAddon();
    // xterm.js falls back to its DOM renderer once the addon is disposed.
    webgl.onContextLoss(() => webgl.dispose());
    term.loadAddon(webgl);
  } catch (error) {
    console.warn("WebGL renderer unavailable, using DOM renderer:", error);
  }

  const copySelection = () => {
    host.copy(term.getSelection());
    term.clearSelection();
  };
  const paste = () => host.clipboardText((text) => text && term.paste(text));

  // Whether the program can tell Shift+Enter from Enter. Those that can ask for the keys
  // of the kitty keyboard protocol. They get no answer, as the rest of the protocol is
  // not supported, but understand its keys all the same.
  let knowsEnterKeys = false;
  term.parser.registerCsiHandler({ prefix: "?", final: "u" }, () => {
    knowsEnterKeys = true;
    return true;
  });

  // Copy and paste keys changed here also go into _COPY_AND_PASTE in shortcuts.py.
  term.attachCustomKeyEventHandler((event) => {
    if (event.type !== "keydown" || event.isComposing) return true;
    const ctrl = event.ctrlKey && !event.altKey;
    if (ctrl && event.code === "KeyC" && (event.shiftKey || term.hasSelection())) {
      event.preventDefault();
      if (term.hasSelection()) copySelection();
      return false;
    }
    if ((ctrl && event.code === "KeyV") ||
        (event.shiftKey && !event.ctrlKey && event.code === "Insert")) {
      event.preventDefault();
      paste();
      return false;
    }
    if (knowsEnterKeys && event.key === "Enter" && (event.shiftKey || event.ctrlKey)) {
      event.preventDefault();
      const modifiers = 1 + event.shiftKey + 2 * event.altKey + 4 * event.ctrlKey;
      term.input(`\x1b[13;${modifiers}u`);
      return false;
    }
    return true;
  });

  document.addEventListener("contextmenu", (event) => {
    event.preventDefault();
    if (term.hasSelection()) copySelection(); else paste();
  });
  // Ctrl+wheel would zoom the whole page and break the cell grid.
  document.addEventListener("wheel", (event) => {
    if (event.ctrlKey) event.preventDefault();
  }, { passive: false, capture: true });

  term.onData((data) => host.input(data));
  // The shell's current folder (see shell_integration.py). Others of the kind, such as
  // 9;4 for progress, are not handled.
  term.parser.registerOscHandler(9, (data) => {
    if (!data.startsWith("9;")) return false;
    knowsEnterKeys = false; // The program has ended: this comes with the prompt.
    host.folder(data.slice(2));
    return true;
  });
  term.onResize(({ cols, rows }) => host.resize(cols, rows));
  host.output.connect((text) => term.write(text, () => host.acknowledge()));
  host.notice.connect((text) => term.write(text));
  host.focusRequested.connect(() => term.focus());

  // Tabs that are hidden or not laid out yet report a zero or tiny size. Keep the
  // last real one (80x24 at first), or the shell would wrap its output to it.
  const fitToPane = () => {
    const size = fit.proposeDimensions();
    if (!size || size.cols < MIN_COLS || size.rows < MIN_ROWS) return;
    fit.fit();
    // Resizing clears the canvas, and xterm.js draws it again in the next frame only.
    // Draw it now, or the text flickers while the window is being resized. There is no
    // public way to do that.
    term._core._renderService._renderDebouncer._innerRefresh();
  };
  new ResizeObserver(fitToPane).observe(document.getElementById("terminal"));

  host.appearanceChanged.connect((json) => {
    Object.assign(term.options, appearanceOptions(json, host.isPreview));
    fitToPane();
    // What was drawn just now may not reach the screen until something else is drawn,
    // which in an idle terminal may never happen. So draw again, though not in one of
    // the next frames: that is sometimes too soon to help.
    setTimeout(() => term.refresh(0, term.rows - 1), REDRAW_DELAY_MS);
  });

  window.roomterm = { term }; // For tests and debugging.
  fitToPane();
  if (!host.isPreview) term.focus();

  // The page may have been loaded in advance, in another size than the pane now
  // has. Report the size to start the shell with once the page has caught up.
  host.startRequested.connect((width, height) => {
    const hasSize = () => Math.abs(window.innerWidth - width) <= 1 &&
                          Math.abs(window.innerHeight - height) <= 1;
    const start = () => {
      window.removeEventListener("resize", onResize);
      clearTimeout(timer);
      fitToPane();
      host.start(term.cols, term.rows);
    };
    const onResize = () => { if (hasSize()) start(); };
    const timer = setTimeout(start, SIZE_TIMEOUT_MS);
    window.addEventListener("resize", onResize);
    onResize();
  });
  host.ready();
});
