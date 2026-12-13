# The Itinerary Optimization Algorithm

This chapter describes the optimization component that converts a pool of
candidate places into a concrete, day-by-day, time-ordered travel itinerary. The
component replaces the earlier approach in which a large language model (LLM) was
asked to *select and order* places directly. In the present design the LLM is
responsible only for *discovery* (finding real candidate places and their
attributes) and *narration* (writing prose over an already-decided plan); the
combinatorial decision of **which** places to visit, **in which order**, and **at
what time** is delegated to a deterministic constraint-optimization solver.

The implementation lives in `src/ai_travel_agent/optimization/optw.py`
(`solve_travel_itinerary`) and `src/ai_travel_agent/optimization/utility.py`
(the scoring functions). The candidate pool and its preference-shaped scores are
assembled in `graph/nodes/planners.py` (`_build_optw_candidates`,
`route_optimizer_node`).

---

## 1. Motivation and problem framing

Travel-itinerary construction is, formally, a *selection-and-routing* problem: a
traveler has more places they could visit than time permits, each place is worth
visiting to a different degree, each consumes a different amount of time, some are
only open during certain hours, and travel between them is costly. The task is to
choose a high-value subset and sequence it within the available daily time
budgets.

This is a well-studied family in operations research known as the **Tourist Trip
Design Problem (TTDP)**, whose core mathematical model is the **Orienteering
Problem (OP)** and, for multi-day trips with opening hours, the **Team
Orienteering Problem with Time Windows (TOPTW)** (Vansteenwegen, Souffriau, & Van
Oudheusden, 2011; Gavalas, Konstantopoulos, Mastakas, & Pantziou, 2014). In the
orienteering formulation each location carries a *prize* (here: a personalized
*utility*), and the objective is to maximize the total prize collected subject to
a travel-time budget — visiting *every* location is neither required nor possible.
The "team" generalization assigns visits across several routes; we use one route
per trip day. "With time windows" adds per-location time-feasibility.

Framing itinerary construction as TOPTW yields three properties an LLM ordering
cannot guarantee:

1. **Feasibility by construction** — the produced schedule respects daily time
   budgets, opening hours, and meal times exactly, because these are hard
   constraints in the model rather than soft hints in a prompt.
2. **Determinism and reproducibility** — identical inputs yield an identical plan,
   which is essential for evaluation and for explaining decisions.
3. **Explicit, inspectable trade-offs** — the objective and constraints are
   written down, so the selection can be audited and its sensitivity to the time
   budget measured.

---

## 2. Formal model

### 2.1 Inputs and sets

Let

- $H$ — the hotel (a single depot), with coordinates $(\text{lat}_H, \text{lng}_H)$.
- $A = \{1, \dots, n\}$ — the set of candidate **attraction** nodes.
- $M$ — the set of candidate **meal** nodes (see §2.5).
- $V = \{H\} \cup A \cup M$ — all nodes.
- $K = \{1, \dots, D\}$ — the set of **days**, modeled as $D$ identical *vehicles*,
  each beginning and ending its route at $H$. $D$ is the trip length in days.

Each node $i \in V$ has:

- a coordinate pair, used to derive travel times;
- a **service (dwell) time** $s_i \ge 0$ minutes (for $H$, $s_H = 0$);
- a **time window** $[e_i, l_i]$ within the day, expressed as minutes after a fixed
  daily baseline of 09:00 (so 09:00 $= 0$, 21:00 $= 720$);
- a **utility (prize)** $u_i \ge 0$ (defined in §3);
- a Boolean **mandatory** flag (attractions the user marked as *must-have*).

All times are integer minutes offset from 09:00. The daily horizon is
$T = 720$ minutes (09:00–21:00), chosen so the evening meal window fits.

### 2.2 Travel-time matrix

Travel time between nodes $i$ and $j$ is estimated by the great-circle (haversine)
distance at a fixed urban speed of $30\ \text{km/h}$:

$$
t_{ij} = \max\!\Big(1,\ \Big\lfloor \frac{d_{\text{haversine}}(i,j)}{30/60} \Big\rfloor \Big)\quad\text{minutes.}
$$

The haversine estimate is a deterministic, dependency-free approximation used
*inside* the optimizer. After optimization, a separate node (`travel_times_node`)
refines the travel time of each chosen leg with a real road-network query (Goong
Distance Matrix), falling back to the haversine value if the API is unavailable or
returns an implausible result. The optimizer therefore selects and sequences on a
consistent approximation, while the final displayed times are road-accurate.

