import random
from engine.resources import Resource

from engine.buildings import Building, BuildingType
from engine.plot_features import PlotFeature, random_features

class Plot:
    """Defines the characteristics of a plot a company can buy."""

    PLOT_ADJECTIVES = [
        "Emerald", "Silver", "Golden", "Crimson", "Azure",
        "Ivory", "Amber", "Scarlet", "Violet", "Obsidian",
        "Crystal", "Velvet", "Silent", "Ancient", "Forgotten",
        "Hidden", "Eternal", "Distant", "Shattered", "Hollow",
        "Whispering", "Radiant", "Mystic", "Enchanted", "Twilight",
        "Midnight", "Sunlit", "Frosted", "Burning", "Frozen",
        "Blessed", "Cursed", "Sacred", "Forsaken", "Lonely",
        "Wandering", "Restless", "Serene", "Gentle", "Wild",
        "Noble", "Royal", "Majestic", "Humble", "Proud",
        "Luminous", "Shadowed", "Starlit", "Moonlit", "Dreaming",
        "Sleeping", "Awakened", "Endless", "Timeless", "Nameless",
        "Mysterious", "Secret", "Lost", "Faraway", "Farflung",
        "Northern", "Southern", "Eastern", "Western", "Windswept",
        "Sunken", "Rising", "Fallen", "Indigo", "Cobalt",
        "Turquoise", "Copper", "Bronze", "Marble", "Onyx",
        "Jade", "Pearl", "Opal", "Ruby", "Sapphire",
        "Topaz", "Diamond", "Celestial", "Astral", "Cosmic",
        "Lunar", "Solar", "Heavenly", "Infernal", "Arcane",
        "Mystical", "Magical", "Phantom", "Phantasmal", "Ethereal",
        "Spectral", "Shadowy", "Gloomy", "Misty", "Hazy",
        "Dusky", "Dawnlit", "Duskfallen", "Stormbound", "Starborn",
        "Moonbound", "Sunborn", "Iron", "Steel", "Ashen",
        "Silvered", "Goldentouched", "Wildhearted", "Heartless", "Fearless",
        "Ageless", "Evergreen", "Everlasting", "Unbroken", "Uncharted",
        "Untamed", "Unforgotten", "Unseen", "Unspoken", "Unyielding",
        "Unending", "Quiet", "Still", "Calm", "Peaceful",
        "Tranquil", "Daring", "Brave", "Valiant", "Fierce",
        "Mighty", "Grand", "Glorious", "Splendid", "Brilliant",
        "Shimmering", "Gleaming", "Glowing", "Glittering", "Sparkling",
        "Pale", "Dark", "Bright", "Deep", "Fair",
        "Blackened", "Whispered", "Wistful", "Melancholic", "Sorrowful",
        "Joyful", "Hopeful", "Grim", "Bleak", "Gracious",
        "Autumnal", "Winterborn", "Summery", "Springtide", "Seasonless",
        "Verdant", "Sable", "Russet", "Umbral", "Cerulean",
        "Petrified", "Weathered", "Hallowed", "Wondrous", "Eldritch",
        "Elder", "Primordial", "Mythic", "Legendary", "Fabled",
        "Enigmatic", "Curious", "Strange", "Unusual", "Farseeing",
        "Dreamless", "Dreambound", "Starless", "Lightless", "Boundless",
        "Limitless", "Weightless", "Breathless", "Evermore", "Lasting",
        "Last", "First", "Final"
    ]

    PLOT_NOUNS = [
        "Fields", "Valley", "Hollow", "Crossing", "Reach",
        "Domain", "Haven", "Sanctuary", "Retreat", "Refuge",
        "Kingdom", "Empire", "Realm", "Province", "Territory",
        "Frontier", "Expanse", "Wilderness", "Outlands", "Marches",
        "Heights", "Lowlands", "Uplands", "Meadows", "Commons",
        "Estates", "Holdings", "Acres", "Grounds", "Lands",
        "Hearth", "Homestead", "Settlement", "Hamlet", "Village",
        "Township", "District", "Quarter", "Ward", "Enclave",
        "Sanctum", "Citadel", "Bastion", "Stronghold", "Keep",
        "Outpost", "Watch", "Station", "Camp", "Hearthland",
        "Legacy", "Heritage", "Promise", "Fortune", "Destiny",
        "Glory", "Honor", "Memory", "Silence", "Whisper",
        "Echo", "Dream", "Wonder", "Mystery", "Mirage",
        "Illusion", "Vision", "Reverie", "Legend", "Chronicle",
        "Tale", "Saga", "Myth", "Fable", "Oasis",
        "Harbor", "Port", "Landing", "Passage", "Gateway",
        "Threshold", "Junction", "Crossroads", "Corridor", "Pathway",
        "Trail", "Route", "Way", "Precinct", "Sector",
        "Region", "Borough", "County", "Shire", "Cantons",
        "Hold", "Crown", "Throne", "Dynasty", "Inheritance",
        "Garden", "Orchard", "Grove", "Glade", "Clearing",
        "Shelter", "Hiding", "Monument", "Memorial", "Landmark",
        "Relic", "Artifact", "Pinnacle", "Summit", "Crest",
        "Peak", "Height", "Horizon", "Distance", "Beyond",
        "Elsewhere", "Unknown", "Beginning", "Ending", "Origin",
        "Source", "Essence", "Fortress", "Rampart", "Bulwark",
        "Tower", "Spire", "Palace", "Manor", "Estate",
        "Hall", "Court", "Chamber", "Gallery", "Atrium",
        "Vault", "Archive", "Library", "Museum", "Treasury",
        "Repository", "Market", "Bazaar", "Exchange", "Square",
        "Plaza", "Hinterland", "Backlands", "Heartland", "Midlands",
        "Queendom", "Principality", "Duchy", "Federation", "Alliance",
        "Union", "Republic", "Commonwealth", "Circle", "Order",
        "Society", "Fellowship", "Whispering", "Silhouette", "Reflection",
        "Shadow", "Miracle", "Radiance", "Splendor", "Brilliance",
        "Majesty", "Grandeur", "Solitude", "Serenity", "Tranquility",
        "Stillness", "Peace", "Wonderland", "Dreamland", "Neverland",
        "Fairytale", "Afterglow", "Starlight", "Moonlight", "Sunlight",
        "Twilight", "Aftermath", "Infinity", "Eternity", "Timelessness",
        "Endlessness", "Forever", "Discovery", "Adventure", "Journey",
        "Expedition", "Odyssey"
    ]


    def __init__(self, name: str = "", size: int = 10, relief: int = 0,
                 resources: list[Resource] | None = None,
                 rng: random.Random | None = None,
                 features: list[PlotFeature] | None = None) -> None:
        if rng is None:
            rng = random.Random()
        if name == "":
            self.name: str = f"{rng.choice(Plot.PLOT_ADJECTIVES)} {rng.choice(Plot.PLOT_NOUNS)}"
        else:
            self.name: str = name
        self.size: int = size
        self.relief: int = relief
        self.resources: list[Resource] = resources if resources is not None else []

        self._price: int = 500000

        self.buildings: list[Building] = []

        # Times it has been expanded (+1 space each), see expansion_cost
        self.expansions: int = 0

        # River, forest, mountains... (random if not given): they give some
        # buildings a production bonus on this plot, see plot_features.py
        self.features: list[PlotFeature] = features if features is not None else random_features(rng)

    def boost_for(self, building_type: BuildingType) -> float:
        """Production bonus this plot gives a building type: 0.5 = +50%."""
        return sum(f.boost_for(building_type) for f in self.features)

    # Manpower per turn each plot gives its owner (workers living there):
    # a base + some for each unit of space (expansions count). The starting
    # plot (size 20) gives 100
    MANPOWER_BASE = 40
    MANPOWER_PER_SIZE = 3

    @property
    def manpower(self) -> int:
        return self.MANPOWER_BASE + self.MANPOWER_PER_SIZE * self.size

    # Price of a plot (see price):
    BASE_PRICE = 100_000        # small, so space costs about the same in any size
    PRICE_PER_SIZE = 40_000     # each unit of space
    RESOURCE_SHARE = 0.25       # resources count for 25% of their goods' value:
                                # mining them already costs manpower

    # Expanding a plot (+1 space): the first time it costs PRICE_PER_SIZE,
    # and each expansion of the same plot costs EXPANSION_GROWTH times more
    EXPANSION_GROWTH = 1.10

    def expansion_cost(self, already: int = 0) -> int:
        """Cost of the next expansion, after `already` more (pending ones)."""
        return round(self.PRICE_PER_SIZE * self.EXPANSION_GROWTH ** (self.expansions + already))

    @property
    def price(self) -> int:
        self._price = self.BASE_PRICE + self.size * self.PRICE_PER_SIZE
        for resource in self.resources:
            good_price = resource.resource_type.resource.good.good.base_price
            self._price += int(good_price * self.RESOURCE_SHARE * resource.amount)
        # Each feature adds what its bonus is really worth (plot_features.py)
        self._price += sum(feature.value for feature in self.features)
        return self._price
        


# Each extra plot adds less manpower (workers spread over many plots work
# worse): the plot that gives the most counts fully, the next one
# MANPOWER_DECAY of its manpower, the next one MANPOWER_DECAY² ... So the
# total is never more than 1 / (1 - MANPOWER_DECAY) times the best plot
MANPOWER_DECAY = 0.7


def plots_manpower(plots: list) -> int:
    """Manpower per turn that a group of plots gives together."""
    ordered = sorted((p.manpower for p in plots), reverse=True)
    return round(sum(mp * MANPOWER_DECAY ** i for i, mp in enumerate(ordered)))


# Buying plots gets dearer the more plots you have: with n plots, the next
# one costs (1 + PLOT_COUNT_GROWTH) ^ (n - 1) times its price (your second
# plot costs its price; the 10th one about 2.8 times). It slows down the rush
# for land at the start; what plots are worth (heritage, selling) doesn't change
PLOT_COUNT_GROWTH = 0.12


def price_for_owner(plot, owned: int) -> int:
    """What `plot` costs a company that has `owned` plots."""
    return round(plot.price * (1 + PLOT_COUNT_GROWTH) ** max(0, owned - 1))
