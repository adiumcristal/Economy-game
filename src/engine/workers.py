"""Hiring workers: money turned into manpower for one turn.

Each point of manpower costs WAGE, and the more you hire in a turn, the
dearer each new one is (the labour market runs out): hiring as many as your
own manpower costs 1.5 x WAGE per point on average. It gives a use to the
money that piles up in the second half of the game.
"""

WAGE = 3000


def hiring_cost(already: int, extra: int, own_manpower: int) -> int:
    """What hiring `extra` more workers costs this turn, after `already`.
    Each worker costs WAGE x (1 + workers hired before it / own manpower)."""
    base = max(1, own_manpower)

    def total(h: int) -> float:
        return WAGE * (h + h * h / (2 * base))
    return round(total(already + extra) - total(already))
