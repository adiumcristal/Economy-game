from plots import Plot


class Company:
    """Defines a company that plays the game."""

    counter: int = 0

    def __init__(self, name: str = "", money: int = 1000000,
                 plots: list[Plot] | None = None) -> None:
        if name == "":
            Company.counter += 1
            self.name: str = f"Company_{Company.counter}"
        else:
            self.name: str = name

        self.money: int = money
        self.plots: list[Plot] = plots if plots is not None else []


if __name__ == "__main__":
    my_company = Company(plots=[Plot(), Plot(), Plot(), Plot()])
    for plot in my_company.plots:
        print(plot.name)
