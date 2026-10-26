# How the engine decides a ball

This document explains the simulation model so that anyone tuning it in the Engine Lab knows what each knob does.
Code references are to `src/out_engine/sim/`.

## The idea in one paragraph

Every legal delivery ends in one of nine outcomes: dot, 1, 2, 3, 4, 6, wicket (credited to the bowler), run out, or
byes/leg-byes. The engine starts from how often each outcome happens in that over in modern international cricket. It
then multiplies in a few factors:

- how settled the batter is
- how this batter and this bowler differ from average
- whether the bowler is pace or spin, and how this batter fares against that type
- the pitch
- each player's form on the day
- match-day conditions shared by both sides

After normalizing, the batter's intent (defend, rotate or attack) shifts probability between dots and everything
else. One outcome is then sampled. In the multiplicative "log5" tradition this is the standard approach for sports
simulation, and it is cheap: about 1.4 ms for a whole T20 match in plain Python.

## Step by step (`engine.py`, `model.py`)

1. **Setup.** Validate both XIs. Each must be 11 profile ids of the right format, and a person may appear only once
   in the whole match, whichever versions were picked. Build per-match players by applying the skill weights, the
   pitch, and one random form draw per player. Then draw the match-day conditions, one value shared by both sides:
   a harder day raises dismissal odds and lowers scoring together.
2. **Toss.** Random unless fixed. The decision is also random unless fixed.
3. **For each over, the captain picks a bowler** (`captain.py`, explained below).
4. **For each delivery:**
   1. **Situation score `z`.**
      - First innings: `0.35 × (par wickets for this over − wickets lost) × (0.5 + over/overs)`. Being ahead of par on
        wickets late in the innings means attacking more.
      - Chase: `1.5 × ln(runs needed / runs expected from the remaining balls and wickets)`. The expected runs come
        from a data-fitted resource curve `R(balls, wickets) = Z(w)·(1 − e^(−b(w)·balls))`.
      - Then `z` is multiplied by `intent_sensitivity` and clipped to [−2, 2.5]. A free hit sets `z = 3`.
   2. **Intent.** At par (z = 0) the split is defend 25%, rotate 50%, attack 25%. The defend and attack weights move
      by `e^−z` and `e^+z`, and one intent is sampled.
   3. **Wide or no-ball?** The probability for this over comes from data, multiplied by the bowler's own wide and
      no-ball tendency and by `extras_scale`.
   4. **Legal-ball distribution:**
      ```
      q[o] ∝ base[over][o] · settle[band][o]^settle_weight · global scales
             · batter[o]^batting_skill_weight · matchup_vs_bowler_type[o]^matchup_weight · batter form
             · bowler[o]^bowling_skill_weight · pitch[bowler type][o]^conditions_weight · bowler form
             · match-day conditions
      ```
   5. **Intent effect.** Each non-dot outcome is multiplied by the intent's multiplier, and the dot ball absorbs the
      difference. The multipliers are normalized so the par mix of intents leaves the distribution unchanged on
      average. Intent therefore changes *when* risk is taken, not the overall level.
   6. **Free hit.** On a free hit the bowler-credited wicket probability moves to the dot ball, so only run outs
      remain possible.
   7. **Sample, then apply the rules.**
      - Runs, extras and boundaries update the score.
      - Odd runs actually run swap the strike.
      - A dismissal type comes from that bowler type's real mix. Stumpings need a keeper, and catches go to the keeper
        25% of the time off pace and 10% off spin.
      - A new batter always takes strike after a dismissal.
      - A no-ball makes the next legal ball a free hit.
   8. **Stop** at 10 wickets, at the end of the overs, or as soon as the chase reaches its target.
5. **Result.** Margin in runs or wickets (with balls left). A tie is settled by ICC super overs: three batters a
   side (two wickets end it), the side that batted second bats first, best bowler bowls, batters attack every ball,
   in the match's last-over conditions; repeated (order swapped, earlier-dismissed batters and the previous bowler
   excluded) up to five times. `super_over: false` keeps a plain tie. The player of the match is the highest scorer of
   `runs + 20 × wickets` (25 in ODIs) on the winning side.

Every delivery is emitted as a structured event. With `debug: true` the event also carries the sampled probabilities,
the intent odds and `z`; the Match lab shows these when you pick a ball.

## What comes from data and what is designed

