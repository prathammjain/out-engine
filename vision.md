# Out Engine — Product Vision & Technical Build Specification

## 1. Product Overview

**Product name:** Out Engine

**Product category:** Indie cricket strategy and match simulation game.

**Reference:** https://7a0.com.br/en

Out Engine is an indie cricket game built around team selection, historical player profiles, and an intelligent ball-by-ball match simulation engine.
The goal is to let users build teams using cricketers from different years or tournament snapshots and experience believable, context-aware cricket matches.
The core differentiator is the simulation engine. Player identity, skill, match conditions, batting intent, bowling ability, and match pressure should influence outcomes. The simulation must feel intelligent without requiring an expensive AI model call for every delivery.
The product should be fun, maintainable, affordable to operate, and feasible to build incrementally.

### Product thesis

Build a lightweight cricket strategy game where visible player ratings make team selection intuitive, while a fast, context-aware simulation engine produces <believable and realistic> cricket matches.
The reference game provides inspiration for the concept. Do not blindly copy its implementation or interface.

---

## 2. Product Goals

### Primary goals

1. Build an enjoyable cricket team-building and match simulation experience.
2. Make player selection and team composition meaningful.
3. Simulate cricket matches delivery by delivery. Use the most effective and efficient strategy available in the market for it.
4. Produce plausible, context-sensitive outcomes based on player strengths and match situations.
5. Make player identity and historical performance meaningfully affect gameplay.
6. Support historical player profiles from selected years and tournaments.
7. Keep simulation fast and inexpensive.
8. Build a small, playable MVP before introducing advanced features.

### Secondary goals

1. Establish a reliable cricket data pipeline.
2. Separate historical data processing from live match simulation.
3. Expose the simulation engine through its own API.
4. Make it possible to improve player profiles and simulation logic independently.
5. Leave room for additional competitions, game modes, and monetization later.
6. Avoid overengineering before the product has users.

---

## 3. Core Product Principles

These principles should guide every technical and product decision.

### 3.1 Fun over perfect statistical accuracy

The game should produce believable cricket, but entertainment and understandable gameplay matter more than perfect statistical reproduction.

### 3.2 Believable, not unnecessarily complex

Implement the simulation engine that creates convincing results. That can be tweaked to improve , like a real world AI engineering/applied AI product.

### 3.3 No LLM call per ball

Do not use an LLM to decide the outcome of every delivery.

The simulation should use locally executable rules, probability distributions, player profiles, and match context.

### 3.4 Keep the simulation loop in memory

Load the necessary player profiles, match configuration, and other data before the match begins.

The delivery loop should not make database queries, external API calls, or live ML inference requests for every ball.

### 3.5 Keep infrastructure affordable

Avoid expensive cloud infrastructure, distributed systems, or complex services without a demonstrated need.

### 3.6 Visible player ratings are important

Players must have understandable overall ratings that help users compare and select cricketers.
{examples} 
Virat kohli 2016 should be higher rated than virat kohi 2022 

Do not replace visible ratings with a system that exposes only hidden attributes.

### 3.7 Historical player versions matter

A player should not necessarily have one timeless rating.

The same cricketer can have different ratings and profiles for different years or supported tournament snapshots.

### 3.8 Separate the engine from the frontend

The simulation engine must be independently testable and exposed through a dedicated API.

The frontend should display and interact with the engine rather than reimplement cricket rules.

### 3.9 Build incrementally

Develop in small, verifiable steps. Explain why each component exists and test it before adding more complexity.

---

## 4. Player Profiles and Historical Ratings

### 4.1 Historical player versions

Players should have profiles associated with particular years or tournament snapshots.

For example, a player could have different ratings for India 2014 and India 2025.

Illustrative example:

- Virat Kohli — India 2014: 99
- Virat Kohli — India 2025: 89

These numbers demonstrate the concept only. They are not final ratings or validated historical assessments.

### 4.2 Supported tournament snapshots

