# SysML v2 → sismic: construct mapping

How each SysML v2 state-machine construct is translated into an executable
[sismic](https://sismic.readthedocs.io/) statechart, and how a top-level
`part` usage becomes a coordinated system of statecharts (Section 5).

## Logical event delivery

Execute generated statecharts with `sysmlc_quake.runtime.Interpreter` (also
exported as `sysmlc_quake.Interpreter`). The CLI, standalone runner and part
coordinator use this executor. Artifacts retain Sismic's YAML schema: load
them with `sismic.io.import_from_yaml`, make any generated Python companion
module importable, then construct the Quake interpreter. A versioned preamble
comment survives serialization. The preamble rejects stock Sismic execution
so an exported artifact cannot silently acquire different delivery semantics.
Artifacts produced before this runtime contract must be regenerated; the Quake
executor rejects artifacts without the versioned metadata. `logical_tag` and
`activation_tag(state)` expose diagnostic logical positions. `next_event_time()`
returns the next scheduled elapsed time without scanning the whole queue;
`pending_times()` returns the full remaining schedule.

An arrival position is `(elapsed_seconds, microstep)`. Numeric timestamp
equality alone does not imply a tie. `queue("First", "Second")` offers ordered
occurrences; `queue_at(1.0, 0, "First", "Second")` explicitly offers a tie.
`queue_at(1.0, 1, "Go")` offers a later arrival without advancing elapsed time.
Use the artifact's `resolve_external` and `payload_event` helpers for named
channels and payloads, just as with ordinary `queue`. A queued `Event` delay
is relative to the host clock; an explicit `queue_at` position is absolute
and takes precedence over any delay field in the event.

The host must finish offering all occurrences at a logical position before
executing that position. It cannot retroactively add an arrival before the
interpreter's `logical_tag`. For direct interpreter use, `execute`/`execute_once`
process available work up to the supplied clock reading, inclusively. If the caller
jumps that clock forward, overdue work runs chronologically at its original
logical time. Automatic work settles there before advancing to the next
arrival. The interpreter's `time`, action/guard time reads, state entry times
and newly armed timer deadlines all use that logical reading; the caller's
clock is never rewound. Thus a timer at 1 s can enter B before an arrival at
1.5 s even if the caller first executes at 2 s. Initialization runs at the
clock reading captured when the interpreter was constructed. Neither path
requires an epsilon delay for zero-time internal work.

Coordinated execution owns its shared clock. Advance through
`PartSystemCoordinator.run(until=...)` or `run_to_quiescence(..., until=...)`.
At entry, non-final interpreters must agree with the shared clock reading;
an external clock jump is rejected before any model action or guard runs.
Coordination steps to scheduled times and settles inclusive `until` boundaries
before returning, so repeated bounded calls remain valid. A step cap can pause
a round before every part observes an internally advanced time: the coordinator
records that continuation, which may resume only at the same clock reading.
This keeps routing at the sender's execution time without defining new
cross-part microstep ordering. Direct catch-up is not a system-wide scheduler.
`until` is an upper bound, not a command to advance an idle system: if no
scheduled work remains, a coordinated run returns `QUIESCENT` without changing
the clock. Offer a future host input with `queue_at` or a delayed `Event`
before running. For example, `queue_at(5, 0, "Go")` followed by a run bounded
at 5 delivers Go at 5; a bounded run with an empty queue does not move to 5.

During catch-up, observers read `interpreter.time` or `MacroStep.time` for the
logical execution reading. The caller clock still holds the horizon. Sismic
`bind()` and custom listeners that forward events through another interpreter's
`queue()` use that receiver's caller clock; they do not establish chronological
cross-interpreter delivery during catch-up.

The target activation of a transition starts one microstep after departure.
Startup enters the initial configuration at microstep zero. An input may be
accepted at its source activation's start position. Its original position
and eligible activation identities survive delayed processing, so an input
offered with A's departure cannot later trigger newly entered B or a fresh
activation of A. Nested and independent parallel source activations use the
same identity check; this does not implement a general subtree-retention
policy.

At a real tie, enabled signal and timer alternatives at one source compete
by declaration order. Earlier false guards permit later enabled alternatives.
Selection uses Sismic's existing same-event hierarchy and parallel conflict
rules. Input FIFO order is preserved and is never reinterpreted as a tied
batch. Two tied payloads enabling the same declaration raise a diagnostic;
their ordering has no supported contract. Trace order among declined tied
occurrences is not a modeled ordering guarantee.
Parent-only signal retention below gives descendant offers precedence in a
contended subtree. Other cross-source ties generally follow insertion order,
including when internal timers are armed. Specify distinct arrival positions
when that order matters.
Declining a false-guard head in insertion order can also change the result of
unsupported cross-source ties: a later effect may enable a guard at another
still-active source, but the already declined occurrence is not retried.

Own-port sends arrive at a later logical position than their sending phase.
An exit/effect send may arrive with target entry; an entry send arrives after
that activation position. Payloads are sampled when the send executes. The
executor records the phase while action code runs, because Sismic can report
an `event sent` notification after entry even for an effect send. Sequential
own sends within a transition and its initial-child settlement retain execution
order, including parent/child entry sends. Independent transitions at one tag
each begin delivery after their own sending phase. This does not
define a cross-target repeated-send collision policy or a queue-capacity limit.
An automatic transition at a state's activation starts a separate send sequence.
An entry send and its immediately following completion-effect send can therefore
tie at delivery; if both enable the same declaration, the unordered-payload
diagnostic applies. Ordering across those sequences remains outside this claim.

Declined events are consumed once; stale timers cannot target a new source
activation. General busy-subtree settlement, queue capacity, repeated-send
collisions and competing parallel departures remain separate policies.
This runtime change does not establish a new parallel initialization order.

## Support at a glance

Status of the constructs discussed here, implemented and planned. **Done**:
implemented within the stated boundaries, not a claim of full SysML or
[shared execution-policy](https://github.com/glacier-project/sysmlc/blob/main/docs/journal/execution-policy.md)
conformance. **Done, to refine**: implemented, with a known gap detailed in the
section's Limitation callout.
**Feasible, not covered**: a mapping exists but needs a
`sysmlc-core` change (Section 6); meanwhile the construct is rejected with
`UnsupportedConstructError`, never dropped. **UNFEASIBLE**: no faithful
sismic mapping exists; the construct stays rejected and the reason is in
"Stays rejected" (Section 7).

YAML excerpts show the construct under discussion; they omit unrelated
imports and the leaf-entry selection variables explained in Section 3.3.

| Construct                                                            | Status                | Notes                                                                                                                                                                                                               |
| -------------------------------------------------------------------- | --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `state def` → statechart                                             | **Done**              |                                                                                                                                                                                                                     |
| `entry; then X` → `initial`                                          | **Done**              | only direct substate targets are supported; qualified targets are rejected (see the qualified-target row)                                                                                                           |
| `first start then X` → `initial`                                     | **Done**              | only direct substate targets are supported; qualified targets are rejected (see the qualified-target row)                                                                                                           |
| qualified initial target (`then a.b`)                                | Feasible, not covered | rejected today; synthetic `_init` child plus an eventless transition (Section 6)                                                                                                                                    |
| leaf `state` → basic state                                           | **Done**              |                                                                                                                                                                                                                     |
| composite `state` → nested state                                     | **Done**              |                                                                                                                                                                                                                     |
| `parallel` → orthogonal state                                        | **Done**              |                                                                                                                                                                                                                     |
| `then done` → final state                                            | **Done**              |                                                                                                                                                                                                                     |
| attribute value → `preamble`                                         | Done, to refine       | literal constant bindings admitted; unsupported bound expressions and assignments to bound features rejected                                                                                                        |
| composite attribute → generated dataclass                            | Done, to refine       | fields materialized individually; whole-value bindings rejected                                                                                                                                                     |
| bare `transition first A then B`                                     | **Done**              |                                                                                                                                                                                                                     |
| transition into a nested state (`then running.hot`)                  | Conditional           | build rejects a target that skips the declared initial child of a freshly entered sequential composite; a transition between children of a retained parent follows its target                                       |
| transition spellings (`then X;`, `accept E then X;` in a state body) | **Done**              | `then X;` and `accept E then X;` in a state body are supported                                                                                                                                                      |
| standalone `first A then B;` succession                              | Feasible, not covered | rejected today; an eventless transition `A -> B` (Section 6)                                                                                                                                                        |
| `accept E [via port]` (signal) → `event`                             | **Done**              | concrete type channels support conforming subtypes; same-source competing signals use declaration order; `via` guards on the receiving port                                                                         |
| `if` guard → `guard`                                                 | **Done**              | automatic leaf guards are evaluated once on entry, before time/change events; eligible alternatives use declaration order                                                                                           |
| `accept reading : E` payload → `_sysmlc_payload_of(event)`           | **Done**              | field references and the whole payload read the generated payload object carried in the event's dedicated data key                                                                                                  |
| `accept after` (time)                                                | **Done**              | one-shot delayed `_tick_*` event armed on entry; composes with `if` guards and self-loops                                                                                                                           |
| `accept at` (time)                                                   | **Done**              | one-shot delayed `_tick_*` event using `_d_* = instant - time`; past instants do not fire                                                                                                                           |
| `accept when` (change)                                               | UNFEASIBLE            | UNFEASIBLE as an exact change event, but it still builds and runs as an approximation: an armed flag plus consumer transition, sampled once per macro step (Section 7)                                              |
| `entry`/`exit` actions                                               | Done, to refine       | inline and reusable finite bodies supported                                                                                                                                                                         |
| `do` action (terminating body)                                       | **Done**              | ongoing bodies (`accept`, loops) rejected (Section 7)                                                                                                                                                               |
| transition effect → `action`                                         | Done, to refine       | inline and reusable finite bodies supported                                                                                                                                                                         |
| `send` → `send(...)`                                                 | **Done**              | `to <own port>` raises an internal event; a standalone `via` send is dropped with a warning (no connection); other `to` receivers rejected                                                                          |
| library function calls                                               | **Done**              | `NumericalFunctions::{abs,max,min}` and `TrigFunctions::{sin,cos,tan}` in expression positions                                                                                                                      |
| native scalar calculations                                           | **Done**              | Helpers use current arguments and resolve named result projections in their owning activation (Section 4.6).                                                                                                        |
| external `calc def` calls via `--python`                             | **Done**              | state definitions and part systems, on build and run; build copies the Python module beside each generated artifact group                                                                                           |
| enum literals → generated `Enum` / projected values                  | **Done**              | a plain literal is a member of a generated `Enum` class; a valued literal emits its declared value; structured enumerations rejected                                                                                |
| referenced / performed actions                                       | Finite scalar subset  | Direct references, typed action usages and nested performances expand at their execution sites (Section 4.2).                                                                                                       |
| `assert constraint` in a state                                       | **Done**              | asserted constraint usages become sismic `invariants`, checked while the state is active                                                                                                                            |
| `assert constraint` on a transition                                  | Feasible, not covered | rejected today; maps to sismic `Transition.invariants`, checked around the firing (Section 6)                                                                                                                       |
| exhibit / entry point                                                | Feasible, not covered | selecting an exhibited state usage as the build element; `-e` on an exhibit (`PartMulti::Rig::plant`) fails with "state definition ... not found"; part systems already resolve each part def's exhibit (Section 5) |
| submachine reuse (`state s1 : Sub;`)                                 | Feasible, not covered | a state usage typed by a `state def`; rejected, since flattening it to a leaf would lose the def's whole content                                                                                                    |
| ongoing `do` activities                                              | UNFEASIBLE            | sismic runs to completion; no suspendable action exists (Section 7)                                                                                                                                                 |
| part systems (multi-machine)                                         | **Done**              | one interpreter per part instance (or per exhibit of a multi-exhibit part) on a shared clock; `interface` routes `via` sends point-to-point (Section 5)                                                             |

## How to read this

- **Each pair** shows the SysML input first, then its emitted YAML, with a one-line rule alongside.
- A ***Why*** line (italic) explains a mapping that isn't obvious.
- A **Boundary** callout (blockquote, ⚠️) marks a construct the generator
  deliberately **rejects** (fail-loud) rather than emit something unfaithful.
- A **Limitation** callout (blockquote, ⚠️) marks a construct the generator
  **accepts and emits**, but whose translation is **imperfect** in some cases: a
  known gap to refine, not a rejection.
- A ***Spec:*** tag cites the clauses the construct's SysML semantics come from,
  in the OMG specifications: [KerML](https://www.omg.org/spec/KerML/) v1.0
  Beta 4 and [SysML v2](https://www.omg.org/spec/SysML/) v2.0 Part 1.

Every rule is a real **SysML input → emitted YAML output** pair, drawn from the
sm-examples corpus and its generated `output/sismic/` artifacts.
Generate a statechart's YAML/PlantUML with `sysmlc quake build sm-examples/<example> -e <StateDef> -o output/sismic/<example>` (omit `-e` when the example declares a single state def).

## The statechart at a glance

**What a sismic statechart gives you:**

- a `name`, an optional `preamble` (Python run once to define the context: its
  variables and classes), and a single `root state`
- **states** form a tree. The generator uses four of sismic's state kinds:
  - **basic**: a leaf
  - **composite**: nested, with an `initial` substate
  - **orthogonal**: `parallel` regions, all active at once
  - **final**
- every state can run code `on entry` and `on exit`
- **transitions** carry up to three optional parts: an `event` (trigger), a
  `guard` (boolean condition), and an `action` (effect)
- **built-ins** for guards and actions: `after(seconds)` in guards, and
  `send("Event", key=value, delay=D)` in actions (payload fields readable in
  guards as `event.key`; with `delay`, a one-shot event delivered `D` time
  units later)
- **execution** is run-to-completion: each *macro step* consumes at most one
  event and runs every transition it triggers, plus stabilization (entering
  initial substates), until the configuration is stable. Within a step, sismic
  orders transitions:
  - **eventless** before **event-triggered**
  - **internal** events (raised by `send`) before **external** ones (from the host)
  - **inner-first**: deeper source states before outer ones
  - higher **priority** among transitions leaving the same state

The translation works on two levels at once. **Structure** is the state tree
(the `state def` with its states and transitions). **Emitted code** is SysML
expressions and actions turned into Python source strings placed into sismic's
`guard`, `action`, `on entry`, `on exit`, and `preamble`.

A small but representative machine makes the shape concrete (a purpose-built
showcase; every other pair in this doc comes from the corpus). It has an
attribute, an entry into a nested composite, an accepted event, a guarded exit,
and a final state:

```sysml
item def Start;

state def Machine {
    attribute cycles : Integer := 0;

    entry; then idle;
    state idle;
    state running {
        entry; then warming;
        state warming {
            entry assign cycles := cycles + 1;
        }
        state ready;
        transition first warming then ready;
    }

    transition first idle accept Start then running;
    transition first running if cycles > 0 then done;
}
```

```yaml
statechart:
  name: Machine
  preamble: cycles = 0
  root state:
    initial: idle
    name: Machine
    states:
    - name: idle
      transitions:
      - {event: Start, target: running}
    - initial: running::warming
      name: running
      states:
      - name: running::warming
        on entry: cycles = cycles + 1
        transitions:
        - {target: running::ready}
      - {name: running::ready}
      transitions:
      - {guard: cycles > 0, target: done}
    - {name: done, type: final}
```

Every construct here is detailed below: the `attribute` becomes the `preamble`,
`accept` an `event`, `if` a `guard`, `then done` a `final` state, and `running`
a nested composite state.

______________________________________________________________________

## 1. States

### 1.1 `state def` → statechart root state

*Corpus: `sm01-helloworld`*

*Spec: SysML 7.18.1 (states overview), 7.18.2 (state definitions and usages)*

A `state def` becomes a sismic statechart. Its name appears twice: as the statechart
`name` and the `root state` name. The root is a **composite** state (an
**orthogonal** state when the def is `parallel`, Section 1.5).

```sysml
state def Machine { ... }
```

```yaml
statechart:
  name: Machine
  root state:
    name: Machine
    # initial, states, ...
```

*Why:* a sismic statechart is a single tree under one `root state`, so the def,
as the whole machine, maps to that root. It is **composite** because it holds
substates: a state's kind comes from whether it has children, so the inner
childless `idle`/`running` are basic leaves.

### 1.2 `entry; then X;` → the root's `initial`

*Corpus: `sm01-helloworld`*

*Spec: SysML 7.18.1, 7.18.2 (entry action and target succession); KerML 9.2.11.1
(state performances)*

In SysML, `entry` is the action a state runs when it is entered, and `then idle`
is a succession from it to `idle`. Here the `entry` action is empty, so
`entry; then idle;` carries no behavior and simply makes `idle` the first
substate to become active. It maps to the composite state's `initial`.

```sysml
state def Machine {
    entry; then idle;
    state idle;
    ...
}
```

```yaml
root state:
  initial: idle
  name: Machine
  # ...
```

*Why:* `entry` is the state's **entry action** slot, not a separate node; here
it is simply empty, so `entry; then X;` only selects the initial substate. Given
a body, the same slot runs code on entry (`entry action` / `entry assign`,
Section 4), and it can carry a body and a `then` together.

> ⚠️ **Boundary:** the initial target must currently be a simple state name.
> Qualified-name targets that reference nested states are rejected.
> This is a coverage gap.

### 1.3 `first start then X;` → the root's `initial`

*Corpus: `sm01-helloworld`*

*Spec: SysML 7.18.1, 7.18.2 (entry action and target succession); KerML 9.2.11.1
(state performances)*

SysML provides an alternative spelling for selecting the first active substate:
`first start then idle;`. The `start` performance represents the activation of
the enclosing state, and the succession to `idle` makes that substate become
active first. This carries the same meaning as `entry; then idle;` and maps to
the composite state's `initial`.

```sysml
state def Machine {
    first start then idle;
    state idle;
    ...
}
```

```yaml
root state:
  initial: idle
  name: Machine
  # ...
```

*Why:* every SysML state has an implicit `start` performance.
`first start then X;` expresses the transition from this default initial point to the actual first substate `X`.

> ⚠️ **Boundary:** the initial target must currently be a simple state name.
> Qualified-name targets that reference nested states are rejected.
> This is a coverage gap.

### 1.4 leaf `state` → basic state

*Corpus: `sm01-helloworld`*

*Spec: SysML 7.18.2 (state definitions and usages)*

A leaf `state` (one with **no substates**) becomes a **basic** state. It may
carry a body of `entry`/`do`/`exit` actions. With no actions it is a bare
`{name: ...}`; with actions, the basic state carries `on entry`/`on exit`
(Section 4).

```sysml
state running;
```

```yaml
- {name: running}
```

### 1.5 composite `state X { ... }` → nested composite state

*Corpus: `sm08-nested-composite`*

*Spec: SysML 7.18.1 (state decomposition), 7.18.2 (state definitions and
usages)*

In SysML, a composite state is a `state` **with substates**: its body nests them,
a default entry, and inner transitions, so it is a state machine inside a state. It
becomes a nested **composite** state with its own `initial` (its entry-selected
substate) and `states`; like a leaf, it also carries any `entry`/`do`/`exit`
actions of its own as `on entry`/`on exit` (Section 4). Composites nest
arbitrarily deep, and each state's name is its **full path from the def**, joined
with `::`.

State paths retain their SysML spelling, including unrestricted names such as
`'S1.1'`. Generated Python counters, timer events, and trigger/completion flags
use separate identifiers: punctuation becomes underscores, and collisions gain
numeric suffixes. Runtime state configurations and timer source metadata retain
the original state paths.

```sysml
state def MachineNested {
    entry; then idle;
    state idle;
    state running {
        entry; then warming;
        state warming;
        state hot;
        transition first warming then hot;
    }
    ...
}
```

```yaml
- initial: running::warming
  name: running
  states:
  - name: running::warming
    transitions:
    - {target: running::hot}
  - {name: running::hot}
```

On ordinary entry to a nested sequential state with no initial route, Quake
selects the first directly declared child. An explicit target can select
another child in that case. When entering a fresh sequential composite with
an unconditional initial succession, the requested branch must agree with the
declared initial child. In the example above, a transition from `idle` to
`running.warming` is supported. A transition from `idle` to `running.hot`
fails at build time because `running.entry` selects `warming`. The transition
from `warming` to `hot` inside the active `running` state proceeds normally.
Guarded initial routes are unsupported. Sequential machine roots require an
explicit initial route.

*Why:* each nested state's sismic name is its full parent chain, not just its
own identifier: `warming` inside `running` is named `running::warming` (and
`running::warming::low` one level deeper). That keeps state names unique when two
composites reuse the same identifiers, like `groupA::active` vs `groupB::active`.

### 1.6 `parallel` → orthogonal state

*Corpus: `sm09-parallel`*

*Spec: SysML 7.18.1 (parallel states), 7.18.2 (the `parallel` keyword)*

In SysML, the `parallel` keyword marks a state whose substates are **concurrent
regions**, all active at once, instead of one-at-a-time substates. It applies to
a whole `state def` (a parallel root) and to a nested `state X` alike. Either
becomes an **orthogonal state**: its regions are listed under `parallel states`,
and each region is itself a composite state with its own `initial`. Like other
states, an orthogonal state can also carry its own `entry`/`do`/`exit` actions as
`on entry`/`on exit` (Section 4).

Quake uses declaration order to initialize shared data on parallel entry
(execution profile P01). For example, suppose two regions append 1 and 2 to
a shared sequence on entry and their initial children append 3 and 4. The
sequence is 1234. Swapping the two region declarations gives 2143, even if
the state names stay the same.

When a parallel state enters its default configuration, the Quake interpreter
enters its direct regions in declaration order. Each runs its own entry and
finite `do` before an initial descendant enters. It then visits the regions' initial subtrees
in declaration order, applying the same rule at each nested parallel state.
The YAML preamble records each parallel state's ordered region names, so
importing a statechart preserves the entry order even when Sismic reconstructs
its child lists in a different order.
Actions, including sends and timer arming, execute on the state that owns them.
Ordinary transition selection resumes once the initial configuration is stable.
This profile choice orders initialization where effects are observable.
SysML permits concurrent regional progress, and independent state notifications
can interleave across targets.

One signal transfer to a machine can be accepted at most once in its shared
dispatch scope (P56, KerML 9.2.11.1). When multiple active regions can accept
the delivery, Quake chooses the first eligible region in declaration order
(execution profile P06). For example, if both `left` and `right` can accept
`Go`, declaring `right` first lets it advance while `left` stays active. A
failed guard leaves the offer available to a sibling. An enclosing state's
transition can accept when all eligible descendants decline. For a single
offer the interpreter stops evaluating signal guards once a source accepts,
including when its transition exits the parallel state. Quake checks for
ambiguity among the enabled transitions at the selected source. Each
subsequent delivery and each receiving machine makes its own choice.

When distinct occurrences at the same logical tag compete at a common source,
Quake first evaluates candidates for the tied occurrences to resolve declaration
priority and diagnose unordered payloads. In that case it can evaluate a guard
in a region that ultimately stays active. Only the winning transition executes
its effect.

A transition that leaves a parallel state uses declaration order for its exits
too (execution profile P02). Sismic still selects which states exit; Quake only
orders them. The transition's source and its active substates exit first,
innermost first. The remaining states then exit region by region in
declaration order, each region's active subtree innermost first, and every
parent after its children. For example, let regions r1 and r2 hold active
leaves a and b, the region exits append 2 and 4 to a shared value, and the
parallel state's exit append 5. A departure of the parallel state exits a, r1,
b, r2 and then the parallel state, giving 245. Swapping the two declarations
gives 425; renaming the regions changes nothing. A transition from b that
escapes the parallel state exits b first, then a, r1, r2 and the parallel
state. Sismic's own order exits deeper states first and regions in reverse
declaration order, and changes after a YAML import. The ordered region names in
the preamble give built and imported statecharts the same order.

A parent departure interrupts any unfinished regions (deviation D3) and cleans
them up in this order. Its guard is evaluated once, before any exit, and a false
guard exits nothing. A region that has already finished is not exited again;
reentering the parallel state activates its regions afresh. Sends from exit
actions are queued in exit order. An escape's effect runs after its source
and the source's active substates exit, and before the other exits (Section
4.4).

An explicit transition to a region's own `done` makes that region ready to
exit (execution profile P03/P04). At each automatic round, Quake applies
all selected transitions and their initial descents before running the
ready siblings' exit actions in declaration order. If a later-declared region
finishes one automatic transition earlier, it exits in that earlier round,
even at the same clock reading. Its siblings continue running.

Separate inputs already queued at one logical tag can also complete sibling
regions together. Quake dispatches those occurrences sequentially. Once a
region reaches its final state, its exit can wait for the other tied inputs.
An enabled automatic round starts a new checkpoint. A false automatic guard
leaves the checkpoint open.

**Settlement for parent-only signals (P21).** When a signal has one eligible
source, a composite or parallel state, Quake admits the eligible descendant
inputs already offered at its logical tag before dispatching that signal.
This applies even when the signal was queued first. An unrelated input
earlier in the tie keeps its position relative to the descendant offers.
The interpreter retains
the original occurrence while those offers and their selected finite entries,
automatic transitions and natural exits finish. A declined child offer or a
cancelled timer retires its obligation. For example, suppose the first and
second region exits append digits 1 and 2. Queue B, Stop, A at one tag, where
B and A finish the second and first region respectively. Both exits run in
declaration order and Stop reads 12 once. An A at a later microstep stays
queued and cannot contribute its write to that read.

The parent evaluates its alternatives at release, using the original payload
and eligible activation. Its actions and sends run at the release position.
A false guard retires the occurrence. Leaving the original parent prevents
delivery on reentry. A future timer, a waiting child or receipt of a subsequent
own-port send does not extend the wait. Nested holds release inside-out. A
step cap preserves a pending hold, including during an automatic cycle.

One occurrence can wait per source activation, including when a parent-only
signal arrives during an already selected descendant automatic chain. A
second occurrence requiring that slot through release raises a diagnostic
before the parent guard runs. Ordinary later child arrivals stay queued.
Rosetta can instead diagnose later-child overtaking.

A live same-tag timer or shared signal that also matches the parent competes
through ordinary same-source arbitration. Quake determines eligibility from
the arrival's original activations before evaluating guards. Two parent-only
occurrences requiring one slot still collide when the competitor is tied to
either occurrence. A pending slot at another source leaves a parent-only tie
eligible for its own settlement.

Local settlement makes a retained parent eligible for dispatch. Quake first
checks automatic transitions across the full active configuration, including
sibling change triggers. Finite independent work can therefore precede the
parent read. A nonterminating independent automatic cycle can postpone
dispatch indefinitely, including across step caps. Independent-scope dispatch
priority and shared child/parent fallback remain distinct policy questions
across targets. Forced cleanup follows the existing selected departure path.

Tied inputs competing at a shared source still use Quake's event arbitration.
If X heads the queue and Stop behind it also matches X's source, arbitration
can evaluate Stop's ancestor guard before the regional exits. If a third
tied input outranks X at the shared source, arbitration can select Stop on
that reading. The exits then run before Stop's effect. If Stop remains
queued until it reaches the head, its guard sees the finalized writes.
For a transition sourced inside a sibling that escapes the parallel state,
its guard participates in the sibling selection. If it is selected, regions
that had already finished exit first. The escape's source then exits, its
effect runs, and the remaining exits follow (Section 4.4). Cancelled timers do
not hold regional exits past their checkpoint.

The interpreter uses the chart's scoped final states and the ordered region
names carried in YAML. It exits each ready final state and its owning region
through Sismic, so the region's exit action, postconditions and sends run
once per activation. The parent can observe those writes in its join guard.
An exhausted parallel root exits after its regions. A nested parallel state
can wait for a later departure after its regions have exited.

```sysml
state def MachineParallel parallel {
    state lights {
        entry; then off;
        state off;
        state on;
        transition first off then on;
    }
    state sound {
        entry; then silent;
        state silent;
        state beeping;
        transition first silent then beeping;
    }
}
```

```yaml
root state:
  name: MachineParallel
  parallel states:
  - initial: lights::off
    name: lights
    states:
    - name: lights::off
      transitions:
      - {target: lights::on}
    - {name: lights::on}
  - initial: sound::silent
    name: sound
    states:
    - name: sound::silent
      transitions:
      - {target: sound::beeping}
    - {name: sound::beeping}
```

The same applies to a **nested** `state X parallel { ... }` inside an ordinary
def: it becomes a `- name: X` orthogonal state, with its region names prefixed
(e.g. `dual::lights::off`).

*Why:* in the YAML the orthogonal `root state` has **no `initial:`**, while each
region (`lights`, `sound`) keeps its own. The regions run **concurrently** (both
active at once), so there is no single substate for the orthogonal state to begin
in. A plain composite state, by contrast, has one active substate at a time, so
it does need a single `initial`.

### 1.7 `then done` → final state

*Corpus: `sm10-done`*

*Spec: SysML 7.18.3 (transition usages: `done`)*

In SysML, `then done` targets `done`, the standard completion state: reaching it
marks the enclosing state (the whole machine, or a composite) as finished. It
becomes a sismic **final state** (`type: final`), named for its scope: `done` at
the root, `running::done` inside the `running` composite.

```sysml
state def MachineRootDone {
    entry; then idle;
    state idle;
    state running;
    transition first idle then running;
    transition first running then done;
}
```

```yaml
statechart:
  name: MachineRootDone
  root state:
    initial: idle
    name: MachineRootDone
    states:
    - name: idle
      transitions:
      - {target: running}
    - name: running
      transitions:
      - {target: done}
    - {name: done, type: final}
```

*Why:* every `then done` in the same scope shares a **single** final state.
What reaching that final state means depends on where the scope sits:

- **At the root** (`done`): the run is **finished**. Sismic empties the active
  configuration and sets `interpreter.final` to `True`, and that flag is how a
  run reports completion to whatever drives it (a simulation loop, an
  orchestrator). Without a root final state a machine can still settle, with no
  transition left to fire, but it stays in an active state and `final` stays
  `False`: quiescent, yet never "finished", so a driver polling `final` waits
  forever.
- **Inside a composite** (`running::done`): only that composite is finished.
  The machine stays alive: `running` itself stays active, and an outer
  transition leaving `running` still fires, but only after `running` itself
  has completed. This is exactly SysML's rule: a transition to `done` marks
  the source as the final state of the containing state's performance without
  terminating the machine, and an un-triggered transition out of a state may
  fire only once that state has completed. An eventless transition sourced at
  `running` gets its own generated **completion flag** (`_c_running`): false
  on entry, set true by `running::done`'s `on entry`, and conjoined into the
  outer transition's guard, so it waits for the actual completion rather than
  any incidental firing order, correct even when reaching `running::done` is
  itself delayed behind a future event.
- **In a parallel state**: each region is its own scope, so each reaches its
  **own** `<region>::done` first. An eventless transition sourced at the
  parallel state itself uses the same completion-flag mechanism, one flag per
  region, all conjoined: it fires only once **every** region has reached its
  own `done`, a **join**. A region declared with no `then done` of its own
  makes the join permanently unreachable rather than exempting that region:
  per SysML's AND-state semantics, a region with no path to completion means
  the whole parallel state can never complete either.

A composite or parallel source with no `then done` anywhere inside it can
**never complete**, so completion never fires on its entry (the rosetta rule):
the machine stays in the composite's substates, and the eventless transition is
gated on a literal `False`. `transition first warming then cool;` with
`state warming { state low; state high; ... }` and no `done` leaves the machine
in `warming`, rather than leaving it the moment it is entered.

The same rule applies in `sm12-do-action`: `MachineCompositeDo`'s `working` has no
`then done`, so `finished` is unreachable on quake and rosetta alike (the shared
model is not edited).

> ⚠️ **Remaining alignment gap:** after completion, Quake continues to
> evaluate a composite's outgoing eventless guards on subsequent steps.
> A guard false at completion can therefore fire after a later attribute
> change. Rosetta evaluates its completion alternatives on the child's
> completion notification. This existing Quake behavior is preserved here;
> the entry-only choice in Section 3.3 applies to leaf states.

```sysml
state def MachineParallelJoin {
    entry;
        then working;
    state working parallel {
        state a {
            entry;
                then a1;
            state a1;
            transition first a1 accept EventA then done;
        }
        state b {
            entry;
                then b1;
            state b1;
            transition first b1 accept EventB then done;
        }
    }
    state finished;
    transition first working then finished;
}
```

```yaml
statechart:
  name: MachineParallelJoin
  preamble: |
    _c_working__a = False
    _c_working__b = False
  root state:
    initial: working
    name: MachineParallelJoin
    states:
    - name: working
      on entry: |
        _c_working__a = False
        _c_working__b = False
      parallel states:
      - initial: working::a::a1
        name: working::a
        states:
        - name: working::a::a1
          transitions:
          - {event: EventA, target: working::a::done}
        - {name: working::a::done, on entry: _c_working__a = True, type: final}
      - initial: working::b::b1
        name: working::b
        states:
        - name: working::b::b1
          transitions:
          - {event: EventB, target: working::b::done}
        - {name: working::b::done, on entry: _c_working__b = True, type: final}
      transitions:
      - {guard: _c_working__a and _c_working__b, target: finished}
    - {name: finished}
```

The join's guard, `_c_working__a and _c_working__b`, is why region `b`
finishing alone cannot release `working`: the transition simply is not
enabled until both flags are true, regardless of macro-step ordering.

______________________________________________________________________

## 2. Attributes

### 2.1 `attribute` value → `preamble`

*Corpus: `sm04-assignment`, `sm13-time-trigger`*

*Spec: KerML 7.4.11, 8.3.4.10.2 (feature values); SysML 7.6.3 (`constant`
modifier), 7.9.2 (time-varying values), 7.13.4 (feature values)*

**SysML** gives an attribute a value in several forms, each with its own
meaning; an attribute may also declare no value:

| SysML form                                 | meaning                                                          |
| ------------------------------------------ | ---------------------------------------------------------------- |
| `attribute x := 2;`                        | **initial**: `x` starts at 2 and may change during the run       |
| `attribute x = 2;`                         | **bound**: `x` equals the expression's result for its whole life |
| `attribute x default 2;` (= `default = 2`) | **default**: `x` is 2 unless a specializing usage redefines it   |
| `attribute x default := 2;`                | **default initial**: the start value, unless redefined           |
| `constant attribute x = 2;`                | **constant**: `x` keeps one single value over its whole life     |
| `attribute x : Integer;`                   | **no value**: left unspecified                                   |

Note that **bound** and **constant** constrain different axes: `=` ties the value
to an *expression*, `constant` ties the value
across *time*. With a literal the two coincide.

The generator initializes root attributes in the preamble. Each entry to a
state initializes its local `:=` attributes before the state's entry action.
A calculation therefore sees its sibling's initial value on every activation.
Initial values remain mutable. Bound values (`=`) pass
shared admission checks before rendering: supported forms are Boolean,
Integer, Rational and String literals, unary numeric signs, symbolic enumeration
literals, enumeration literals whose projected values satisfy the same literal
subset, and literal quantities with standard-library units. A scalar calculation
can also supply a bound value when all its dependencies are fixed and Syside
can evaluate its result. An attribute with **no value** emits no line at all.

```sysml
attribute counter : Integer := 0;
```

```yaml
preamble: counter = 0
```

A **quantity** attribute (typed by a quantity value type such as
`DurationValue`, its value carrying a unit) is evaluated to a single number in
**SI base units**, so time triggers and guards work with a plain number
(Sections 3.4 and 3.5):

```sysml
attribute pickDuration : DurationValue default 2 [min];
```

```yaml
preamble: pickDuration = 120.0
```

Assignments to an effective bound feature are rejected in entry, exit, do and
transition-effect actions, even when assigning the same value. This is a
SysMLC supported-subset restriction; SysML equality semantics do not prohibit
every consistent assignment. A `default =` value remains overridable before
instantiation, but is still a binding when it applies. `default :=` remains
an initial value.

For example, `attribute x = y + 1` is rejected because the compiler does not
maintain dynamic bindings. Use `:=` only when a one-time initial value is the
intended model semantics. The operators are not interchangeable. These checks
do not provide general enforcement of the separate `constant` modifier or of
arbitrary mutations made by external Python code.

### 2.2 composite attribute → generated dataclass

*Corpus: `sm05-chained-references`*

*Spec: SysML 7.7.2 (attribute definitions and usages), 7.6.6 (feature chains),
7.17.9 (assignment targets); KerML 8.3.4.10.2 (initial values require variable
features)*

**SysML**: an attribute is **composite** when its type is an `attribute def`
that owns attributes; defs nest arbitrarily (a `Box` holding an `Inner`).
Inside an `attribute def` a field takes its value with `=` or `default`, never
`:=`: an initial value is only legal on a feature whose value can vary over
time, and the fields of an attribute def cannot vary. The machine reads the
structure through **feature chains** (`box.inner.z`), and it may reassign an
attribute **as a whole** (`assign box := spare`), composite or scalar alike.
What it can never do is write **into** the structure through a chain
(`assign box.inner.z := 1.0`): an assignment's target must evaluate to an
*occurrence* whose referent feature varies over time, and an attribute value is
not an occurrence. The structure's **fields** are therefore read-only by the
model's own rules (`syside check` rejects both the `:=` field and the chain
write). Statically, though, a usage may **redefine** a field's value
(`attribute pt : PointD { :>> x = 1.0; }`), choosing what the field is for that
usage before the run; only `default` values may be overridden, a bound `=`
field cannot.

**The generator** emits a named Python `@dataclass` for every structured type
that the statechart actually needs: a bound composite attribute or a
constructed signal payload. Nested definitions are registered recursively.
The classes live in one companion module named from the selected element's
full qualified name, sanitized for Python and suffixed with `_types`; for this
example it is `SM05_MachineChainNested_types.py`.

The statechart preamble imports the generated classes and constructs the
attribute recursively with keyword arguments. A quantity field collapses to
its SI base value (`attribute t : DurationValue = 2 [min];` gives `t=120.0`).
Feature chains in guards and actions are emitted unchanged and resolve against
the dataclass instance.

```sysml
attribute def Inner {
    attribute z : Real = 0.25;
}

attribute def Box {
    attribute inner : Inner;
}

state def MachineChainNested {
    attribute box : Box;
    entry;
        then idle;
    state idle;
    state running;
    transition first idle if box.inner.z > 0.0 then running;
}
```

```yaml
statechart:
  name: MachineChainNested
  preamble: |
    from math import cos as _cos, sin as _sin, tan as _tan
    from SM05_MachineChainNested_types import Box, Inner
    box = Box(inner=Inner(z=0.25))
  root state:
    initial: idle
    name: MachineChainNested
    states:
    - name: idle
      transitions:
      - {guard: box.inner.z > 0.0, target: running}
    - {name: running}
```

The companion module contains stable, importable types:

```python
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Box:
    inner: Inner = None


@dataclass
class Inner:
    z: float = 0.25
```

`QuakeBackend.build` returns a `QuakeStatechartArtifact` carrying both the
sismic statechart and this optional module. `QuakeBackend.write` writes the
module beside the YAML/PlantUML artifact; artifact builds only render the
module, so a write-only build never touches `sys.modules`. Installation
happens at the execution boundary: the convenience `build_statechart(...)`
API still returns a plain, runnable `Statechart` and installs the module,
and the runner installs a part system's module before its coordinator
starts. Part-system builds collect the types needed by all machines into
one shared module named after the top-level part usage.

*Why:* an emitted chain like `box.inner.z` needs real Python objects with
stable, named types. Dataclasses provide the dotted access while also giving
external Python and textual representations a class they can import. Building
the value **once, at preamble time,** is enough because the model itself
guarantees the built tree's fields cannot be written; a whole-attribute
assignment simply rebinds the context name.

> ⚠️ **Boundary:** when a structured type initializes a composite context
> attribute, a field with **no value** anywhere in the def tree is **rejected**
> fail-loud (`Composite attribute field 'y' has no value to bind; give it a default.`). A scalar context attribute with no value just stays unbound
> (Section 2.1), while signal dataclass fields may default to `None`.
> Recursive structured types and two different types sharing one simple Python
> class name are also rejected explicitly.

> ⚠️ **Boundary:** usage-local field redefinitions are applied to the
> constructed value. A whole-value binding such as
> `attribute pt2 : Point = origin;` is rejected because field-by-field
> construction cannot preserve that relationship.

Whole-value assignments must also preserve fixed fields. When the type fixes a
field with `=`, an unverified replacement such as a calculation result is
rejected; a compatible referenced value passes this admission check. A fixed
field declared on the particular usage, including a configuration-created field,
prevents whole-value replacement. Default fields can be overridden by explicit
new values. These checks do not add support for constructor expressions as
assignment values.

A signal payload with fields travels as one instance of its generated class
(Section 4.5), so an accepted payload sent by a modeled `send` **is** that
dataclass instance: `isinstance(reading, AngleReading)` holds and
`dataclasses.replace(reading, ...)` works, as under rosetta.

> ⚠️ **Boundary:** payloads injected from outside are not generated-class
> instances. The `payload_event` helper (Section 3.2) carries a
> `types.SimpleNamespace` of the given fields, and a low-level keyword event
> or a marker event is read as a namespace of the event's own data. External
> Python called with an accepted payload should therefore treat it
> structurally (attribute access only) unless it controls the sender.

______________________________________________________________________

### 2.3 enum literal → generated `Enum` member / projected value

*Corpus: `sm18-enum-literals`*

*Spec: SysML 7.8.2 (enumeration definitions and usages), 7.6.7 (variations and
variants)*

In SysML, an `enum def` is an attribute definition restricted to a fixed set
of literals. Two forms carry a **declared value**: an enumeration specializing
a scalar gives each literal a value of that scalar
(`enum def LightColor :> String { enum red = "red"; }`,
`enum def GradePoints :> Real { A = 4.0; }`). A **plain** enumeration declares
bare symbolic literals with no value (`enum def Mode { enum idle; }`). Models
reference literals in attribute initial values, guards, effects, and send
payload arguments (`attribute c : LightColor := LightColor::red`,
`if c == LightColor::green`).

Quake treats the two forms differently. A **valued** literal is emitted as its
**projected primitive value**: its declared value's source (`LightColor::red`
emits `"red"`, `GradePoints::A` emits `4.0`). A **plain** literal is a member
of a **generated `Enum` class** in the companion types module
(`Mode::idle` emits `Mode.idle`, with `from <module>_types import Mode` in the
preamble). The valued projection substitutes into the reference's atom position, so a
computed declared value keeps its grouping (`N = 2.0 + 2.0` referenced under a
`*` emits `(2.0 + 2.0)`).

```sysml
state def MachineStringEnum {
    attribute c : LightColor := LightColor::red;
    entry;
        then idle;
    state idle;
    state green;
    state matched;
    transition first idle do assign c := LightColor::green then green;
    transition first green if c == LightColor::green then matched;
}
```

```yaml
statechart:
  name: MachineStringEnum
  preamble: "from math import cos as _cos, sin as _sin, tan as _tan\nc = \"red\""
  root state:
    initial: idle
    name: MachineStringEnum
    states:
    - name: idle
      transitions:
      - {action: c = "green", target: green}
    - name: green
      transitions:
      - {guard: c == "green", target: matched}
    - {name: matched}
```

*Why:* for a valued enumeration the projection is exactly the spec's
semantics: the enumeration subtypes the scalar and each literal **is** its
declared value, so `GradePoints::A >= 3.0` must compare numbers, which a
generated enum class with symbolic members could not do. Plain literals have
no primitive value, so a generated class keeps the enumeration's **identity**:
`Mode.idle != Phase.idle`, where name strings would compare equal. Each member's
value is its source name, and the classes live in the same companion module as
generated dataclasses. Reserved Python Enum names such as `mro` and `_value_`,
and quoted names that are not Python identifiers, receive safe, distinct member
identifiers; their `.value` retains the original spelling. Generated `.name`
can therefore differ from the SysML name. Types referenced only in an action
or guard are discovered before the statechart imports are emitted.

> ⚠️ **Boundary:** a **structured** enumeration (one specializing an attribute
> definition, each literal redefining fields with `:>>`) has no single
> primitive projection; referencing its literals fails loud naming the
> definition. Support would project literals to field namespaces if a model
> ever needs it.

> ⚠️ **Limitation:** a **valued** enumeration still erases the type identity:
> two different enumerations over the same scalar with equal values compare
> equal. Nothing at simulation time enforces that an enum-typed attribute only
> ever holds one of its declared literals. A plain enum member does not equal
> its name string, so a model comparing it to a string literal no longer
> matches.

______________________________________________________________________

## 3. Transitions, triggers & guards

A SysML `transition` connects a source state (`first A`) to a target state
(`then B`), and carries up to three optional parts: an **accepter** (`accept`),
a **guard** (`if`), and an **effect** (`do`). The accepter is the rich part: in
SysML it fires the transition on a **signal** (`accept E`), a **time**
(`accept after <d>`, `accept at <t>`), or a **change** (`accept when <cond>`).

The trap in this mapping is a semantic one. In SysML all three accepter kinds
are the same thing: a **one-shot signal occurrence**. A time or change trigger
does not *test a condition*; it **sends a signal** (in KerML,
`TimeSignal` is a kind of `ChangeSignal`), at most once per activation of the
source state, and a delivered signal is **consumed**, whether or not the `if`
guard lets the transition fire.
Sismic has consume-once semantics in exactly one place: the `event` slot. A
sismic `guard` is the opposite: a plain boolean expression **re-evaluated at
every macro step** the source is active, memoryless, with nothing to consume.

So every accepter maps to something sismic consumes exactly once:

- a **signal** accepter (`accept E`) → `event` (3.2);
- a **time** accepter (`accept after <d>`, `accept at <t>`) → a uniquely named
  **delayed internal event**, armed `on entry` (3.4, 3.5);
- a **change** accepter (`accept when <cond>`) → an **armed flag** plus a
  transition pair that fires or consumes at most once per activation (3.6);
- an **`if`** guard → the `guard` slot, conjoined with the machinery above;
- the **effect** → the `action` (Section 4).

Folding a time or change accepter into the `guard` slot instead is faithful
only for the bare distinct-target forms, where firing vacates the source and
the condition is seen at most once. The moment an `if` guard or a self-loop keeps
the source active past the delivery instant, the still-true guard re-offers an occurrence
SysML has already consumed: a guard `after(2) and g` fires on a
7-second-stale deadline when `g` rises late. Sections 3.4 through 3.6 cover
the machinery that preserves this consumed-on-delivery behavior.

### 3.1 `transition first A then B` → `{target: B}`

*Corpus: `sm01-helloworld`*

*Spec: SysML 7.18.3 (transition usages); KerML 9.2.10.1 (transition
performances), 9.2.11.1 (state performances)*

A bare transition (no accepter, no guard) is an **eventless transition**. For a
leaf source it is an automatic entry alternative, evaluated after entry and
finite `do` work. For a composite or parallel source it requires natural
completion as described in Section 1.7.

```sysml
state def Machine {
    entry;
        then idle;
    state idle;
    state running;

    transition first idle then running;
}
```

```yaml
statechart:
  name: Machine
  root state:
    initial: idle
    name: Machine
    states:
    - name: idle
      transitions:
      - {target: running}
    - {name: running}
```

### 3.2 `accept E [via port]` → `{event: E}`

*Corpus: `sm02-event-trigger`*

*Spec: SysML 7.17.8 (accept action usages), 7.18.3 (transition accepter); KerML
9.2.11.1 (triggers)*

In SysML, an **accepter** is an `accept E` clause between the transition's source
(`first`) and target (`then`). It makes the transition **event-triggered**:
where the eventless transition above fires on its own once the source completes,
an accepter holds the transition until an incoming signal of the accepted
**item/signal type** `E` arrives. One compile-scoped catalog records the loaded
concrete application types and their resolved Syside conformance. Each typed
accept expands to transitions for the concrete types satisfying all its type
constraints. A send emits exactly one concrete channel, so a subtype can match
a base accept without broadcasting ancestor events. Unrelated definitions with
the same simple name retain distinct channels.

For competing signal transitions from the same source, the first declaration
whose type matches and guard is true wins. This deterministic declaration-order
rule is the approved SysMLC profile policy, not a SysML requirement or a
specificity rule. Copies of one original accept have equal positive Sismic
priority; earlier originals have larger priority. The shared semantic
owned-member declaration ordinal preserves this order across nested declaration
scopes, even when the driver emits facts in a different traversal order.
Manually supplied facts retain their supplied order for an entire same-source
signal group when any member lacks a declaration ordinal. Source hierarchy and
orthogonal-region selection still use Sismic's existing inner-first semantics.
Competing eventless transitions follow the separate rule in Section 3.3; time
and change encodings retain their existing priority. An occurrence rejected by
every guard is consumed.

```sysml
item def Tick;

state def Machine {
    port commPort;
    entry;
        then idle;
    state idle;
    state running;

    transition first idle accept Tick via commPort then running;
}
```

```yaml
statechart:
  name: Machine
  root state:
    initial: idle
    name: Machine
    states:
    - name: idle
      transitions:
      - {event: Tick, priority: 1, target: running}
    - {name: running}
```

The host offers an event with `interpreter.queue('Tick')` or an explicit
`queue_at` position. A generated `send new Tick(...)` calls `send("Tick")`
(Section 4), allowing a machine to trigger its own `accept`. Both paths use
the Quake executor's logical delivery rules described above; internal events
do not have unconditional priority over external arrivals.

Unambiguous types retain their simple channel names (`Tick`). The optional
payload binding does not change type identity. Naming the payload (`accept reading : Tick`) and omitting the port
(`accept Tick`) both still yield `event: Tick`: all three forms emit the same
transition.

In a **part system** the accepter's `via commPort` is enforced: the router
stamps each delivered event with the simple name of the receiving port, and the
transition's guard gains `getattr(event, '_sysmlc_via', 'commPort') == 'commPort'`.
Two accepters of the same signal on different ports therefore fire
independently. The stamp is an attribute of the event object, not event data,
so payload envelopes are unchanged. An event queued outside a part system
carries no stamp and matches any port.

> ⚠️ **Boundary:** a **single statechart** has no connections, so `via` cannot
> select anything there: events match by name alone. Two connections of one
> signal into different ports of one machine deliver one event per port, so an
> accepter without `via` fires once per delivery.

Build artifacts expose `qualified_channels` and `resolve_external(name)`.
The resolver accepts qualified type names and unambiguous simple names, and
rejects unknown or ambiguous names. The catalog includes loaded concrete
subtypes used only by external inputs. For example,
`interpreter.queue(payload_event(artifact.resolve_external("Sensors::Reading"), {"value": 41}))`
injects a typed channel. `sysmlc_quake.payload_event(channel, fields, /)`
places the field mapping in the same payload envelope that generated sends
use, so any field name works, including `name`, `data` and `delay`, which
sismic's `Event` reserves or interprets as scheduling; the helper sets no
delay. Raw `interpreter.queue("Reading", value=41)` remains compatible for
unambiguous names and ordinary field names: an accepter reads such keyword
fields from the event's data. It remains an untyped low-level interface, so
`name`, `data` and `delay` keep their sismic meaning there.

A composed system shares one catalog across its machines, generated classes
and routing. Connections deliver the concrete channel only to compatible peers,
once per target even when base and subtype accepts overlap. Existing fan-in
and bidirectional restrictions still apply.

Reading that payload binding in a guard or effect (`accept reading : Reading`
then `if reading.value > 0.5`) **is** supported: the reference emits as
`_sysmlc_payload_of(event).value`. See Section 3.7.

### 3.3 `if <expr>` → `{guard: <python>}`

*Corpus: `sm03-guard`*

*Spec: SysML 7.18.3 (transition guards); KerML 9.2.10.1 (guard evaluations)*

In SysML, a **guard** is an `if <expr>` clause on a transition: a boolean
condition that must hold for it to fire. With no accepter the transition stays
**eventless**, but becomes **conditional**: where the bare transition above fires
the moment its source completes, a guarded one fires only once the source is
eligible **and** the guard is true. Triggered and composite-completion guards
map to sismic's `guard` slot. Automatic leaf guards are evaluated once after
entry and finite `do` actions, and a generated selector records the first
eligible alternative. The names the guard references are the machine's
attributes, already bound in the `preamble` (Section 2.1).

```sysml
state def MachineRef {
    attribute enabled : Boolean := true;
    entry;
        then idle;
    state idle;
    state running;

    transition first idle if enabled then running;
}
```

```yaml
statechart:
  name: MachineRef
  preamble: |
    enabled = True
    _a_idle = 0
  root state:
    initial: idle
    name: MachineRef
    states:
    - name: idle
      on entry: _a_idle = 1 if (enabled) else 0
      transitions:
      - {guard: _a_idle == 1, target: running}
    - {name: running}
```

The [shared execution policy](https://github.com/glacier-project/sysmlc/blob/main/docs/journal/execution-policy.md#eligibility-and-alternative-selection)
chooses **entry-only automatic decisions** for leaf states. If all automatic
guards are false at entry, later attribute changes do not revive those
transitions. Re-entry evaluates them again. This is a SysMLC execution choice,
not a claim that every SysML simulator must use this scheduling convention.
Composite and parallel eventless transitions retain their separate completion
gates (Section 1.7); they are not leaf-entry decisions.

When several automatic transitions leave the same source, the first declaration
whose guard is true wins: false guards are skipped, and exactly one source exit
and one effect run. A guardless transition is always eligible; it is not an
`else` branch, so a true guarded transition declared before it still wins.
Each source of an automatic chain chooses independently. The ordering uses the
same owned-member declaration ordinal as signal transitions (Section 3.2),
including across nested declaration scopes; manually supplied facts retain
their supplied order when any member of the group lacks an ordinal. Hierarchy
and orthogonal-region selection retain Sismic's selection behavior; this change
does not establish the shared policy's full hierarchy and regional scheduling.

```sysml
state def Machine {
    attribute go : Boolean := true;
    entry;
        then idle;
    state idle;
    state running;
    state stopped;

    transition first idle if go then running;
    transition first idle then stopped;
}
```

```yaml
    - name: idle
      on entry: _a_idle = 1 if (go) else 2 if (True) else 0
      transitions:
      - {guard: _a_idle == 1, priority: high, target: running}
      - {guard: _a_idle == 2, target: stopped}
```

When the source also has `accept when` transitions, a selected automatic
alternative excludes change delivery regardless of their declaration order.
If no automatic alternative was eligible, change observation proceeds normally.
Sismic selects the automatic eventless transition before queued time events,
including a zero-delay timer. Selection variables are reinitialized on entry;
there is no continuously polled copy of an automatic guard.

### 3.4 `accept after <duration>` → one-shot delayed event

*Corpus: `sm13-time-trigger`*

*Spec: SysML 7.17.8 (time triggers); KerML 9.2.14 (`TriggerAfter`,
`TimeSignal`), 9.2.13 (Observation)*

**The problem.** In SysML, `accept after d` arms **one** `TimeSignal` per
activation of the source state, and KerML defines its condition
as the clock equality `signalClock.currentTime == signalTime`: a **spike**
that occurs once, at the deadline, and is consumed on delivery. Sismic's
built-in `after(d)` guard is the opposite shape, a **step**: literally
`time - d >= entry time`, true at the deadline and forever after, re-checked
every macro step. The two coincide only when firing vacates the source at the
deadline. Compose with an `if` guard and they split: under `after(2) and (g)`
the transition still fires when `g` first rises 7 seconds past the deadline, while in SysML the signal occurred at the deadline, met a false
guard, was consumed, and nothing may fire later in that activation.

**The mapping.** The deadline becomes a real sismic event. On every entry the
source state increments a per-state **activation counter** and schedules a
uniquely named internal event carrying it; the transition triggers on that
event, with a counter check conjoined into the guard. The duration is
converted to **SI seconds** (quantity values, Section 2.1) and becomes the
event's `delay`. Delivery happens
at the first macro step at or past the deadline, exactly once; if the guard is
false at delivery, the event is consumed and the transition never fires late.

```sysml
state def MachineAfterMinutes {
    entry;
        then idle;
    state idle;
    state running;

    transition first idle accept after 2 [min] then running;
    transition first running then done;
}
```

```yaml
statechart:
  name: MachineAfterMinutes
  preamble: _n_idle = 0
  root state:
    initial: idle
    name: MachineAfterMinutes
    states:
    - name: idle
      on entry: |
        _n_idle = _n_idle + 1
        send('_tick_idle_t1', n=_n_idle, delay=120.0, _sysmlc_tick=('idle', '_n_idle'))
      transitions:
      - {event: _tick_idle_t1, guard: event.n == _n_idle, target: running}
    - name: running
      transitions:
      - {target: done}
    - {name: done, type: final}
```

An attribute or chained duration works the same way: the value is initialized
in the `preamble` and referenced by name in the `delay`:

```sysml
state def MachineAfterAttribute {
    attribute pickDuration : DurationValue default 2 [min];
    entry;
        then idle;
    state idle;
    state running;

    transition first idle accept after pickDuration then running;
    transition first running then done;
}
```

```yaml
statechart:
  name: MachineAfterAttribute
  preamble: |
    pickDuration = 120.0
    _n_idle = 0
  root state:
    initial: idle
    name: MachineAfterAttribute
    states:
    - name: idle
      on entry: |
        _n_idle = _n_idle + 1
        send('_tick_idle_t1', n=_n_idle, delay=pickDuration, _sysmlc_tick=('idle', '_n_idle'))
      transitions:
      - {event: _tick_idle_t1, guard: event.n == _n_idle, target: running}
    - name: running
      transitions:
      - {target: done}
    - {name: done, type: final}
```

When a composite watchdog and a child occurrence are due at the same
logical time **and microstep**, the child may finish first. For example, if
both timers expire at 1 ms, `q.a → q.done` runs before `q → timed`. The
enabled normal completion `q → joined` then leaves `q` and invalidates its
watchdog. If the completion guard is false, the watchdog can still fire.

This ordering uses the active sources and the generated final state that
sets the watched composite's completion flag. Every matching child branch
for the occurrence must directly target that final. An intermediate state
may run actions or choose an escape on entry, so it retains ordinary input
ordering. The interpreter evaluates guards during normal selection. Multiple watchdogs at the
same source wait for the direct completion together. If the completion guard
declines, the first enabled watchdog in declaration order wins. A competing
signal at the watchdog source keeps its ordinary priority. When an enclosing
parent signal is retained, an already admitted child can finish before the
watchdog. A later child offer cannot join that retained batch. A hold in an
independent region can settle separately.

And `accept after ... if <guard>`: the `if`
guard is conjoined after the counter check, and a deadline that arrives while
the guard is false is consumed, which is exactly the SysML behavior:

```sysml
state def MachineAfterGuard {
    attribute ready : Boolean := true;
    entry;
        then idle;
    state idle;
    state running;

    transition first idle accept after 5 [s] if ready then running;
    transition first running then done;
}
```

```yaml
statechart:
  name: MachineAfterGuard
  preamble: |
    ready = True
    _n_idle = 0
  root state:
    initial: idle
    name: MachineAfterGuard
    states:
    - name: idle
      on entry: |
        _n_idle = _n_idle + 1
        send('_tick_idle_t1', n=_n_idle, delay=5.0, _sysmlc_tick=('idle', '_n_idle'))
      transitions:
      - {event: _tick_idle_t1, guard: event.n == _n_idle and (ready), target: running}
    - name: running
      transitions:
      - {target: done}
    - {name: done, type: final}
```

*Why the counter:* sismic never cancels a scheduled event when its sending
state exits. Without the check, leaving `idle` before the deadline and
re-entering it later leaves a **stale tick** in the queue, which would fire
the transition at the old deadline instead of the new one. The
counter stamps every tick with the activation that armed it; a stale tick
matches no guard, is consumed by an empty step, and is gone. Self-loops get
periodic behavior for free: each re-entry bumps the counter and schedules a
fresh tick, and every `execute()` call terminates.

*Why the `_sysmlc_tick` metadata:* the time-trigger event also carries the
`(source state, counter variable)` pair its guard checks, so a runner
driving the shared discrete-event loop can apply the same staleness test to
still-queued events and drop the stale ones early, instead of letting
them hold the clock, distort the stop reason, or surface as empty steps.
Vanilla sismic ignores the extra event parameter.

*Why:* a time trigger is an *accepter* in SysML and now maps to a real sismic
**event**, recovering the one-shot, consumed-on-delivery semantics. Only the
bare distinct-target form was ever observationally equivalent under the old
`after(...)` guard; the event encoding is emitted uniformly so there is one
mechanism and one story.

> ⚠️ **Reserved names:** the underscore namespace belongs to the generated
> machinery (the `_tick_*` events and `_n_*` counters here, the `_w_*` flags
> in 3.6). A model attribute whose name starts with `_` is rejected.
> User signal names beginning with `_` receive encoded concrete channels,
> preventing a generated timer from satisfying an unrelated user accept.

### 3.5 `accept at <instant>` → one-shot delayed event

*Corpus: `sm13-time-trigger`*

*Spec: SysML 7.17.8 (time triggers); KerML 9.2.14 (`TriggerAt`,
`TimeSignal`), 9.2.13 (Observation)*

`accept at` uses the same event machinery as `accept after`: one
`TimeSignal` occurrence is armed per activation of the source state, the
transition consumes a real `_tick_*` event, and the activation counter rejects
stale ticks. The difference is how the delay is computed. `accept after d`
uses `d` directly as a relative duration. `accept at t` treats `t` as an
absolute instant on the interpreter clock, whose epoch is 0, and computes the
remaining delay at arming time.

If the instant is already in the past at arming, the backend sends no event.
The emitted code checks `instant - time >= 0`, so a past instant is ignored rather than fired immediately.

```sysml
state def MachineAt {
    attribute deadlineTime : TimeInstantValue default 8 [s];
    entry;
        then idle;
    state idle;
    state running;

    transition first idle accept at deadlineTime then running;
    transition first running then done;
}
```

```yaml
statechart:
  name: MachineAt
  preamble: |
    deadlineTime = 8.0
    _n_idle = 0
  root state:
    initial: idle
    name: MachineAt
    states:
    - name: idle
      on entry: |
        _n_idle = _n_idle + 1
        _d_idle_t1 = (deadlineTime) - time
        if _d_idle_t1 >= 0:
            send('_tick_idle_t1', n=_n_idle, delay=_d_idle_t1, _sysmlc_tick=('idle', '_n_idle'))
      transitions:
      - {event: _tick_idle_t1, guard: event.n == _n_idle, target: running}
    - name: running
      transitions:
      - {target: done}
    - {name: done, type: final}
```

*Why the `_d_*` variable:* the instant is evaluated when `idle` is entered,
using the current sismic `time`. Entering at `time = 0` with `deadlineTime = 8.0`
sets `_d_idle_t1` to `8.0` and schedules the tick for `t = 8`. Re-entering at
`time = 9` sets it to `-1.0`, so no tick is sent and the transition cannot fire
late. If an `if` guard is present, it is still conjoined with
`event.n == _n_idle`, so a false guard at the delivery instant consumes the
occurrence exactly as with `accept after`.

### 3.6 `accept when <cond>` → armed flag + consumer transition

*Corpus: `sm16-change-trigger`*

*Spec: SysML 7.17.8 (change triggers), 8.4.13.6 (`TriggerWhen`); KerML 9.2.13
(Observation: `ObserveChange`, `ChangeMonitor`)*

**The semantics.** A change trigger arms **one observation per activation**
of its source state. The signal is sent at the first false-to-true crossing
observed while the state is active, OR **immediately if the condition is
already true at arming**: that is the spec's own parenthetical ("or sent
immediately if the expression is true when first evaluated"), matched by the
stdlib wiring, so a change trigger is *not* a pure edge. If the `if` guard is
false at delivery, the signal is **consumed**: nothing fires for the rest of
that activation, even if the condition falls and rises again. Re-entering the
state arms a fresh observation, so a still-true condition fires again, once,
after every re-entry. Arming happens at state entry (the spec leaves the
instant unpinned; entry is the documented tool choice).

**The mapping.** No events needed. The `preamble` initializes an **armed
flag**, the source's `on entry` re-arms it, and the trigger becomes an
eventless transition guarded by the flag and the condition. A bare
`accept when` is exactly that single transition:

```sysml
state def MachineWhenBare {
    attribute hot : Boolean := false;
    entry;
        then idle;
    state idle;
    state running;

    transition first idle accept when hot then running;
    transition first running then done;
}
```

```yaml
statechart:
  name: MachineWhenBare
  preamble: |
    hot = False
    _w_idle_t1 = False
  root state:
    initial: idle
    name: MachineWhenBare
    states:
    - name: idle
      on entry: _w_idle_t1 = True
      transitions:
      - {guard: _w_idle_t1 and (hot), target: running}
    - name: running
      transitions:
      - {target: done}
    - {name: done, type: final}
```

**The consumer.** With an `if` guard, a false guard at the delivery instant
must consume the occurrence, so a second transition is emitted: a synthetic
**consumer**, an internal transition (no `target`, so firing it exits and
enters nothing) guarded by `<flag> and (<cond>)` with action `<flag> = False`. The real transition keeps sismic's default priority; the consumer
sits below it at a negative one. When the guard holds the real transition
wins and fires; when it does not, the consumer fires instead and disarms:
consumption, expressed as chart structure. (The `Kick` round trip through
`away` below is just how the corpus machine re-enters `idle` to demonstrate
re-arming.)

```sysml
item def Kick;

state def MachineWhenGuard {
    attribute hot : Boolean := false;
    attribute enabled : Boolean := true;
    entry;
        then idle;
    state idle;
    state away;
    state running;

    transition first idle accept when hot if enabled then running;
    transition first idle accept Kick then away;
    transition first away accept Kick then idle;
    transition first running then done;
}
```

```yaml
statechart:
  name: MachineWhenGuard
  preamble: |
    hot = False
    enabled = True
    _w_idle_t1 = False
  root state:
    initial: idle
    name: MachineWhenGuard
    states:
    - name: idle
      on entry: _w_idle_t1 = True
      transitions:
      - {guard: _w_idle_t1 and (hot) and (enabled), target: running}
      - {action: _w_idle_t1 = False, guard: _w_idle_t1 and (hot), priority: -2}
      - {event: Kick, target: away}
    - name: away
      transitions:
      - {event: Kick, target: idle}
    - name: running
      transitions:
      - {target: done}
    - {name: done, type: final}
```

*Why the disarm lives in an action, not in the guard:* the one-transition
alternative would make the guard itself remember and consume (mutate the flag
while being evaluated). But sismic evaluates guards while **selecting** which
transitions fire, and a selected transition can still be discarded when
conflicts are resolved (two parallel regions can co-select conflicting
transitions). A side effect in the guard runs even on a discarded step: the
flag would be consumed with the source still active and nothing fired, losing
the signal by scheduling accident. A transition **action** runs only when the
step **commits**, so consumption can never happen by accident.

*Why the consumer has no `target`:* consuming must be invisible. A targeted
transition would exit and re-enter `idle`, re-running `on entry`: user entry
actions would execute again and the flag would be re-armed, undoing the
consumption. An internal transition fires its action while staying put.

*Why the real transitions are ranked:* two change transitions enabled from one
source in the same step would otherwise reach sismic as a tie and raise
`NonDeterminismError`. As for signals and plain eventless transitions (Section
3.3), declaration order is their firing priority: the last declared keeps the
default priority and each earlier one ranks above it. A leaf entry selector
(Section 3.3) excludes change delivery while an eligible automatic transition
is selected, including an unguarded one. The consumers are pushed out of the way, to
distinct negative priorities so two rejected observations never collide with
each other. One tie is decided structurally rather than by us: a `when` and a
time trigger due at the same instant resolve **when-first**, because eventless
transitions are selected before event delivery (the ordering in "The
statechart at a glance").

> ⚠️ **Limitation (sampling approximation):** SysML defines `accept when` as
> a change event: a `ChangeSignal` is produced when the condition changes from
> false to true, or immediately if it is already true when first evaluated.
> Quake currently approximates this on top of sismic by sampling the condition
> once per macro step, so a pulse that rises and falls entirely between two
> macro steps is missed.
>
> A full-fidelity implementation would require a Quake runtime/evaluator that
> observes context changes, detects the false-to-true edge, and queues an
> internal sismic event for the corresponding `when` observation. The generated
> transition would then consume that internal event instead of relying on the
> condition still being true at the next macro step. In implementation terms,
> the builder would emit an event-triggered transition for a synthetic
> `_when_*` event and register the condition to observe in runtime metadata
> emitted with the statechart. The Quake evaluator would replace sismic's plain
> execution dictionary with an observable context: assignments such as
> `hot = True` or nested updates such as `box.inner.z = 10` would notify the
> evaluator, which would re-check the armed `when` conditions from that
> metadata. If one crosses from false to true, the evaluator enqueues the
> corresponding synthetic event.

> ⚠️ **Boundary:** `when` self-loops are currently rejected as a conservative
> guardrail against non-quiescing `execute()` runs.

### 3.7 `accept reading : E` payload → `_sysmlc_payload_of(event).<field>`

*Corpus: `sm11-send-effect`*

*Spec: SysML 7.17.8 (accept action usages: the payload parameter)*

In SysML, an accepter can **bind its payload**: `accept reading : Measurement`
names the accepted occurrence `reading`, so the transition's guard and effect can
read the event's data (`if reading.value > 0.5`, or
`do assign captured := reading.value`). The reference can chain past a single
field (`reading.sample.value`).

Sismic delivers the accepted occurrence as its runtime `event` object, whose
`_sysmlc_payload` data key carries the payload object (Section 4.5). The builder
**aliases the payload binding to `_sysmlc_payload_of(event)`**, a function the
preamble defines whenever an accepter binds its payload: every reference rooted
at the payload emits against it, so `reading.value` becomes
`_sysmlc_payload_of(event).value` and `reading.sample.value` becomes
`_sysmlc_payload_of(event).sample.value`. A bare reference to the whole
occurrence aliases the same way, so `f(reading)` emits
`f(_sysmlc_payload_of(event))` and passes the payload object, never the event.
For an event without the data key (a marker, or a low-level keyword event) the
function returns a `types.SimpleNamespace` of the event's own data, so a whole
marker payload is an empty namespace and keyword fields stay readable. The
alias is keyed on the payload feature's **object identity**, not its name, so a
same-named feature in another scope never aliases by accident. The function
imports locally because sismic executes the preamble with separate globals and
locals. Its name cannot collide with a generated structured type: the typed
catalog re-encodes a model type whose name starts with `_` (such as one named
`'_sysmlc_payload_of'`) to a distinct `_sysmlc_q_<hex>` class symbol, so that
model builds and runs. An external function of that name, which would be
imported into the preamble verbatim, is rejected with a diagnostic.

For a generated send or a `payload_event` envelope, the payload is exactly the
modeled data. Any other event reads as a namespace of its raw `event.data`:
sismic's `name` attribute is never included, but a raw
`Event(..., delay=...)` deliberately keeps its `delay` entry, because sismic
stores that keyword in the event data as well as scheduling by it.

```sysml
state def MachineReadablePayloadGuard {
    attribute current : Real := 0.9;
    port commPort;
    entry;
        then idle;
    state idle;
    state armed;
    state fired;
    transition first idle
        do send new Measurement(current) to commPort
        then armed;
    transition first armed
        accept reading : Measurement via commPort
        if reading.value > 0.5
        then fired;
}
```

```yaml
statechart:
  name: MachineReadablePayloadGuard
  preamble: |-
    from SM11_MachineReadablePayloadGuard_types import Measurement, Sample
    from SM11_MachineReadablePayloadGuard_types import Measurement as _sysmlc_new_Measurement
    def _sysmlc_payload_of(event):
        from types import SimpleNamespace
        if '_sysmlc_payload' in event.data:
            return event.data['_sysmlc_payload']
        return SimpleNamespace(**event.data)
    current = 0.9
  root state:
    initial: idle
    name: MachineReadablePayloadGuard
    states:
    - name: idle
      transitions:
      - {action: 'send("Measurement", _sysmlc_payload=_sysmlc_new_Measurement(value=current, sample=Sample(value=0.75)))', target: armed}
    - name: armed
      transitions:
      - {event: Measurement, guard: _sysmlc_payload_of(event).value > 0.5, target: fired}
    - {name: fired}
```

The same aliasing applies in a transition **effect**
(`do assign captured := reading.value` emits
`captured = _sysmlc_payload_of(event).value`), through a **chained** field
(`if reading.sample.value > 0.5` emits
`_sysmlc_payload_of(event).sample.value > 0.5`), and for the **whole
occurrence** passed on its own (`do assign u := P::torque(reading)` emits
`u = torque(_sysmlc_payload_of(event))`).

*Why:* sismic delivers the accepted event to the guard/effect namespace under the
fixed name `event`, so the payload binding has no separate runtime identity.
Aliasing the SysML binding onto the event's payload is what lets
`reading.value` resolve at simulation instead of failing with
`name 'reading' is not defined`, while keeping event metadata out of the
modeled value.

______________________________________________________________________

## 4. Actions & effects

In SysML a state can carry three actions, `entry`, `do`, and `exit`, and a
transition can carry an effect. All of them become Python statements
(assignments and `send` calls, newline-joined). On the sismic side there are
only **two** action slots per state, `on entry` and `on exit`, and no slot for
an ongoing activity: SysML's `entry` and `do` both land in sismic's `on entry`
(the `do` as a run-once action, 4.3), `exit` lands in `on exit`, and a
transition effect lands in the sismic transition's `action`. An assignment
emits as `name = <expr>` (`:=` to `=`), its right-hand side following the same
expression rules as guards (Section 3.3). An action body may contain **only**
assignments and `send`s: any other action kind in the body (an `accept`, a
control node, ...) is rejected fail-loud.

### 4.1 `entry action` / `entry assign` → `on entry`

*Corpus: `sm04-assignment`*

*Spec: SysML 7.18.2 (entry actions), 7.17.9 (assignment action usages)*

In SysML, an `entry action` is behavior a state runs when it is entered;
`entry assign x := e;` is the shorthand for a single assignment. Both map to the
state's `on entry`.

```sysml
state def MachineEntryShorthand {
    attribute counter : Integer := 0;
    entry; then idle;
    state idle {
        entry assign counter := counter + 1;
    }
    state running;
    transition first idle then running;
}
```

```yaml
statechart:
  name: MachineEntryShorthand
  preamble: counter = 0
  root state:
    initial: idle
    name: MachineEntryShorthand
    states:
    - name: idle
      on entry: counter = counter + 1
      transitions:
      - {target: running}
    - {name: running}
```

A slot can perform a named action usage (`entry helper;`) or an action
definition through a typed usage (`entry action work : Compute { in x = n; }`).
A body can also contain `perform helper;` or a typed `perform action`.
Quake expands each finite call at the point where the enclosing slot executes.
Assignments to machine attributes and sends retain the declaring action's
lexical references.

Action parameters and locals can also use single-valued enumeration types.
A bound input (`in x = expr`) reads the caller expression when used.
An initialized input (`in x := expr`) retains its value from call entry.
A bound `out` or `inout` shares its caller's writable storage during the
call. A subsequent statement in the same enclosing body can read the value
held at completion through the performed usage, for example `work.y`. Initialized attributes in the
action body are local to each call. Explicitly bound or uninitialized values
that cannot be supplied by this execution model receive a diagnostic.

For entry, exit, finite do and transition-effect bodies, actions without
explicit sequencing execute in declaration order. This is a deterministic
SysMLC convention, not an ordering requirement imposed by SysML declarations.
A complete explicit unconditional linear sequence of single-occurrence actions
takes precedence over declaration order: `first initialize then multiply;`
runs `initialize` before `multiply`,
regardless of where those actions are declared. Supported `then` shorthands
follow the same rule. Unsupported branching, conditional sequencing, cycles
and incomplete or disconnected sequences are rejected rather than flattened
into declaration order. Feature-chain endpoints and optional or repeated
multiplicities in explicit sequences are also unsupported; explicit `[1]`
multiplicity is accepted.

### 4.2 `exit action` / `exit assign` → `on exit`

*Corpus: `sm04-assignment`*

*Spec: SysML 7.18.2 (exit actions), 7.17.9 (assignment action usages)*

An `exit action` (or `exit assign`) runs when the state is left, and maps the
same way to the state's `on exit`:

```sysml
state def MachineExitShorthand {
    attribute counter : Integer := 1;
    entry; then idle;
    state idle {
        exit assign counter := counter - 1;
    }
    state running;
    transition first idle then running;
}
```

```yaml
statechart:
  name: MachineExitShorthand
  preamble: counter = 1
  root state:
    initial: idle
    name: MachineExitShorthand
    states:
    - name: idle
      on exit: counter = counter - 1
      transitions:
      - {target: running}
    - {name: running}
```

### 4.3 `do action` → `on entry` (run once)

*Corpus: `sm12-do-action`*

*Spec: SysML 7.18.1 (do action semantics), 7.18.2 (do actions)*

In SysML, a `do action` is behavior that runs *while* a state is active (an
ongoing activity). sismic states have no such slot, so the generator maps a `do`
body to a **run-once** action at state entry.

```sysml
state def MachineDoShorthand {
    attribute progress : Integer := 0;
    entry; then working;
    state working {
        do assign progress := progress + 1;
    }
    state finished;
    transition first working then finished;
}
```

```yaml
statechart:
  name: MachineDoShorthand
  preamble: progress = 0
  root state:
    initial: working
    name: MachineDoShorthand
    states:
    - name: working
      on entry: progress = progress + 1
      transitions:
      - {target: finished}
    - {name: finished}
```

*Why:* a sismic state has only `on entry`/`on exit`, no activity slot. Run-once
at entry is faithful for a body of assignments and sends: the activity would
run to completion anyway, and it applies uniformly to leaf, composite, root,
and region states. When a state has both `entry` and `do`, the emitted code is
entry first, then do, regardless of how they are declared: SysML starts the do
only after the entry action completes:

```yaml
on entry: "log = 1\nlog = log + 10"   # entry assign, then do action
```

A finite `do` runs once per state activation, after entry. Waiting for a
signal or time requires a resumable activity that can be cancelled on exit.
The compiler diagnoses waits, recursive calls, loops, fork/join and calls
with multiple occurrences. Cross-instance performance chains and combining
a referenced or typed body with additional site-local statements also
receive diagnostics.

### 4.4 transition effect (`do action ... then`) → `{action: ...}`

*Corpus: `sm06-transition-effect`*

*Spec: SysML 7.18.3 (transition effect), 7.17.9 (assignment action usages);
KerML 9.2.10.1 (effect ordering)*

In SysML, a transition's **effect** is behavior performed when the transition
fires, written with `do` between the trigger/guard and the `then` target. It maps
to the sismic transition's `action`. The block form (`do action { assign ... }`) and
the shorthand (`do assign x := e`, or `do send ...`, 4.5) emit identically.

```sysml
state def MachineEffect {
    attribute counter : Integer := 0;
    entry; then idle;
    state idle;
    state armed;
    state running;
    transition first idle do action { assign counter := counter + 1; } then armed;
    transition first armed then running;
}
```

```yaml
statechart:
  name: MachineEffect
  preamble: counter = 0
  root state:
    initial: idle
    name: MachineEffect
    states:
    - name: idle
      transitions:
      - {action: counter = counter + 1, target: armed}
    - name: armed
      transitions:
      - {target: running}
    - {name: running}
```

*Why:* within one transition step the order is `source on exit`, then the
transition `action`, then `target on entry` (the `sm07-firing-order` example
exercises exactly this order).

A referenced or typed transition effect runs between source exit and target
entry. The `reusable-actions` example records these phases as 2, 3 and 4,
then consumes the effect's signal in the target state.

A transition can also leave states that enclose its source. Quake runs the
exits of the source and its active substates, then the effect, then the
transition's other exits and the target entries (execution profile P23 and
P55). In this example, each action appends one digit to `trace`:

```sysml
state def M {
    attribute trace : Integer := 0;
    entry; then c;
    state c {
        exit assign trace := trace * 10 + 2;
        entry; then a;
        state a { exit assign trace := trace * 10 + 1; }
        transition first a accept Go do assign trace := trace * 10 + 3 then t;
    }
    state t { entry assign trace := trace * 10 + 4; }
}
```

`Go` gives `trace = 1324`. Sismic alone runs every exit before the transition
action and would give 1234. Because `c` declares the transition, its effect
must finish before `c` exits (P55). If `M` declared the same transition as
`transition first c.a ...`, SysML would allow either order; Quake uses the same
order (P23), whichever enclosing state declares the transition. The same holds
at any depth, for a composite source, and for an ancestor target, which exits
after the effect and is then entered again. When a composite state declares a
transition from itself, its own exit still precedes the effect, as in any parent
departure (D3). A transition that leaves no enclosing
state keeps the order of source exit, effect and target entry. The guard is
evaluated once before any exit, and the effect still reads the trigger payload.
Regions that had already finished exit before the transition starts (Section
1.6). The effect's sends are queued before those of the later exits. Sismic's
`state exited` notifications for those exits follow the effect's
`transition processed` notification, and the returned step lists the exits
in the order they ran.

### 4.5 `send new Sig(args) [to port | via port]` → `send("Sig", _sysmlc_payload=_sysmlc_new_Sig(kwargs))`

*Corpus: `sm11-send-effect`*

*Spec: SysML 7.17.7 (send action usages: `via` names the sender, `to` the
receiver); SysML 8.3.17.15 / 8.4.13.5 (an absent receiver is determined by
the sender's connections); KerML 8.3.4.8.7 (instantiation argument binding)*

In SysML, `send new Sig(args)` emits a signal, and its delivery follows the
receiver: `send ... to <own port>` targets the machine's own port, modeling a
**single-machine self-send**; `send ... via <port>` names the port as the
*sender*, so the transfer is delivered over the port's interfaces. As a
transition effect the self-send becomes a sismic `send(...)` call in the
transition's `action`; in a state's `entry`/`exit`/`do` body the same call
lands in `on entry`/`on exit`. Here the machine that sends then accepts its
own event.

```sysml
state def MachinePayload {
    attribute current : Integer := 7;
    port commPort;
    entry; then idle;
    state idle;
    state armed;
    state fired;
    transition first idle do send new Reading(current) to commPort then armed;
    transition first armed accept Reading via commPort then fired;
}
```

```yaml
statechart:
  name: MachinePayload
  preamble: |-
    from SM11_MachinePayload_types import Reading
    from SM11_MachinePayload_types import Reading as _sysmlc_new_Reading
    current = 7
  root state:
    initial: idle
    name: MachinePayload
    states:
    - name: idle
      transitions:
      - {action: 'send("Reading", _sysmlc_payload=_sysmlc_new_Reading(value=current))', target: armed}
    - name: armed
      transitions:
      - {event: Reading, target: fired}
    - {name: fired}
```

*Why:* positional and named payload arguments bind to their resolved item
fields as keywords of the type's generated class (`Reading { attribute value }`
gives `Reading(value=current)`). The instance travels under the dedicated
`_sysmlc_payload` event-data key, never as flat event keywords, because
sismic's `Event` reserves `name` and `data` and schedules by `delay`: a payload
field with one of those names would otherwise crash the send or delay the
event.
The send calls the class through the reserved `_sysmlc_new_<Type>` alias,
imported from the companion module beside the plain class name. A machine
attribute may share the type's name (`attribute Reading : Integer := 7` next
to `item def Reading`) and then rebinds the plain name in the preamble; no
model attribute starts with `_`, so the alias still names the class. An
external function named like an alias is rejected with a diagnostic.
Arguments evaluate once at the send, in constructor order. Omitted fields
carry their effective constant defaults, including inherited defaults and
defaults replaced through redefinition. For example, with `x default 7` and
`y default 9`, `new Data(y = 42)` sends `x=7, y=42`, and `new Data()` sends
`x=7, y=9`. Omitted structured fields materialize their nested values;
unspecified fields keep the class placeholder. An omitted nonconstant default is
diagnosed and must instead be supplied explicitly as a constructor argument.
Constant eligibility does not imply expression-renderer support: a direct
quantity default such as `default 0.5 [s]` is rejected with an unsupported
`Quantity` operator diagnostic during send emission. This is separate from
scalar-quantity state-machine initialization, which converts values to SI
magnitudes before rendering.
A type without application fields sends just `send("Ping")`.
The payload travels with the event, and an accepter
that binds the payload can read it: `accept reading : Reading` then `reading.value`
emits `_sysmlc_payload_of(event).value` (Section 3.7). This machine's `accept Reading` binds no name,
so it matches by type and ignores the payload.