### 2.3 Decision variables

- $x_{ijk} \in \{0,1\}$ — 1 if the route of day $k$ travels directly from $i$ to $j$.
- $y_i \in \{0,1\}$ — 1 if node $i$ is visited (on some day).
- $a_i \ge 0$ — the arrival time (cumulative clock) at node $i$ if visited.

### 2.4 Objective and constraints (orienteering form)

The conceptual objective is to **maximize the total collected utility** net of a
small travel-time term that breaks ties toward compact routes:

$$
\max \quad \sum_{i \in A \cup M} u_i\, y_i \;-\; \lambda \sum_{k \in K}\sum_{(i,j)} t_{ij}\, x_{ijk},
$$

subject to:

1. **Depot start/end.** Every day's route starts and ends at $H$.
2. **Visit-once.** Each non-depot node is visited at most once:
   $\sum_{k}\sum_{j} x_{ijk} = y_i \le 1$.
3. **Mandatory inclusion.** For every must-have attraction $i$, $y_i = 1$.
4. **Flow conservation.** On each day, in-degree equals out-degree at every node.
5. **Time windows.** If $i$ is visited, $e_i \le a_i \le l_i$.
6. **Temporal consistency.** If day $k$ goes $i \to j$, then
   $a_j \ge a_i + s_i + t_{ij}$ (waiting is allowed, so this is an inequality).
7. **Daily time budget.** Each day's route starts no earlier than that day's
   earliest start and ends no later than that day's cutoff (§4).
8. **Meal structure.** Per day, at most one lunch and one dinner node is chosen,
   each from that day's candidate group and confined to its meal window (§2.5).

This is exactly the TOPTW: a prize-collecting, time-windowed, multi-route vehicle
problem. Visiting all attractions is not required (constraint 2 uses $\le$); the
solver *drops* low-value or time-infeasible attractions to respect the budget,
which is the defining behavior of orienteering.

### 2.5 Meals as constrained nodes

Rather than inserting meals after routing (the previous design), meals are modeled
*inside* the optimization so that meal location is chosen jointly with the route.

For each day $k$ and each meal slot $\in \{\text{lunch}, \text{dinner}\}$, the
candidate restaurants for that slot are duplicated into a fresh group of nodes
**dedicated to day $k$**. A lunch node has time window $[120, 270]$ (11:00–13:30);
a dinner node has $[540, 660]$ (18:00–20:30). Each meal group is subject to an
**at-most-one** rule: the solver may select one restaurant from the group or, if
none fits the window, none (§5 explains why this is intentionally soft).

Two model devices enforce per-day meal semantics:

- **Vehicle pinning.** Each day-$k$ meal node may only be served by vehicle $k$ (or
  left unperformed). This prevents a Day-2 lunch from being scheduled on Day 1.
- **Soft group disjunction.** The group is given a high-but-finite penalty for
  selecting fewer than one member, so the solver picks a meal whenever feasible but
  is *allowed* to skip it (paying the penalty) rather than declaring the whole
  problem infeasible.

---

## 3. The utility (prize) function

Utility is **deterministic** — computed by pure functions over a place's metadata,
with no LLM call — so the objective is reproducible and inspectable
(`optimization/utility.py`).

### 3.1 Where personalization happens

It is important to be precise about *where* the traveller's preferences enter the
system, because the utility function is **not** where free-text interests are
applied. Personalization is two-stage and occurs *before* the prize is scored:

1. **Retrieval (research stage).** The researcher agents search for candidate
   places using the traveller's interests, travel vibe, explicitly named
   must-have places, and learned cross-trip profile (these fields are injected
   directly into the researcher prompts). The candidate pool is therefore already
   shaped to the traveller's interests.
2. **Selection (human-in-the-loop).** At the HITL checkpoint the traveller marks
   each shown place as *must-have*, *interested*, or *rejected*. These verdicts
   feed the utility and the hard constraints (below).

Consequently the utility function only needs to express **generic quality** plus
the **user's explicit HITL verdict**; it does not re-weight by the raw interest
text, since the pool is already interest-relevant. (An earlier design included an
interest-overlap term, but the candidate cards carry no usable tag field — tags
are dropped at the research extraction step — so that term contributed nothing and
was removed to keep the objective honest.)

### 3.2 Attraction utility

For an attraction card $c$ with human-in-the-loop reaction
$r \in \{\text{must\_have}, \text{interested}, \varnothing\}$:

