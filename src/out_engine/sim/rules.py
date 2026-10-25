"""Format rules for limited-overs internationals supported by the engine."""

from dataclasses import dataclass


@dataclass(frozen=True)
class FormatRules:
    name: str
    overs: int
    max_overs_per_bowler: int
    powerplay_overs: int  # overs [0, powerplay_overs) are the powerplay
    death_start: int  # overs [death_start, overs) are the death overs
    settle_bands: tuple[int, ...]  # batter balls-faced band lower bounds
    balls_per_over: int = 6
    free_hit_on_no_ball: bool = True

    def phase(self, over: int) -> str:
        if over < self.powerplay_overs:
            return "powerplay"
        if over >= self.death_start:
            return "death"
        return "middle"

    def settle_band(self, balls_faced: int) -> int:
        band = 0
        for i, lower in enumerate(self.settle_bands):
            if balls_faced >= lower:
                band = i
        return band


FORMATS: dict[str, FormatRules] = {
    "T20": FormatRules(
        "T20", overs=20, max_overs_per_bowler=4, powerplay_overs=6, death_start=16, settle_bands=(0, 5, 10, 20, 30)
    ),
    "ODI": FormatRules(
        "ODI", overs=50, max_overs_per_bowler=10, powerplay_overs=10, death_start=40, settle_bands=(0, 5, 10, 20, 40)
    ),
}
