"""Simulation core. Import from here when embedding the engine in another Python service:

from out_engine.catalog import Catalog
from out_engine.sim import Engine, EngineParams, MatchSetup, TeamSetup
"""

from out_engine.sim.engine import Engine, SetupError
from out_engine.sim.params import EngineParams
from out_engine.sim.setup import MatchSetup, TeamSetup

__all__ = ["Engine", "EngineParams", "MatchSetup", "SetupError", "TeamSetup"]