| Piece | Source |
|---|---|
| Base outcome mix per over, wide and no-ball rates per over | Data: full-member internationals, T20 2023–26 and ODI 2019–26 |
| Settling-in factors by balls faced | Data, fitted jointly with the per-over base so new openers are not double counted |
| Player outcome ratios (batting and bowling), pace/spin splits, phase usage | Data: per profile, see data-pipeline.md |
| Resource curve and par wickets | Data: first innings of completed full-member matches |
| Extras run distributions, run-out details, dismissal mix by bowler type | Data |
| Intent par mix, intent multipliers, `z` coefficients | **Designer constants** in `sim/constants.py` |
| Pitch effects | **Designer constants** (modest, ±5–15%) |
| Keeper catch share, captain phase-fit weight, part-timer penalties | **Designer constants** |
| Per-match form spread (0.15), match-day conditions spread (0.15) | **Tuned** with calibration |

Designer constants are deliberately few and modest. Each one is either exposed as a weight in the lab or listed
here, so it can be revisited with batch experiments.

## Settling in: what the data says

Data shows that a new batter (0–4 balls faced) is not more likely to be dismissed per ball than a set one. Instead
they score much more slowly: in T20, sixes are 40% rarer and dots 30% more common. Set batters (30+ balls) hit 37% more
sixes. So "confidence" in this engine means *scoring tempo*, not fragility. Momentum, meaning a feedback effect from
recent balls, was not added, because nothing showed it was needed (vision §5.7).

## The captain (`captain.py`)

Each over the captain scores every eligible bowler. Eligible means not the previous over's bowler, with overs left in
their quota, and leaving the rest of the innings coverable. The score is:

- **Quality:** the profile's bowling rating, on the game scale (76 is a median regular bowler).
- **Phase fit:** `0.8 × ln(the bowler's historical share of overs in this phase ÷ the phase's share of the innings)`.
  This is why death specialists are saved for the death.
- **Penalty:** −1 for part-timers and −3 for players who never bowl.

The pick is random with weights `exp(score / captain_temperature)`. Coverability uses an exact test: with `n` overs
left, no bowler can usefully hold more than `ceil(n/2)` of them.

## Tuning knobs (Engine Lab, `params.py`)

| Knob | Default | Effect |
|---|---|---|
| Batting skill / Bowling skill | 1.0 | Exponent on player ratios. 0 makes everyone average, 2 doubles differences in log space |
| Pace/spin matchups | 1.0 | Exponent on each batter's split against pace or spin |
| Settling in | 1.0 | Exponent on the balls-faced factors |
| Situation → intent | 1.0 | How strongly the match situation moves intent |
| Intent effect | 1.0 | How different the three intents are |
| Pitch effect | 1.0 | Exponent on the pitch multipliers |
| Day-to-day form | 0.15 | Log-sd of each player's per-match form. Raises the spread of individual scores |
| Match-day conditions | 0.15 | Log-sd of conditions shared by both sides. Creates early collapses and big-scoring days, and widens the spread of totals |
| Boundary / Wicket / Extras rate | 1.0 | Global calibration scales |
| Captain randomness | 0.5 | Temperature of bowling changes |

A good tuning loop:

1. Change one knob.
2. Run **Calibration** with 1,000 matches.
3. Run **Batch runs** on a strong-versus-weak fixture to check skill still matters.
4. Save both as experiments and write a note saying what moved and why.

## Calibration status at the shipped defaults

The calibration run plays 1,000 matches with seed 2026. The sides are each full member's most-used XI in each year of
the baseline period, on a mix of pitches. It compares them with real full-member matches from the same years.

**T20:** all 19 measures are within tolerance.

| Measure | Engine | Real |
|---|---|---|
| First-innings total | 173.5 | 172.8 |
| Spread of totals (sd) | 40.7 | 40.0 |
| Chasing side wins | 51.1% | 48.8% |
| Sixes per innings | 7.86 | 7.74 |

**ODI:** all 19 measures are within tolerance, but two sit near the edge.

| Measure | Engine | Real | Gap |
|---|---|---|---|
| First-innings total | 279 | 268 | +4% |
| Spread of totals (sd) | 65.8 | 69.4 | −5% |
| Chasing side wins | 51.2% | 52.2% | −1 pt |
| Sixes per innings | 6.33 | 5.68 | +11% |

Three fixes got here, each found with the lab's own tools:

- The per-over base is fitted on **first innings of full-length matches**. Rain-shortened games and chase
  acceleration no longer leak into it; the chase-pressure intent model supplies the acceleration instead.
- **Match-day conditions** were added. Real ODI innings that are bowled out last 43 overs on average, and the
  engine's lasted 47 without them.
- Calibration uses **each team's most-used XI per year**, not World Cup XIs, because the real baseline includes every
  full-member fixture.

## Why not machine learning per ball?

The vision rules out live ML inference per delivery. The multiplicative model is a hand-built version of what a
multinomial logistic model would learn. Every factor is inspectable in the lab, and every one can be switched off with
a weight of zero. If the founders later want a fitted model, the same features (over, balls faced, player ratios,
opposition) can train one offline and export its coefficients into the bundle. The delivery loop would stay the same.