The intended initial historical scope includes:

- ODI World Cups
- T20 World Cups
- Possibly the Champions League

Do not create a separate profile for every player for every year by default.

Support meaningful historical versions without creating an unnecessarily large catalogue.

### 4.3 Player profile attributes

The internal player profile may contain:

- Player identifier
- Player name
- Team or nationality
- Historical year or tournament snapshot
- Cricket format
- Visible overall rating
- Batting skill
- Bowling skill
- Batting role
- Bowling type and role
- Batting handedness, where available
- Relevant batting statistics
- Relevant bowling statistics
- Other matchup tendencies supported by data
- Fielding or wicketkeeping attributes if required
- Data provenance and profile version

These are candidate attributes. Implement only what materially improves the game.

Not every internal attribute needs to appear on the player card.

### 4.4 Rating philosophy

Overall ratings should be easy for users to understand.

However, the overall rating must not be the only factor determining match outcomes.

Detailed player skills and match context should also influence the simulation.

Separate:

1. Observed historical statistics.
2. Derived player skill estimates.
3. Visible game ratings.
4. Simulation-specific parameters.

If manual rating adjustments are required initially, document them separately from statistically derived values.

Do not present arbitrary ratings as scientifically calculated ratings.

---

## 5. Match Simulation Engine

The simulation engine is the core technical differentiator of Out Engine.

### 5.1 Required behavior

The engine must:

- Simulate matches delivery by delivery.
- Produce probabilistic rather than scripted outcomes.
- Account for batter and bowler abilities.
- Consider the current match situation.
- Make player identity matter.
- Allow strong players to fail and weaker players to succeed occasionally.
- Maintain consistent cricket match state.
- Produce structured results that the frontend can display.
- Run without requiring a live LLM or external API call for each delivery.

### 5.2 Conceptual simulation pipeline

The initial simulation pipeline should follow this general sequence:

1. Load the match configuration.
2. Load the participating player profiles.
3. Initialize the innings and match state.
4. Determine the striker, non-striker, bowler, score, wickets, overs, and other relevant context.
5. Evaluate the current match situation.
6. Determine the batter's likely intent.
7. Calculate delivery outcome probabilities.
8. Apply the relevant player skills and contextual modifiers.
9. Sample an outcome using a controlled probabilistic method.
10. Apply the appropriate cricket rules.
11. Update runs, wickets, extras, strike, overs, and innings state.
12. Update confidence or momentum if implemented.
13. Produce a structured delivery event.
14. Continue until the innings or match ends.

The engine should remain modular enough that individual steps can be tested independently.

### 5.3 Batter intent

The engine should represent the batter's likely intent rather than selecting an outcome using the overall rating alone.

Possible intents include:

- Defend
- Rotate strike
- Attack

The intent should depend on the batter's characteristics and the match situation.

For example, a batter chasing a high required run rate may be more likely to attack.

A batter protecting a low target or stabilizing an innings may be more likely to defend or rotate strike.

These are probabilistic tendencies, not deterministic rules.

### 5.4 Relevant simulation factors

Potential factors include:

- Batter skill
- Bowler skill
- Batter-bowler matchup
- Match format
- Innings phase
- Current score
- Wickets remaining
- Required run rate
- Match pressure
- Pitch or conditions
- Confidence and momentum
- Fatigue, if useful
- Random variation

Do not implement every factor at maximum complexity in V1.

Start with the factors that have the greatest impact on believable gameplay.

Add further complexity only when testing demonstrates a benefit.

### 5.5 Probability generation

The engine should calculate a valid probability distribution over possible delivery outcomes.

The distribution may include outcomes such as:

- Dot ball
- One, two, three, four, or six runs
- Wickets and different dismissal types
- Wides
- No-balls
- Byes and leg-byes

The exact outcome model should respect the selected format and implemented cricket rules.

Probability distributions must be valid and normalized before sampling.