> ⚠️ **Boundary:** a **`via` send is never delivered in a single statechart**.
> Per the spec, `via` names the *sender* port and the receiver is determined
> by the port's interfaces (`Ports` and `Interfaces` library semantics). With
> no part system there is no interface peer, so the statement is dropped
> from the emitted action and the build logs a warning. In a part system the same send
> is routed over the `interface` (see the part-system chapter). A `to` receiver
> must be the machine's own port; any other receiver (cross-machine `to`
> addressing, as in the official corpus's `send new OverTemp() to controller`) is rejected fail-loud rather than mistranslated to a
> self-send.

### 4.6 function calls in expressions

*Corpus: `native-calculations`, `sm14-call-effect`, `sm15-external`*

A scalar `calc def` can be called in guards, entry, exit, finite do actions,
transition effects, change conditions, assertions, scalar and supported quantity
initializers, and relative or absolute time expressions. Each invocation receives
the current argument values. A time trigger samples them at arming after entry
actions. An initial value (`:=`) samples when its owner activates. A persistent
equality (`=`, including an applicable `default =`) requires a proven constant.

Both `return y : Integer = expression;` and `return y : Integer; expression`
supply the result. The compiler resolves positional and named inputs against
their declared parameters. Bodies can use value-bound locals, conditional
expressions, and nested calls. A declarative `calc current : F { in x = n; }`
exposes its named return `current.y` in the owning activation. The bare name
`current` denotes the calculation occurrence. Ratio quantities use SI values in
the interpreter. Sequences, additional outputs and action steps inside a
calculation are outside this scalar profile. Runtime recursion requires a
bounded execution contract and is rejected. Closed recursive expressions can
still be evaluated by Syside when a constant is required.

