"""Color theme for the game.

A dark palette in the style of VS Code / Zed / Steam. Every color here
becomes a CSS variable you can use in styles.css: $primary, $secondary,
$accent, $background, $surface, $panel, $success, $warning, $error...
plus shades like $primary-darken-1 or $accent-lighten-2.
"""

from textual.theme import Theme

MARKET_DARK = Theme(
    name="market-dark",
    dark=True,
    background="#14161B",  # app background (almost black, slightly blue)
    surface="#1B1E25",     # widgets: buttons, inputs...
    panel="#232731",       # header, footer, raised areas
    foreground="#D7DAE0",  # normal text
    primary="#4FA3F7",     # main blue (Steam/VS Code style)
    secondary="#B07CF7",   # soft purple
    accent="#E5B567",      # gold: money, titles, highlights
    success="#7EC699",
    warning="#E5B567",
    error="#E06C75",
    variables={
        # Textual's default is "b reverse" (inverted label); just bold instead
        "button-focus-text-style": "bold",
    },
)
