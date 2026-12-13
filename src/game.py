from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ui.ui_tasks import *

from engine.actions import *

from engine.companies import *

from engine.resources import GameResourceTypes, Resource

import random

if TYPE_CHECKING:
    from ui.ui import GameUI


@dataclass
class GameConfig:
    """Defines the configuration for a game"""

    bot_dificulty: int = 3
    starting_money: int = 300000
    total_plots: int = 30


class Game:
    """The class that will run the game."""

    COMPANY_NAMES = [
        "Ruby", "Emerald", "Silver", "Golden", "Crimson",
        "Azure", "Ivory", "Amber", "Scarlet", "Violet",
        "Obsidian", "Crystal", "Velvet", "Hollow", "Silent",
        "Ancient", "Forgotten", "Hidden", "Eternal", "Distant",
        "Radiant", "Mystic", "Arcane", "Phantom", "Ethereal",
        "Iron", "Steel", "Copper", "Bronze", "Marble",
        "Onyx", "Jade", "Pearl", "Opal", "Sapphire",
        "Topaz", "Diamond", "Cobalt", "Indigo", "Turquoise",
        "Blackwood", "Whitehall", "Ashford", "Whitmore", "Blackwell",
        "Westbrook", "Eastwood", "Northstar", "Southgate", "Fairchild",
        "Morgan", "Anderson", "Thompson", "Harrison", "Bennett",
        "Crawford", "Montgomery", "Sinclair", "Sterling", "Wellington",
        "Rockefeller", "Kensington", "Harrington", "Windsor", "Lancaster",
        "Kingsley", "Bradford", "Winchester", "Chesterfield", "Cavendish",
        "Redwood", "Oakwood", "Greenwood", "Ravenwood", "Thornfield",
        "Raven", "Falcon", "Eagle", "Wolf", "Lion",
        "Phoenix", "Dragon", "Griffin", "Viper", "Serpent",
        "Atlas", "Titan", "Olympus", "Orion", "Apollo",
        "Hermes", "Prometheus", "Aether", "Helios", "Chronos",
        "Pioneer", "Frontier", "Summit", "Vanguard", "Legacy",
        "Fortune", "Liberty", "Prosperity", "Dominion", "Triumph",
        "Noble", "Royal", "Majestic", "Imperial", "Regal",
        "Prime", "Superior", "Supreme", "Premier", "Ultimate",
        "Dynamic", "United", "Universal", "Global", "Continental",
        "National", "International", "Metropolitan", "Central", "Pacific",
        "Atlantic", "Northern", "Southern", "Eastern", "Western",
        "Evergreen", "Everest", "Pinnacle", "Vertex", "Apex",
        "Quantum", "Nexus", "Nova", "Stellar", "Cosmic",
        "Solar", "Lunar", "Astral", "Celestial", "Galactic",
        "Midnight", "Twilight", "Shadow", "Dusk", "Dawn",
        "Whisper", "Echo", "Mirage", "Horizon", "Voyager",
        "Endeavor", "Odyssey", "Discovery", "Pioneer", "Pathfinder",
        "Ardent", "Valiant", "Resolute", "Fierce", "Bold",
        "Steadfast", "Enduring", "Relentless", "Unbroken", "Fearless",
        "Brighton", "Kingsford", "Ashbourne", "Rothwell", "Whitestone",
        "Blackstone", "Goldsmith", "Silverstone", "Rutherford", "Kingswell",
        "Crestwood", "Stonebridge", "Riverside", "Highland", "Lowell",
        "Monarch", "Sovereign", "Aristocrat", "Chancellor", "Ambassador",
        "Meridian", "Equinox", "Solstice", "Zenith", "Axiom",
        "Palisade", "Bastion", "Citadel", "Fortress", "Stronghold",
        "Redstone", "Greystone", "Bluewater", "Ironwood", "Stormwell"
    ]


    COMPANY_SUFFIXES = [
        "Corp", "Corporation", "Inc", "Incorporated", "Ltd",
        "Limited", "LLC", "PLC", "Group", "Holdings",
        "Industries", "Enterprises", "Associates", "Partners", "Ventures",
        "Capital", "Investments", "Resources", "Properties", "Estates",
        "International", "Global", "Worldwide", "National", "Continental",
        "Technologies", "Technology", "Systems", "Solutions", "Innovations",
        "Dynamics", "Engineering", "Mechanics", "Electronics", "Industrials",
        "Manufacturing", "Production", "Development", "Construction", "Infrastructure",
        "Logistics", "Distribution", "Transport", "Shipping", "Freight",
        "Trading", "Commerce", "Merchants", "Markets", "Exchange",
        "Financial", "Finance", "Banking", "Credit", "Trust",
        "Insurance", "Consulting", "Advisors", "Management", "Services",
        "Energy", "Power", "Petroleum", "Mining", "Metals",
        "Steelworks", "Foundries", "Chemicals", "Materials", "Minerals",
        "Agriculture", "Farming", "Plantations", "Foods", "Beverages",
        "Textiles", "Garments", "Apparel", "Fashion", "Fabrics",
        "Automotive", "Motors", "Vehicles", "Aerospace", "Aviation",
        "Telecommunications", "Communications", "Networks", "Broadcasting", "Media",
        "Entertainment", "Publishing", "Studios", "Pictures", "Records",
        "Software", "Computing", "Digital", "Cybernetics", "Robotics",
        "Research", "Laboratories", "Sciences", "Biotechnology", "Pharmaceuticals",
        "Healthcare", "Medical", "Clinics", "Hospitals", "Wellness",
        "Retail", "Wholesale", "Outlets", "Superstores", "Marketplaces",
        "Hotels", "Hospitality", "Resorts", "Leisure", "Tourism",
        "Realty", "Real Estate", "Developers", "Builders", "Contractors",
        "Architecture", "Design", "Interiors", "Decor", "Furnishings",
        "Security", "Defense", "Armaments", "Ammunition", "Aviation",
        "Shipping Lines", "Railways", "Airlines", "Transit", "Mobility",
        "Utilities", "Waterworks", "Sanitation", "Waste Management", "Recycling",
        "Forestry", "Timber", "Lumber", "Paper", "Packaging",
        "Printing", "Stationery", "Supplies", "Equipment", "Machinery",
        "Tools", "Hardware", "Appliances", "Components", "Electrics",
        "Holdings Group", "Investment Group", "Trading Company", "Business Group",
        "Industrial Group", "Financial Group", "Commercial Group", "Corporate Group",
        "Development Group", "Technology Group", "Resource Group", "Global Partners",
        "Strategic Ventures", "United Enterprises", "National Industries", "Premier Holdings",
        "Advanced Systems", "Integrated Solutions", "General Industries", "Associated Companies",
        "Consolidated Industries", "Standard Corporation", "Central Holdings", "Universal Enterprises",
        "Commercial Industries", "Industrial Partners", "International Trading", "Global Resources",
        "Economic Development", "Strategic Industries", "Modern Manufacturing", "Advanced Technologies"
    ]

    def start_game(self, game_ui, player_amount: int = 2, bot_amount: int = 5, game_config: GameConfig | None = None):
        self.game_ui = game_ui

        game_rng = random.Random()

        if game_config is None:
            game_config = GameConfig()
        self.game_config = game_config

        company_names = game_ui.do_task(AskCompanyNames(player_amount))

        if not isinstance(company_names, list):
            raise Exception("Actions must come in the form of a list, even if it is only one.")
        else:
            if not isinstance(company_names[0], CompanyNames):
                raise Exception("Ilegal action. Expected CompanyName")

        self.companies:list[Company] = []

        for name in company_names[0].names:
            self.companies.append(Company(name=name, type=CompanyType.PLAYER, money=self.game_config.starting_money, plots=[Plot(name=f"{name}'s fields", size=10, relief=0, resources= None, rng=game_rng)]))
        for bot in range(bot_amount):
            new_company_name = random.choice(self.COMPANY_NAMES)
            new_company_suffix = random.choice(self.COMPANY_SUFFIXES)
            self.companies.append(Company(name=f"{new_company_name} {new_company_suffix}", type=CompanyType.BOT, money=self.game_config.starting_money, plots=[Plot(name=f"{new_company_name} fields", size=10, relief=0, resources= None, rng=game_rng)]))

        random.shuffle(self.companies)

        self.available_plots:list[Plot] = []

        for i in range(self.game_config.total_plots):
            resources_amount = random.randint(0,3)
            new_plot_resources:list[Resource] = []
            new_resource_types:list[GameResourceTypes] = random.sample(list(GameResourceTypes), resources_amount)
            for i in range(resources_amount):
                new_plot_resources.append(Resource(new_resource_types[i], random.randint(1,5)))
            new_plot = Plot(name="", size=random.randint(4, 50), resources=new_plot_resources, rng=game_rng)
            self.available_plots.append(new_plot)



        self.playing = True
        self.turn = 0
        self.total_turns = 0

        while self.playing:
            self._game_loop()
            self.total_turns += 1
            self.turn = self.total_turns % len(self.companies)
            if self.total_turns == 20:
                self.playing = False

    def _game_loop(self):
        self.game_ui.do_task(ShowTurn())