The shared Python expression renderer whitelists these standard-library calls:

| SysML qualified name      | Python rendering |
| ------------------------- | ---------------- |
| `NumericalFunctions::abs` | `abs(...)`       |
| `NumericalFunctions::max` | `max(...)`       |
| `NumericalFunctions::min` | `min(...)`       |
| `TrigFunctions::sin`      | `_sin(...)`      |
| `TrigFunctions::cos`      | `_cos(...)`      |
| `TrigFunctions::tan`      | `_tan(...)`      |

```sysml
state def MachineAssignCall {
    attribute x : Real := 0.0;
    entry; then a;
    state a;
    state b;
    transition first a
        accept after 0.1 [s]
        do assign x := NumericalFunctions::max(x, 0.0)
        then b;
}
```

```yaml
statechart:
  name: MachineAssignCall
  preamble: "x = 0.0\n_n_a = 0"
  root state:
    initial: a
    name: MachineAssignCall
    states:
    - name: a
      on entry: "_n_a = _n_a + 1\nsend('_tick_a_t1', n=_n_a, delay=0.1, _sysmlc_tick=('a', '_n_a'))"
      transitions:
      - action: x = max(x, 0.0)
        event: _tick_a_t1
        guard: event.n == _n_a
        target: b
    - {name: b}
```