Do not use arbitrary probabilities that contradict player profiles or match context.

### 5.6 Contextual influence

Player abilities and match context should influence the probability distribution in understandable ways.

Examples:

- A skilled batter should generally perform better against a particular bowling type when the relevant attributes support that matchup.
- A skilled bowler should generally suppress scoring or increase wicket probability in relevant situations.
- A high required run rate may increase attacking intent.
- Pressure may influence execution modestly.
- Conditions may favor particular bowling or batting styles.

These effects should be measurable across batches of simulated matches.

Avoid making any single modifier overpower the rest of the engine.

### 5.7 Confidence and momentum

Confidence or momentum may be included if it improves gameplay.

If implemented:

- Keep the effects modest.
- Avoid runaway positive or negative feedback.
- Ensure the mechanics can be tested.
- Do not let momentum make a match effectively unrecoverable too early.
- Do not add the system merely because sports games commonly have one.

### 5.8 Important exclusions

Do not:

- Call an LLM for every delivery.
- Perform database queries inside the delivery loop.
- Make external API calls during each ball.
- Require live ML inference for each delivery.
- Start with an elaborate multi-agent architecture.
- Build a full physics simulation unnecessarily.
- Add dozens of modifiers before the basic engine works.
- Claim statistical accuracy without suitable validation.

---

## 6. Cricket Data Strategy

Cricsheet was identified as the intended starting source for raw ball-by-ball cricket data.

The data pipeline should support repeatable processing and traceable historical player profiles.

### 6.1 Intended pipeline

Cricsheet raw JSON
    ↓
Raw data archive
    ↓
Normalization and ingestion
    ↓
PostgreSQL warehouse
    ↓
ETL and feature engineering
    ↓
Historical player profiles
    ↓
Compact simulation-ready profiles
    ↓
Simulation API
    ↓
Frontend

Keep these layers logically separate.

Raw data should be reprocessable without requiring changes to the simulation engine.

### 6.2 Raw data

- Preserve source JSON files where practical.
- Track the source and relevant provenance.
- Keep ingestion scripts separate from feature engineering.
- Avoid modifying source files silently.
- Document the subset of competitions and matches being processed.

### 6.3 Database

PostgreSQL is the intended warehouse.

The initial conceptual entities include:

- `players`
- `teams`
- `venues`
- `matches`
- `innings`
- `deliveries`
- `player_match_stats`

Choose the final schema after inspecting the actual source data.

Use suitable primary keys, foreign keys, constraints, and indexes.

Avoid storing redundant data without a reason.

### 6.4 Data ingestion and normalization

Build repeatable ingestion scripts that can be run safely more than once.

The pipeline should:

- Parse raw JSON.
- Normalize matches, innings, deliveries, and player references.
- Preserve identifiers and relationships.
- Handle missing and inconsistent values.
- Prevent unintended duplicate records.
- Validate relationships.
- Track processing errors.
- Provide useful ingestion summaries.

### 6.5 Feature engineering

Use historical data to derive useful player attributes.

Potential features include:

- Batting average
- Strike rate
- Boundary rate
- Scoring distribution
- Bowling economy
- Bowling strike rate
- Wicket-taking rate
- Performance by format
- Performance by period
- Participation and role
- Performance against relevant player or bowling types, where sufficient data exists

Do not blindly include every feature.

Avoid misleading estimates from tiny samples.

Separate raw statistics, derived features, and game ratings.

### 6.6 Historical profiles

Generate profiles for supported player-year and tournament snapshots.

The process should be reproducible.

Each profile should have enough provenance to identify how it was generated.

The simulator should consume compact profiles rather than querying the analytical warehouse repeatedly.

### 6.7 Data validation

Validate the pipeline by:

- Comparing selected parsed matches with source JSON.
- Checking match and delivery counts.
- Verifying foreign key relationships.
- Checking for duplicate records.
- Handling unusual dismissal types.
- Handling extras correctly.
- Testing incomplete innings and super overs where relevant.
- Checking that the selected data subset has sufficient coverage.
- Identifying data gaps rather than silently fabricating values.