$$
u(c) = w_{\text{rating}}\cdot \widehat{\text{rating}}(c) \;+\; b(c, r),
$$

with fixed weight $w_{\text{rating}} = 8$ and

- $\widehat{\text{rating}}(c) = \text{rating}/5$ if a rating is known, else $0.5$
  (a neutral prior — unknown places are neither rewarded nor punished on quality);
- $b(c, r)$ — the HITL boost: $+60$ if must-have (or the researcher flagged the
  place as explicitly requested by the user), $+15$ if interested, $0$ otherwise.

The large must-have boost ($+60$, against a maximum rating contribution of $8$)
guarantees that user-prioritized places dominate the prize ranking and are
therefore the *last* to be dropped under time pressure, independently of the hard
mandatory constraint.

### 3.3 Restaurant utility

A restaurant candidate is scored purely on quality, since dish/cuisine preferences
are already applied when the restaurant pool is searched at the research stage:

$$
u_{\text{rest}}(c) = 8\cdot \widehat{\text{rating}}(c).
$$

### 3.4 Mapping HITL reactions into the model

The candidate pool fed to the solver is the **full discovery pool** (every place
found during research), shaped by the HITL reactions (`_build_optw_candidates`):

| HITL reaction | Effect in the model |
| --- | --- |
| *rejected* | excluded from the candidate set entirely |
| *must-have* | `mandatory = True` (hard inclusion) **and** $+60$ utility |
| *interested* | optional, $+15$ utility |
| no reaction | optional, rating-only utility |

Feeding the *full* pool — not only the places the user reacted to — lets the solver
fill otherwise-idle time with good unreacted candidates, while the human's explicit
verdicts shape what is mandatory, excluded, or boosted.

---

## 4. Daily time budgets

Two day-specific constraints make the schedule realistic:

- **Day-1 arrival.** When the traveler arrives by flight or road, Day 1 cannot
  begin at 09:00. The earliest start of vehicle 1 is set to the arrival time plus a
  friction buffer (airport transfer, check-in). Derived from the transport research
  result.
- **Final-day departure.** The trip type determines the last day's cutoff. A
  *days-and-nights* trip (with a hotel checkout) caps the final day around noon; a
  *full-days* trip allows the final day to run into the evening like any other.

These map onto the time dimension's `Start` (day 1) and `End` (final day) cumulative
variables.

---

## 5. Realization in OR-Tools

The model is solved with Google OR-Tools' constraint-programming routing library
(`pywrapcp`). The mapping from the formal model to the routing API is as follows.

### 5.1 Vehicles, depot, arc cost

`RoutingIndexManager(num_nodes, D, 0)` creates $D$ vehicles (one per day) sharing a
single depot at node index 0 (the hotel). The arc-cost callback returns
$s_i + t_{ij}$ (service time of the origin plus travel to the destination), and is
registered as the cost of every arc. Minimizing arc cost realizes the
$-\lambda \sum t_{ij}$ travel term of the objective.

### 5.2 Prize collecting via penalized disjunctions

OR-Tools expresses "a node may be skipped" through `AddDisjunction([i], p_i)`: if
node $i$ is left unvisited, the objective pays penalty $p_i$. The solver minimizes
*arc cost plus dropped-node penalties*. Setting

$$
p_i = \lfloor u_i \cdot 1000 \rfloor
$$

makes dropping a high-utility node expensive and dropping a low-utility node cheap.
Minimizing $\sum_i p_i (1 - y_i)$ is equivalent to maximizing $\sum_i u_i y_i$ — so
the penalized-disjunction formulation is the OR-Tools idiom for the orienteering
objective. The scale factor $1000$ keeps penalties as integers (the solver works in
integer arithmetic) while preserving the utility ordering.

**Mandatory attractions** receive *no* disjunction. A node with no disjunction
cannot be dropped, so the solver must route through it — this is the hard
$y_i = 1$ constraint for must-haves.

### 5.3 The time dimension

`AddDimension(transit, slack_max = T, capacity = T, fix_start_cumul_to_zero = False, "Time")`
creates a per-vehicle cumulative clock bounded by the daily horizon $T = 720$. The
cumulative variable `CumulVar(i)` is the arrival time $a_i$.

- **Attraction and meal windows** are imposed with
  `CumulVar(i).SetRange(e_i, l_i)`.
- **Day-1 delayed start**: `CumulVar(Start(1)).SetRange(\text{day1\_start}, T)`.
- **Final-day cutoff / evening anchoring** (see §5.5): a range on
  `CumulVar(End(D))`.