External `calc def` calls can be backed with `--python` on quake builds of a
state definition or of a part system. The CLI parses the Python file for
top-level synchronous `def` names and matches a SysML `calc def` by simple
name.

```sysml
package P { calc def step { in x : Real; in dt : Real; return : Real; } }

state def Ramp {
    attribute x : Real := 0.0;
    entry; then run;
    state run;
    transition first run
        accept after 0.1 [s]
        do assign x := P::step(x, 0.1)
        then run;
}
```

With `--python ramp.py`, where `ramp.py` declares `def step(x, dt): ...`, the
statechart preamble imports and uses that function:

```yaml
preamble: |
  from math import cos as _cos, sin as _sin, tan as _tan
  from ramp import step
  x = 0.0
  _n_run = 0
...
action: x = step(x, 0.1)
```

On `build`, the CLI copies the supplied module beside each generated artifact
group, once per output directory. A state-definition build therefore writes
`Ramp.yaml` and `ramp.py` together; a part-system build places the module in
the system directory beside its routing manifest and per-instance
statecharts. Python textual representations materialized from `rep` bodies
follow the same path.

If the model needs structured data, Quake also writes its generated
`*_types.py` companion there. This lets the support module import a generated
class directly. During `run`, Quake first builds and installs the companion,
then asks the core CLI to import the support module, and only then creates the
sismic interpreter. A top-level import such as
`from SM15_Ramp_types import Point` is therefore safe.