Dataset licensing and redistribution conditions must be checked before public distribution of derived or raw datasets.

---

## 7. Technical Architecture

### 7.1 Established technical direction

The previously discussed backend and data stack is:

- Python
- PostgreSQL
- SQLAlchemy
- Pandas, where useful
- `uv` for Python environment and dependency management
- Alembic for database migrations
- JSON for raw source data
- Git for version control

The exact frontend framework and hosting provider are not confirmed in the available notes.

Inspect the existing repository before selecting or changing those technologies.

### 7.2 Logical components

The system should be divided into the following components.

#### A. Raw data layer

Stores the source cricket JSON and provenance.

#### B. Data warehouse

Stores normalized historical cricket records in PostgreSQL.

#### C. ETL and feature engineering

Transforms normalized data into historical player statistics and features.

#### D. Player intelligence

Maintains compact, versioned player profiles and visible ratings.

#### E. Simulation core

Implements cricket rules, probability generation, match state transitions, and delivery outcomes.

#### F. Simulation API

Validates match requests, loads the required profiles, runs the simulation, and returns structured results.

#### G. Frontend

Allows users to interact with the game and presents player information, match events, scorecards, and results.

The frontend must not independently implement or recalculate the engine's cricket rules.

### 7.3 API requirements

The simulation engine should be accessible through a dedicated API.

The initial API should support:

- Match format and rules.
- Team selection and player profiles.
- Match conditions where applicable.
- Simulation options and a random seed where useful.
- Delivery events or a completed match result.
- Innings scorecards.
- Final match result.
- Structured validation and error responses.

Exact endpoints, response schemas, streaming behavior, and persistence requirements are implementation decisions.

Keep the API small and versionable.

### 7.4 Runtime performance

- Load profiles before the simulation starts.
- Run the delivery loop in memory.
- Avoid ORM queries inside the loop.
- Avoid unnecessary network calls.
- Use reproducible random seeds for testing where supported.
- Measure performance before optimizing.
- Avoid premature distributed systems or complex caching infrastructure.

Persist match history only when required by the product.

### 7.5 Engineering quality

- Use type hints and clear data structures.
- Validate API inputs.
- Separate domain logic from API and frontend concerns.
- Keep dependencies lean.
- Use environment variables for configuration.
- Never commit secrets.
- Add migrations for database schema changes.
- Write focused tests for critical behavior.
- Document local setup and required environment variables.
- Handle errors without corrupting match state.

---

## 8. MVP Scope

The first version should prove that the complete core experience works.

### 8.1 Build first

1. A manageable initial subset of Cricsheet data.
2. Raw JSON storage and ingestion.
3. A normalized PostgreSQL schema.
4. Repeatable ETL and validation.
5. Compact historical player profiles.
6. Visible overall player ratings.
7. A working ball-by-ball simulation engine.
8. Correct implementation of the selected format's essential rules.
9. A dedicated simulation API.
10. A minimal frontend integration.
11. A clear display of match events, scores, wickets, and final results.
12. Basic setup and testing documentation.

### 8.2 Add after the core works

- Additional competitions.
- More historical player snapshots.
- More contextual simulation modifiers.
- Advanced captaincy and tactics.
- Richer player cards.
- Additional game modes.
- Improved balancing and simulation analytics.

### 8.3 Out of scope for V1 unless explicitly requested

- LLM-driven ball-by-ball decisions.
- Live ML inference for each delivery.
- Expensive cloud infrastructure.
- Console-game-level simulation complexity.
- Separate profiles for every player for every year by default.
- Supporting every competition and format before the first playable version.
- Complex online multiplayer.
- Payments and monetization infrastructure.
- A player marketplace.
- Complex user and social systems.

Do not assume these features are required simply because they are common in other games.

