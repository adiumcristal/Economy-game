"""Big ASCII-art texts used in the UI.

Use big_text("SOME TEXT") to make a new title. Each "\\n" in the text starts
a new line of big letters. Only A-Z and spaces are supported.
"""

# Letters in the style of figlet's "standard" font. Each letter is 5 rows.
# Backslashes are written as "\\" because they are Python escape characters.
_FONT: dict[str, list[str]] = {
    "A": ["    _    ", "   / \\   ", "  / _ \\  ", " / ___ \\ ", "/_/   \\_\\"],
    "B": [" ____  ", "| __ ) ", "|  _ \\ ", "| |_) |", "|____/ "],
    "C": ["  ____ ", " / ___|", "| |    ", "| |___ ", " \\____|"],
    "D": [" ____  ", "|  _ \\ ", "| | | |", "| |_| |", "|____/ "],
    "E": [" _____ ", "| ____|", "|  _|  ", "| |___ ", "|_____|"],
    "F": [" _____ ", "|  ___|", "| |_   ", "|  _|  ", "|_|    "],
    "G": ["  ____ ", " / ___|", "| |  _ ", "| |_| |", " \\____|"],
    "H": [" _   _ ", "| | | |", "| |_| |", "|  _  |", "|_| |_|"],
    "I": [" ___ ", "|_ _|", " | | ", " | | ", "|___|"],
    "J": ["     _ ", "    | |", " _  | |", "| |_| |", " \\___/ "],
    "K": [" _  __", "| |/ /", "| ' / ", "| . \\ ", "|_|\\_\\"],
    "L": [" _     ", "| |    ", "| |    ", "| |___ ", "|_____|"],
    "M": [" __  __ ", "|  \\/  |", "| |\\/| |", "| |  | |", "|_|  |_|"],
    "N": [" _   _ ", "| \\ | |", "|  \\| |", "| |\\  |", "|_| \\_|"],
    "O": ["  ___  ", " / _ \\ ", "| | | |", "| |_| |", " \\___/ "],
    "P": [" ____  ", "|  _ \\ ", "| |_) |", "|  __/ ", "|_|    "],
    "Q": ["  ___  ", " / _ \\ ", "| | | |", "| |_| |", " \\__\\_\\"],
    "R": [" ____  ", "|  _ \\ ", "| |_) |", "|  _ < ", "|_| \\_\\"],
    "S": [" ____  ", "/ ___| ", "\\___ \\ ", " ___) |", "|____/ "],
    "T": [" _____ ", "|_   _|", "  | |  ", "  | |  ", "  |_|  "],
    "U": [" _   _ ", "| | | |", "| | | |", "| |_| |", " \\___/ "],
    "V": ["__     __", "\\ \\   / /", " \\ \\ / / ", "  \\ V /  ", "   \\_/   "],
    "W": ["__        __", "\\ \\      / /", " \\ \\ /\\ / / ", "  \\ V  V /  ", "   \\_/\\_/   "],
    "X": ["__  __", "\\ \\/ /", " \\  / ", " /  \\ ", "/_/\\_\\"],
    "Y": ["__   __", "\\ \\ / /", " \\ V / ", "  | |  ", "  |_|  "],
    "Z": [" _____", "|__  /", "  / / ", " / /_ ", "/____|"],
    " ": ["   "] * 5,
}


def _big_line(text: str) -> list[str]:
    """Render one line of text as 5 rows of big letters, all the same width."""
    rows = [" ".join(_FONT[char][row] for char in text.upper()) for row in range(5)]
    width = max(len(row) for row in rows)
    # Same width on every row, so text-align: center doesn't misalign letters
    return [row.ljust(width) for row in rows]


def big_text(text: str) -> str:
    """Render text as big ASCII-art letters. Use "\\n" for several lines."""
    blocks = ["\n".join(_big_line(line)) for line in text.split("\n")]
    return "\n\n".join(blocks)


GAME_TITLE = big_text("MARKET\nCONQUEROR")
PLAY_TITLE = big_text("PLAY")