API callers may pass a loader callback through `QuakeBackend.run_state_def`
or `run_part_system`. When calling `build_statechart`/the runner directly,
they can instead make the support module importable (for example by adding its
parent directory to `sys.path`); the generated companion is installed before
sismic evaluates the preamble.

A matching explicit Python artifact takes precedence over a SysML body in every
expression context, including initializers and timers. This preserves the
implementation selected by existing builds. A bodyless declaration still needs
a matching backing function.

### 4.7 `assert constraint` in a state → invariant

*Corpus: `sm17-assert-constraints`*

*Spec: SysML 7.17.2 (constraints), KerML 7.4.5 (constraint usages)*

An asserted constraint declared directly in a `state def` or nested `state`
becomes a sismic state invariant. Sismic checks the invariant while that state
is active: a root-state invariant is effectively global for the machine, while
a nested-state invariant is checked only when that nested state is active.

```sysml
state def MachineCounterLimit {
    attribute counter : Integer := 0;
    attribute maxCount : Integer := 1;
    assert constraint belowLimit { counter <= maxCount }

    entry; then idle;
    state idle;
    transition first idle accept Tick
        do assign counter := counter + 1
        then idle;
}
```

```yaml
statechart:
  name: MachineCounterLimit
  root state:
    contract:
    - always: counter <= maxCount
    initial: idle
    name: MachineCounterLimit
    states:
    - name: idle
      transitions:
      - action: counter = counter + 1
        event: Tick
        target: idle
```