---

## 9. Development Roadmap

The following phases are a suggested implementation sequence. Inspect the existing codebase first and skip work that has already been completed and verified.

### Phase 0: Repository inspection

- Inspect the existing project structure.
- Read configuration files, migrations, scripts, and tests.
- Identify the current frontend and backend stack.
- Determine what already works.
- Document the missing pieces.
- Preserve working code.

### Phase 1: Raw data and warehouse

- Select a manageable initial dataset.
- Establish a raw-file organization and provenance strategy.
- Create the PostgreSQL schema.
- Add Alembic migrations.
- Implement ingestion and normalization.
- Validate parsed records against source JSON.

### Phase 2: ETL and player profiles

- Compute format-appropriate statistics.
- Generate historical player profiles.
- Define the relationship between statistics and visible ratings.
- Produce compact simulation-ready profiles.
- Add data-quality checks.

### Phase 3: Simulation core

- Define the match state.
- Define structured delivery outcomes.
- Implement the essential cricket rules.
- Implement probability generation and sampling.
- Add batter intent.
- Add a small number of meaningful contextual modifiers.
- Test state transitions and edge cases.
- Run batches of simulations to evaluate plausibility.

### Phase 4: Simulation API

- Define request and response schemas.
- Validate match configurations.
- Integrate the simulation engine.
- Return delivery events, scorecards, and final results.
- Add API tests.
- Ensure the API does not perform per-delivery database or external API calls.

### Phase 5: Frontend integration

- Inspect the existing interface and preserve its established design direction.
- Connect the frontend to the simulation API.
- Present teams, player ratings, score, wickets, delivery events, and match results.
- Keep simulation logic outside the frontend.

### Phase 6: Balancing and release preparation

- Run large batches of matches.
- Compare aggregate outcomes with sensible cricket expectations and historical data where available.
- Tune parameters carefully.
- Fix high-impact defects.
- Document setup, migrations, data refresh, API usage, and limitations.

---

## 10. Testing and Acceptance Criteria

### 10.1 Data pipeline

The data pipeline is acceptable when:

- Source data is traceable.
- Ingestion can be rerun safely.
- Parsed records reconcile with the selected source files.
- Relationships are valid.
- Feature generation is repeatable.
- Missing and ambiguous data is handled explicitly.

### 10.2 Simulation engine

The simulation engine is acceptable when:

- Each delivery updates match state consistently.
- Legal balls and extras are handled correctly.
- Runs and wickets are tracked correctly.
- Strike changes follow the implemented cricket rules.
- Overs and innings transitions are handled correctly.
- Relevant dismissal types are represented explicitly.
- Innings termination follows the selected format.
- Chases can produce appropriate wins, ties, or losses.
- Probability distributions are valid and normalized.
- Seeded simulations are reproducible where seeded mode is implemented.
- Player skills affect outcomes in sensible directions across batches.
- Contextual modifiers influence outcomes without overpowering player ability.
- The engine does not query the database or external services for every delivery.
- Performance is measured and appropriate for the intended MVP.

### 10.3 API

The API is acceptable when:

- Invalid requests return clear structured errors.
- Valid requests return complete, renderable match results.
- Important edge cases have tests.
- The frontend does not duplicate cricket rules.
- The API remains usable independently of the frontend.

### 10.4 Product

The MVP is acceptable when:

- Users can select or configure teams using available player profiles.
- Visible player ratings are present.
- Historical player versions are supported for the initial scope.
- A match can run from start to finish.
- The interface can display the match progression and result.
- The application can be run locally using documented instructions.
- Infrastructure remains appropriate for an indie project.

---

## 11. Instructions for the AI Coding Agent

You are working on Out Engine, an indie cricket strategy and simulation game.

Treat this document as the product source of truth, while treating the existing repository as the source of truth for the current implementation state.

### Required workflow