A large slack maximum ($T$, not a tight value) is required because a legitimately
short route — say a single attraction plus lunch and dinner — must be able to
*wait* several hours between the lunch window and the dinner window. A tight slack
cap would make that waiting infeasible and force the solver to drop a meal.

### 5.4 Per-day meal pinning

Each day-$k$ meal node is confined to vehicle $k$ by constraining its vehicle
variable to the set $\{k, -1\}$, where $-1$ is OR-Tools' "unperformed" sentinel:

```
routing.VehicleVar(idx).SetValues([day, -1])
```

Keeping $-1$ in the allowed set is essential: it preserves the node's ability to be
*skipped*. Dropping $-1$ would force the node to be visited, defeating the soft
meal rule. (The more direct API `SetAllowedVehiclesForIndex` is unusable in the
installed OR-Tools build due to a binding defect; `VehicleVar.SetValues` is the
equivalent working constraint.)

Each per-day meal group then gets a soft disjunction with maximum cardinality one:

```
routing.AddDisjunction(group_indices, MEAL_PENALTY = 300_000, 1)
```

The cardinality bound of 1 enforces "at most one meal in this slot"; the finite
penalty enforces "prefer to include one" while permitting a skip when no candidate
fits the window (e.g. a late Day-1 arrival past the lunch window). `MEAL_PENALTY`
($3\times10^5$) is set well above any single attraction's drop penalty (the maximum
attraction utility is $\approx 130$, giving a penalty $\approx 1.3\times10^5$), so
meals are preferred over keeping a marginal attraction, yet remain skippable when
genuinely infeasible.

### 5.5 Cross-day evening anchoring

Because all vehicles share one time dimension and the solver only minimizes cost,
an interior day's `End` cumul could otherwise slide arbitrarily early ("the day is
done by mid-afternoon"), which both truncates that day before the dinner window and
compresses the next day's start — starving meals across days. To prevent this, when
dinner is requested every **non-final** day's `End` is anchored into the evening,
`CumulVar(End(k)).SetRange(660, T)`. The **final** day is handled separately:

- if the final day has an early checkout (cutoff $< T$), its `End` is capped at the
  cutoff and dinner is *not* forced (the soft dinner node is simply skipped);
- otherwise the final day is anchored into the evening like the others, so its
  dinner remains reachable.

This split resolves an important interaction: forcing every day (including the last)
to end in the evening conflicts with a noon checkout and makes days-and-nights trips
infeasible; anchoring only non-final days, and giving the final day a checkout-aware
rule, keeps both trip types feasible.

### 5.6 Search

The first solution is built with the `PATH_CHEAPEST_ARC` heuristic; the solver then
improves it with local search under a 30-second time limit. The result is read back
by walking each vehicle's route from `Start(k)` to `End(k)`, emitting an ordered
list of stops with their solved arrival clocks. Each stop is tagged `depot`,
`hotel_return`, `lunch`, `dinner`, or a plain attraction, which downstream nodes use
to render the itinerary.

### 5.7 Outputs (diagnostics)

Besides the per-day ordered "backbone," the solver returns diagnostics used for
evaluation: the list of `selected` and `dropped` place names, the `total_utility`
collected (the sum of $u_i$ over selected nodes), and `meals_selected`. These feed
the deterministic optimization metrics (collected utility, meal time-window
violation rate, preference adherence) reported in the evaluation.

---

## 6. Robustness: graceful handling of over-selection

A user may mark more must-have attractions than physically fit (e.g. eleven
mandatory sights, several an hour apart, in a two-day trip). Because mandatory nodes
cannot be dropped, the model is then genuinely infeasible and the solver returns no
solution. Rather than failing the whole pipeline, `route_optimizer_node` applies a
**fallback** (`_solve_with_fallback`): on an infeasible solve where mandatory nodes
were present, it demotes every mandatory attraction to optional (soft) and re-solves
once. Demoted must-haves keep their large $+60$ utility boost, so they retain the
highest drop penalties and are dropped *last* — the solver still honors user
priorities as far as time allows, but now always returns a feasible itinerary. Only
if the retry also fails (or there were no mandatory nodes to relax) does the node
surface an error.

---

## 7. Algorithm summary

