from game import *
from ui.ui import *

if __name__ == "__main__":
    game = Game()
    ui = GameUI(game)

    ui.run()