The invariant is enforced by sismic's contract runtime. A violating initial
value or a transition action that makes the expression false raises
`InvariantError`.

SysML also allows the negated form `assert not constraint { expr }`, which
asserts that the expression is false while the state is active. Quake wraps
the rendered expression, so the emitted invariant is `not (expr)`.

Function calls inside asserted constraints use the same expression renderer as
guards and assignments. Quake imports the supported trigonometric functions
under the reserved `_` aliases (`_cos`, `_sin`, `_tan`), so the sismic context
contains copyable functions instead of Python's `math` module, and a model
attribute named `cos`, `sin`, or `tan` cannot shadow them. This matters because
sismic snapshots the context while checking contracts.

> ⚠️ **Boundary:** plain, non-asserted `constraint` usages are not runtime
> checks and are ignored. `assume` and `require` constraints are not mapped here;
> they belong to a future precondition/postcondition mapping.

______________________________________________________________________

## 5. Part systems

*Corpus: `part01-two-parts`*

*Spec: SysML 7.11 (parts), 7.12 (ports), 7.14 (interfaces), 7.18.2
(exhibited states), 7.17.7 (send action usages)*

Everything above maps one `state def` to one statechart. A **part system**
lifts that to several machines running together: a top-level `part` usage
composes part instances, each typed by a `part def` that exhibits exactly one
state, and `interface` connects their ports for event transport.