```
Input:  hotel H; candidate attractions A (with utility, mandatory flag, window,
        duration); per-day meal candidate pools; D days; day-1 arrival;
        final-day cutoff.
Output: per-day ordered, timed backbone of stops; diagnostics.

1.  Build node list: depot H, then attractions, then per-day duplicated meal nodes.
2.  Compute integer haversine travel-time matrix at 30 km/h.
3.  Create D vehicles, depot 0; arc cost = service(i) + travel(i,j).
4.  Add a Time dimension over [0, 720]; set each node's time-window range.
5.  Anchor non-final days' End into the evening (if dinner requested);
    set day-1 delayed start; set final-day End by checkout-aware rule.
6.  For each per-day meal group: pin nodes to that day's vehicle (keeping the
    unperformed sentinel) and add a soft at-most-one disjunction (MEAL_PENALTY).
7.  For each optional, non-meal attraction: add a disjunction with
    penalty = round(utility * 1000). Mandatory attractions get no disjunction.
8.  Solve (PATH_CHEAPEST_ARC + local search, 30 s limit).
9.  If infeasible and mandatory nodes were present: demote all mandatory to
    optional and re-solve once (fallback).
10. Read each vehicle's route into an ordered backbone; compute diagnostics.
```

---

## 8. Complexity, parameters, and assumptions

**Complexity.** The underlying TOPTW is NP-hard, so an exact optimum is not sought.
OR-Tools constructs a feasible solution heuristically and improves it within a fixed
30-second budget; for the problem sizes here (one hotel, on the order of 10–30
attractions, a handful of restaurants per slot, 1–5 days) this reliably yields
high-quality schedules well within the time limit.

**Key parameters.**

| Symbol / constant | Value | Role |
| --- | --- | --- |
| Daily horizon $T$ | 720 min (09:00–21:00) | upper bound on each day's clock |
| Lunch window | [120, 270] (11:00–13:30) | meal feasibility |
| Dinner window | [540, 660] (18:00–20:30) | meal feasibility |
| Travel speed | 30 km/h | haversine time estimate |
| Utility weights | rating 8, must-have $+60$, interested $+15$ | prize shaping |
| `UTILITY_PENALTY_SCALE` | 1000 | utility → integer drop penalty |
| `MEAL_PENALTY` | 300 000 | soft meal inclusion strength |
| Solver time limit | 30 s | search budget |

**Assumptions and limitations.**

- A **single base** (one hotel/depot); multi-base trips that require relocating and
  sleeping elsewhere (e.g. an island sub-trip) are out of scope.
- Travel time inside the optimizer is a **haversine estimate**; real road times are
  applied afterward to the chosen legs, so a selected route is route-feasible in
  practice but the *selection* is made on an approximation.
- **Opening hours** are modeled coarsely (day vs. night windows where known); finer
  per-venue hours are not always available.
- Utility **weights are fixed and hand-chosen** to encode a priority ordering
  (must-have $\gg$ rating); the absolute values are heuristic rather than learned or
  tuned, and a dedicated weight-sensitivity analysis is left to future work.

---

## 9. Worked illustration

Consider a two-day, full-days trip with one must-have sight (a museum), several
optional attractions of varying utility scattered across the city, and four lunch
and four dinner restaurant candidates. The solver:

1. Forces the museum into one of the two days (mandatory, no disjunction).
2. Fills each day up to its evening anchor with the highest-utility attractions that
   fit the route and the daily budget, dropping distant low-utility ones (their
   small penalties are cheaper than the detour).
3. Places exactly one lunch (11:00–13:30) and one dinner (18:00–20:30) per day, each
   chosen to sit naturally on that day's route, from the day's pinned candidate
   groups.
4. Returns a per-day ordered backbone with solved arrival times, plus diagnostics
   (selected/dropped places, total utility, meals selected).

The LLM planner then writes descriptions and section prose over this fixed
backbone, without adding, dropping, or reordering any stop.

---

## References

- Vansteenwegen, P., Souffriau, W., & Van Oudheusden, D. (2011). *The orienteering
  problem: A survey.* European Journal of Operational Research, 209(1), 1–10.
- Gavalas, D., Konstantopoulos, C., Mastakas, K., & Pantziou, G. (2014). *A survey
  on algorithmic approaches for solving tourist trip design problems.* Journal of
  Heuristics, 20(3), 291–328.
- Vansteenwegen, P., Souffriau, W., Vanden Berghe, G., & Van Oudheusden, D. (2009).
  *Iterated local search for the team orienteering problem with time windows.*
  Computers & Operations Research, 36(12), 3281–3290.
- Google OR-Tools, *Routing / constraint-programming solver* documentation
  (penalties and disjunctions; dimensions and time windows).