1. Read this entire document before changing code.
2. Inspect the existing repository, dependencies, migrations, scripts, tests, and UI.
3. Summarize the current implementation and identify missing or broken parts.
4. Make a concise implementation plan.
5. Work incrementally rather than generating a massive codebase in one pass.
6. Preserve established architecture and working code.
7. Implement and verify one meaningful stage at a time.
8. Explain why each important component exists and how it fits into the architecture.
9. Provide exact terminal commands when setup or execution is required.
10. Run targeted tests after meaningful changes.
11. Run available type checks, linting, and build commands when appropriate.
12. Fix problems introduced by your changes.
13. Document assumptions, data limitations, and unresolved decisions.
14. Do not add features that are outside the agreed scope.
15. Do not claim that a feature works unless it has been implemented and verified.

### Important implementation rules

- Do not replace the entire repository without a clear reason.
- Do not choose a new frontend framework without inspecting the existing application.
- Do not treat illustrative ratings as final historical data.
- Do not claim statistical accuracy without evidence.
- Do not add every possible simulation modifier at once.
- Do not put database access in the delivery loop.
- Do not use LLM calls to decide each delivery.
- Do not build costly infrastructure for hypothetical scale.
- Do not confuse proposed technical details with confirmed product requirements.

### End-of-task report

After each implementation task, report:

- What was implemented.
- Which files changed.
- What is now working.
- Commands and tests executed.
- Whether the tests passed.
- Required environment variables or migration steps.
- Known limitations.
- The recommended next step.

The project owner is learning while building. Explanations should be practical, clear, and step-by-step rather than assuming every architectural decision is already understood.

---

## 12. Decision Log

### Confirmed decisions

| Decision | Status |
|---|---|
| Product name is Out Engine | Confirmed |
| Product is an indie cricket strategy/simulation game | Confirmed |
| 7a0 is a reference for the game concept | Confirmed |
| The simulation engine is the core differentiator | Confirmed |
| Matches should be simulated ball by ball | Confirmed |
| Live LLM calls must not determine every delivery | Confirmed |
| The simulation loop should operate in memory | Confirmed |
| The engine should be exposed through its own API | Confirmed |
| Overall player ratings should be visible | Confirmed |
| Historical player versions should be supported | Confirmed |
| Historical snapshots should be selective, not every year by default | Confirmed |
| ODI World Cups and T20 World Cups are intended snapshot sources | Confirmed |
| The Champions League is a possible additional snapshot source | Tentative |
| Cricsheet is the intended starting source for ball-by-ball data | Confirmed |
| Python and PostgreSQL are part of the intended backend/data stack | Confirmed |
| SQLAlchemy, Pandas, uv, and Alembic are part of the discussed technical direction | Confirmed |
| The product should be affordable and built incrementally | Confirmed |
| Fun and believability matter more than excessive complexity | Confirmed |

### Unresolved decisions

These must not be represented as settled requirements:

- Exact frontend framework.
- Exact hosting and deployment platform.
- Exact UI layout, colors, typography, and player-card design.
- Exact first playable cricket format.
- Exact initial competitions and data coverage.
- Final player-rating formula.
- Exact probability distributions and calibration method.
- Exact simulation API endpoints.
- Whether simulation results must stream live or can be returned as a completed match.
- Whether accounts and saved teams are required for V1.
- Whether match history must be persisted.
- Whether multiplayer, tournament modes, or monetization are required.
- Whether confidence, momentum, and fatigue are necessary in the initial simulation.
- Exact data licensing and redistribution requirements.

Inspect the existing project files before asking questions. Ask only when a decision materially changes the architecture or user experience. Otherwise, use the simplest reversible approach and document it.

---

## North-Star Test

Does Out Engine make team selection meaningful and produce a fast, entertaining cricket match whose outcomes feel believable and reflect player identity, without requiring expensive infrastructure or an overbuilt simulation system?

If a feature does not materially improve that outcome or unblock the MVP, defer it.