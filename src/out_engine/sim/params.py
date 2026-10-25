"""Tunable engine parameters (the knobs exposed in the Engine Lab).

Every parameter defaults to the engine's current best calibration. Weights act as exponents
on a multiplier (0 = switch the effect off, 1 = as estimated from data, 2 = doubled in log
space). Scales multiply an outcome's probability before normalization.
"""

from pydantic import BaseModel, ConfigDict, Field


class EngineParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batting_skill_weight: float = Field(
        1.0, ge=0, le=2, description="How strongly batter ratios apply (0 = everyone average)"
    )
    bowling_skill_weight: float = Field(1.0, ge=0, le=2, description="How strongly bowler ratios apply")
    matchup_weight: float = Field(1.0, ge=0, le=2, description="Strength of batter-vs-pace/spin splits")
    settle_weight: float = Field(1.0, ge=0, le=2, description="Strength of the new-batter / set-batter effect")
    intent_sensitivity: float = Field(
        1.0, ge=0, le=3, description="How strongly the match situation drives batter intent"
    )
    intent_effect: float = Field(1.0, ge=0, le=2, description="How much a chosen intent changes outcome probabilities")
    conditions_weight: float = Field(1.0, ge=0, le=2, description="Strength of pitch effects")
    match_form_sd: float = Field(0.15, ge=0, le=0.5, description="Per-player per-match form variation (log-sd)")
    match_conditions_sd: float = Field(
        0.15,
        ge=0,
        le=0.6,
        description="Match-day conditions shared by both sides (log-sd): hard days bring early collapses",
    )
    boundary_scale: float = Field(1.0, ge=0.5, le=1.5, description="Global multiplier on fours and sixes")
    wicket_scale: float = Field(1.0, ge=0.5, le=1.5, description="Global multiplier on dismissals")
    extras_scale: float = Field(1.0, ge=0, le=2, description="Global multiplier on wides and no-balls")
    captain_temperature: float = Field(
        0.5, ge=0.05, le=3, description="Randomness in bowling changes (low = always the 'best' option)"
    )