```sysml
part def Plant  { port commPort; exhibit state : PlantBehavior; }
part def Tester { port commPort; exhibit state : TesterBehavior; }

part pingSystem {
    part plant : Plant;
    part tb : Tester;
    interface plant.commPort to tb.commPort;
}
```

A part def that exhibits **several named state defs** (a testbench rig,
`exhibit state plant : PlantBehavior; exhibit state tb : TesterBehavior;`)
becomes one instance per exhibit, preferably named `<usage>.<exhibit>`
(`rig.plant`, `rig.tb`). A colliding generated name receives a suffix; literal
single-exhibit usage names are reserved first, preventing exact-name
collisions in interpreters and exports. Names differing only by case can
still collide when exported to a case-insensitive filesystem. The exhibits
share the part, so no `interface` is
needed: a `via` send reaches each other exhibit that accepts its signal once,
independently of whether the accepter names a port or accepts without `via`.
The routing manifest represents this peer delivery with `target_port: null`. The same state def exhibited twice, a signal
sent by two exhibits into one accepter, and a signal sent both ways between two
exhibits are rejected; an anonymous exhibit among several is rejected by the
shared part graph.

### 5.1 top-level `part` usage → one statechart per instance + routing manifest

`sysmlc quake build <model-dir>` on a model whose single top-level part usage
is `pingSystem` (select one explicitly with `-e`) emits a directory named
after the usage: one statechart file per part instance, keyed by usage name,
plus a `routing.json` manifest recording the instances and the validated
signal routes.

```text
pingSystem/
    plant.yaml
    tb.yaml
    routing.json
```

```json
{
  "name": "pingSystem",
  "instances": [
    {
      "name": "plant",
      "definition": "Plant",
      "behavior": "Part01::PlantBehavior"
    },
    {
      "name": "tb",
      "definition": "Tester",
      "behavior": "Part01::TesterBehavior"
    }
  ],
  "routes": [
    {
      "source": "plant",
      "source_port": "commPort",
      "signal": "Pong",
      "target": "tb",
      "target_port": "commPort"
    },
    {
      "source": "tb",
      "source_port": "commPort",
      "signal": "Ping",
      "target": "plant",
      "target_port": "commPort"
    }
  ]
}
```

Each route is derived from an interface and one side's sends: a signal sent
`via` an interface port is deliverable to the peer instance on the other end.
Interface-typed connections also qualify; generic structural connections do
not establish event transport. Routing is validated at build. A `via` send
over a port with no interface peer inside a part system produces a diagnostic
naming the signal and port.

The current implementation delivers to every compatible interface peer when
several peers exist. This fan-out is an extension, not the SysML rule for
selecting one target of an outgoing transfer.

### 5.2 `send ... via port` → injected router call

Inside a part system, the `via` send of Section 4.5 emits a call to an
injected router instead of a self-`send`:

```yaml
statechart:
  name: PlantBehavior
  preamble: "from math import cos as _cos, sin as _sin, tan as _tan"
  root state:
    initial: idle
    name: PlantBehavior
    states:
    - name: idle
      transitions:
      - {event: Ping, target: pinged}
    - name: pinged
      transitions:
      - {action: '_sysmlc_route("Pong", "commPort")', target: idle}
```

`_sysmlc_route` is a reserved context name the coordinator binds per
interpreter at execution time; it queues the signal (with its payload object,
evaluated once at the send) on the connected peer's **external** queue, point-to-point, with no copy to
the sender. Two usages exhibiting the same behavior share one statechart
object; the routing stays per instance.

*Why:* per the spec, `via` names the **sender** occurrence and the receiver
must be determined from the model's interfaces, so delivery follows the
`interface`, and a send without a determinable receiver must not silently
become a self-event.

### 5.3 `sysmlc quake run` → coordinated execution on a shared clock

`sysmlc quake run <model-dir>` executes a state definition or a part system
to quiescence: one Quake `Interpreter` per part instance, all on one shared
simulated clock. The coordinator runs the interpreters to a fixpoint in
declaration order (routing signals as they are emitted), then advances the
clock to the earliest pending event (a time trigger's delayed `_tick_*`, for
example) and repeats. The run prints the macro-step trace, the final
configuration per instance, and why it stopped:

```text
Ran Part01::pingSystem:
trace:
  plant: Step@0(None, [], >['PlantBehavior', 'idle'], <[])
  tb: Step@0(None, [], >['TesterBehavior', 'ready'], <[])
  tb: Step@0.1(InternalEvent('_tick_ready_t1', ...), [Transition('ready', 'waitPong', event='_tick_ready_t1')], >['waitPong'], <['ready'])
  plant: Step@0.1(Event('Ping'), [Transition('idle', 'pinged', event='Ping')], >['pinged'], <['idle'])
  plant: Step@0.1(None, [Transition('pinged', 'idle', event=None)], >['idle'], <['pinged'])
  tb: Step@0.1(Event('Pong'), [Transition('waitPong', 'done', event='Pong')], >['done'], <['waitPong', 'done', 'TesterBehavior'])
final configuration:
  plant: PlantBehavior, idle
  tb: (final)
clock=0.1 status=quiescent, not all final
```

The stop reason is one of: **all final** (every machine ended in a final
configuration), **quiescent** (no machine can move and no event is pending),
**reached time bound** (`--until T`: events at exactly `T` still run, and the
clock is left at `T`), or **hit step cap** (`--max-steps`, default 1000; the
trace is kept and the exit code is 1). `--until` is how a deliberately
non-terminating closed-loop model is bounded. `--python <file>` composes with
`run` for both element kinds; Quake prepares generated companion types before
the CLI imports the module and starts execution (Section 4.6).

> ⚠️ **Boundary:** a part system requires uniquely named part usages and
> supported exhibited states per part def. Multiple named exhibits use the
> internal rig routing above; physical interfaces to multi-exhibit parts are
> outside this mapping.
> Cross-machine `send ... to <receiver>` stays rejected (Section 4.5); route
> the signal with `via` and an `interface` instead. `--values` is not supported
> with part systems yet.

> ⚠️ **Boundary:** ordinary physical-interface delivery is keyed by signal
> name over the port's interfaces
> and the receiving port is stamped on each event, so an accepter's `via`
> qualifier selects its port (3.2). An accepter without `via` accepts the
> signal from every port.

## 6. Feasible, not covered

These constructs raise `UnsupportedConstructError` today (or, for the initial
target, a `ValueError`/`UnsupportedConstructError` from the shared driver).
Each needs a change in `sysmlc-core`, whose state-machine walk is shared with
the other backends; quake cannot implement them alone.

| Construct                                | Intended mapping                                                                                                                                                                                          | Core change                                                                                                                                                                                          |
| ---------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| standalone `first A then B;` succession  | an eventless transition `A -> B`; `first A if g then B` gives it the guard; included in declaration order                                                                                                 | `semantics/statemachine/driver.py` `_walk_transitions` and `transitions.container_transitions` yield only `TransitionUsage`; also take owned `SuccessionAsUsage` whose source is not `start`/`entry` |
| `assert constraint` in a transition body | sismic `Transition.invariants` (a `ContractMixin`: checked before the action and again after it); attached to the real transition only, not to the extra consumer transitions of time and change triggers | `semantics/statemachine/constraints.py` `iter_scope_constraints` walks states only; `ConstraintFact` (`facts.py`) needs a transition reference                                                       |
| exhibit as entry point                   | selecting an `exhibit state` usage resolves to its state definition; none, several, or anonymous exhibits fail loudly                                                                                     | `sysml/queries.py` (the `ExhibitStateUsage` helpers) and the element dispatch in `cli.py`; `semantics/parts/graph.py` already does this for parts                                                    |
| qualified initial target (`then a.b`)    | sismic needs a direct child, so emit a synthetic `_init` basic child plus an eventless transition `_init -> a.b`                                                                                          | `semantics/statemachine/states.py` `resolve_initial` rejects non-direct targets before quake sees them; the driver (`_walk_states`) must pass the qualified path through                             |
| submachine reuse (`state s1 : Sub;`)     | inline expansion of `Sub` under `s1` with `s1::x`-style names; per-instance attribute renaming (the preamble is flat), recursion rejected                                                                 | `semantics/statemachine/states.py` `state_kind` ignores typing; `driver.py` `_walk_states`/`_bind_attributes` must expand typed usages and rename attributes                                         |
| derived `=` bindings                     | snapshot today; track by inline substitution of the bound expression at each use                                                                                                                          | `semantics/statemachine/bindings.py`                                                                                                                                                                 |

## 7. Stays rejected (UNFEASIBLE or by design)

Every construct without a mapping raises `UnsupportedConstructError`; quake
never silently drops one. Constructs marked **Feasible, not covered** in the table are
rejected until their mapping lands (Section 6). The constructs below are **UNFEASIBLE**:
sismic has no faithful equivalent, so they stay rejected by design.

| Construct                                                              | Why                                                                                                                                                             |
| ---------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| ongoing `do` bodies (`accept`, loops, event- or time-gated activities) | a sismic action is a run-to-completion Python snippet; nothing can suspend it and resume on a later event. Finite terminating bodies fuse into `on entry` (4.3) |
| a C-only textual representation of a calc def                          | quake executes Python; the error names the cause (only `C` representations found)                                                                               |
| a standalone `via` send with no connection                             | delivered nowhere; warned at build, never an error (rosetta also voids it)                                                                                      |
| an `accept E via p` signal arriving on another port                    | discarded: the accepter's guard rejects the foreign port (3.2); the event is not an error                                                                       |
| exact `accept when` change events (an inter-step pulse)                | sismic offers no hook on context change; the condition is sampled once per macro step (3.6), so a faithful event is impossible                                  |

Quake also rejects these names, as rosetta rejects its own reserved names:

| Construct                                              | Why                                                                       |
| ------------------------------------------------------ | ------------------------------------------------------------------------- |
| a state named like its state def                       | sismic names the root state after the def, and state names must be unique |
| a state whose name (or a path segment) starts with `_` | the `_` namespace is reserved for generated machinery                     |
| an attribute named `abs`, `max` or `min`               | it would shadow the builtin that the library-function mapping renders to  |
| an attribute whose name starts with `_`                | reserved for generated machinery                                          |
