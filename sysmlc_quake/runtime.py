"""Sismic execution with logical arrivals and activation eligibility."""

from __future__ import annotations

from bisect import bisect_left, bisect_right, insort_right
from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING, Any

from sismic.code import PythonEvaluator
from sismic.interpreter import Interpreter as SismicInterpreter
from sismic.model import (
    Event,
    FinalState,
    InternalEvent,
    MicroStep,
    Statechart,
    Transition,
)

from sysmlc_quake.codegen import TICK_METADATA_KEY
from sysmlc_quake.parallel_entry import ordered_initial_step
from sysmlc_quake.runtime_metadata import (
    COMPLETIONS,
    RUNTIME_CONTEXT_KEY,
    read_runtime_metadata,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from sismic.clock import Clock
    from sismic.model import MacroStep
    from sismic.model.elements import StateMixin

Tag = tuple[float, int]


def _exit_positions(
    chart: Statechart, region_children: Mapping[str, Sequence[str]]
) -> dict[str, tuple[int, int]]:
    """Number states in post-order, with regions in declaration order.

    Sorting an exit set by these numbers exits each region's active subtree,
    innermost first, before the next declared region, and a parent after
    its children. A compound state has at most one active child, so its
    sibling order is immaterial.

    Args:
        chart: The executing statechart.
        region_children: Direct region names in source order for each
            parallel state.

    Returns:
        For each state, the first number in its subtree and its own number.
    """
    positions: dict[str, tuple[int, int]] = {}

    def visit(name: str) -> None:
        first = len(positions)
        regions = region_children.get(name)
        children = regions if regions is not None else chart.children_for(name)
        for child in children:
            visit(child)
        positions[name] = (first, len(positions))

    if chart.root is not None:
        visit(chart.root)
    return positions


@dataclass
class _Arrival:
    """An occurrence with an immutable arrival position and activation set."""

    tag: Tag
    order: int
    event: Event
    eligible: dict[str, int] | None = None
    dispatch_tag: Tag | None = None
    tie_classified: bool = False
    claimed_source: str | None = None


@dataclass
class _ParentHold:
    """One parent occurrence and the tied descendant offers it awaits."""

    parent: str
    arrival: _Arrival
    offers: dict[int, _Arrival]
    shared_sources: set[str]
    dispatch_tag: Tag | None = None


class _RegionExits(MicroStep):
    """Exit ready siblings after their selected transitions stabilize."""

    def __init__(self, parent: str, exited_states: list[str], tag: Tag) -> None:
        super().__init__(exited_states=exited_states)
        self.parent = parent
        self.tag = tag


class _Evaluator(PythonEvaluator):
    """Capture send phases before Sismic reports buffered notifications."""

    def execute_on_entry(self, state: StateMixin) -> list[Event]:
        interpreter = self._interpreter
        interpreter._activate(state.name)
        previous = interpreter._phase_tag
        interpreter._phase_tag = interpreter._entry_tag
        try:
            return super().execute_on_entry(state)
        finally:
            interpreter._phase_tag = previous

    def _execute_code(
        self,
        code: str | None,
        *,
        additional_context: Mapping[str, Any] | None = None,
    ) -> list[Event]:
        events = super()._execute_code(
            code, additional_context=additional_context
        )
        for event in events:
            if isinstance(event, InternalEvent):
                self._interpreter._send_tags[id(event)] = (
                    self._interpreter._phase_tag
                )
        return events


class Interpreter(SismicInterpreter):
    """Execute a Quake artifact, preserving logical arrival positions.

    ``queue`` offers ordered arrivals. ``queue_at`` supplies explicit
    (elapsed seconds, microstep) positions, including genuine ties. A state's
    target activation follows its departure by one microstep. Own-port sends
    arrive after their sending phase without advancing elapsed time.

    Sismic still evaluates actions, selects same-event hierarchical conflicts,
    applies transitions, stabilizes configurations and checks contracts.
    """

    def __init__(
        self,
        statechart: Statechart,
        *,
        initial_context: Mapping[str, Any] | None = None,
        clock: Clock | None = None,
        ignore_contract: bool = False,
    ) -> None:
        """Initialize an executor for a generated or imported Quake chart.

        Args:
            statechart: The generated or Sismic-imported statechart.
            initial_context: Additional model context, including routing.
            clock: Elapsed-time clock, defaulting to Sismic's simulated clock.
            ignore_contract: Disable Sismic contract checking when true.

        Raises:
            ValueError: If the artifact runtime metadata is unsupported.
        """
        self._runtime_metadata = read_runtime_metadata(statechart)
        regions = self._runtime_metadata["region_children"]
        self._exit_positions = _exit_positions(statechart, regions)
        self._region_finals = {
            child: region
            for siblings in regions.values()
            for region in siblings
            for child in statechart.children_for(region)
            if isinstance(statechart.state_for(child), FinalState)
        }
        self._completed_parents: set[str] = set()
        self._completion_offers: set[str] = set()
        self._ready_regions: dict[str, dict[str, str]] = {}
        self._checkpoint_input: Tag | None = None
        self._arrivals: list[_Arrival] = []
        # Every arrival before this bound has its eligibility snapshot.
        self._next_snapshot: Tag | None = None
        self._sources: dict[str, set[str]] = {}
        self._parent_signals: set[str] = set()
        for transition in statechart.transitions:
            if transition.event is not None:
                self._sources.setdefault(transition.event, set()).add(
                    transition.source
                )
                if statechart.children_for(transition.source):
                    self._parent_signals.add(transition.event)
        self._parent_inputs: list[_Arrival] = []
        self._checked_parent_tag: Tag = (-1, 0)
        self._classified_head_tag: Tag | None = None
        self._claimants: dict[str, _Arrival] = {}
        self._holds: list[_ParentHold] = []
        self._order = 0
        self._cursor: Tag = (clock.time if clock is not None else 0, 0)
        self._phase_tag = self._cursor
        self._entry_tag = self._cursor
        self._send_tags: dict[int, Tag] = {}
        self._generations: dict[str, int] = {}
        self._activation_tags: dict[str, Tag] = {}
        self._selected: _Arrival | None = None
        self._ordered_positions: dict[float, int] = {}
        self._own_positions: dict[float, int] = {}
        self._execution_time: float | None = None
        super().__init__(
            statechart,
            evaluator_klass=_Evaluator,
            initial_context={
                **(initial_context or {}),
                RUNTIME_CONTEXT_KEY: True,
                COMPLETIONS: self._completion_offers,
            },
            clock=clock,
            ignore_contract=ignore_contract,
        )

    @property
    def time(self) -> float:
        """Logical elapsed time of execution, bounded by the caller clock."""
        if self._execution_time is not None:
            return self._execution_time
        return self._time

    @property
    def logical_tag(self) -> Tag:
        """Position reached by execution, independently of elapsed time."""
        return self._cursor

    def activation_tag(self, state: str) -> Tag:
        """Return the logical start of a state's latest activation."""
        return self._activation_tags[state]

    def execute_once(self) -> MacroStep | None:
        """Execute the next step up to the caller's inclusive clock horizon.

        Settle automatic work at its current position before advancing to
        the next pending arrival. Sismic reads the logical execution time
        throughout each step; the supplied clock is never rewound.
        """
        horizon = self.clock.time
        self._execution_time = self._cursor[0]
        self._send_tags.clear()
        try:
            while True:
                step = super().execute_once()
                if step is not None or self.time >= horizon:
                    return step
                # The current position is settled. Obsolete timers must not
                # introduce intermediate readings or hold back catch-up.
                pending = self.next_event_time()
                self._execution_time = min(
                    horizon, pending if pending is not None else horizon
                )
        finally:
            self._time = self.time
            self._execution_time = None
            self._send_tags.clear()

    def queue_at(
        self, time: float, microstep: int, *events: str | Event
    ) -> Interpreter:
        """Offer events at an explicit logical position, with ties preserved.

        Args:
            time: Nonnegative finite elapsed seconds of arrival.
            microstep: Nonnegative logical position at that clock reading.
            *events: Events arriving together, with payloads unchanged.

        Returns:
            This interpreter, for chaining.

        Raises:
            ValueError: If the position is invalid or precedes execution.
        """
        tag = (time, microstep)
        if (
            not isfinite(time)
            or time < 0
            or not isinstance(microstep, int)
            or microstep < 0
            or tag < self._cursor
        ):
            raise ValueError("Arrival must not precede the logical cursor")
        for event in events:
            self._append(Event(event) if isinstance(event, str) else event, tag)
        return self

    def pending_times(self) -> tuple[float, ...]:
        """Return scheduled times after discarding obsolete timer instances."""
        stale = [arrival for arrival in self._arrivals if self._stale(arrival)]
        if stale:
            expired = {arrival.order for arrival in stale}
            self._arrivals[:] = [
                a for a in self._arrivals if a.order not in expired
            ]
            for slot in self._holds:
                for order in expired:
                    slot.offers.pop(order, None)
        return tuple(arrival.tag[0] for arrival in self._arrivals)

    def next_event_time(self) -> float | None:
        """Return the earliest scheduled time, discarding obsolete heads."""
        while self._arrivals and self._stale(self._arrivals[0]):
            self._remove_arrival(self._arrivals[0])
        return self._arrivals[0].tag[0] if self._arrivals else None

    def _stale(self, arrival: _Arrival) -> bool:
        metadata = arrival.event.data.get(TICK_METADATA_KEY)
        if metadata is None:
            return False
        source, counter = metadata
        return (
            source not in self._configuration
            or arrival.event.n != self.context[counter]
        )

    def _append(self, event: Event, tag: Tag) -> None:
        arrival = _Arrival(tag, self._order, event)
        if self._next_snapshot is None or tag < self._next_snapshot:
            self._next_snapshot = tag
        if (
            event.name in self._parent_signals
            and TICK_METADATA_KEY not in event.data
        ):
            if tag == self._classified_head_tag:
                self._classified_head_tag = None
            if self._claimants and tag <= self._checked_parent_tag:
                # A caller resumed a paused position with another claimant.
                self._checked_parent_tag = (-1, 0)
            insort_right(
                self._parent_inputs, arrival, key=lambda a: (a.tag, a.order)
            )
        insort_right(self._arrivals, arrival, key=lambda a: (a.tag, a.order))
        self._order += 1

    def _queue_event(self, event: Event) -> None:
        if isinstance(event, InternalEvent):
            phase = self._send_tags.pop(id(event), self._phase_tag)
            delay = event.data.get("delay", 0)
            if event.data.get(TICK_METADATA_KEY) is not None:
                tag = (phase[0] + delay, 0) if delay else phase
            else:
                time = phase[0] + delay
                microstep = 0 if delay else phase[1] + 1
                # Preserve sequential sends within this execution step.
                # Independent steps at one tag start their own sequence.
                microstep = max(
                    microstep, self._own_positions.get(time, -1) + 1
                )
                self._own_positions[time] = microstep
                tag = (time, microstep)
        else:
            time = self.clock.time + event.data.get("delay", 0)
            minimum = self._cursor[1] if time == self._cursor[0] else 0
            microstep = max(minimum, self._ordered_positions.get(time, -1) + 1)
            self._ordered_positions[time] = microstep
            tag = (time, microstep)
        self._append(event, tag)

    def _activate(self, state: str) -> None:
        self._completion_offers.discard(state)
        self._generations[state] = self._generations.get(state, 0) + 1
        self._activation_tags[state] = self._entry_tag

    def _freeze_arrivals(self, tag: Tag) -> None:
        # Only arrivals present at this selector boundary share a snapshot.
        # Sends buffered during a transition must see its initial descent.
        first = self._next_snapshot
        if first is None or tag < first:
            return
        start = bisect_left(self._arrivals, first, key=lambda a: a.tag)
        previous = None
        self._next_snapshot = None
        for index in range(start, len(self._arrivals)):
            arrival = self._arrivals[index]
            if arrival.tag > tag:
                self._next_snapshot = arrival.tag
                break
            if arrival.eligible is None:
                if arrival.tag != previous:
                    snapshot = self._activation_snapshot(arrival.tag)
                    previous = arrival.tag
                arrival.eligible = snapshot

    def _activation_snapshot(self, tag: Tag) -> dict[str, int]:
        return {
            state: self._generations[state]
            for state in self._configuration
            if self._activation_tags[state] <= tag
        }

    def _matching_sources(self, arrival: _Arrival) -> set[str]:
        assert arrival.eligible is not None
        return {
            source
            for source in self._sources.get(arrival.event.name, ())
            if source in self._configuration
            and arrival.eligible.get(source) == self._generations[source]
        }

    def _parent_source(self, arrival: _Arrival) -> str | None:
        """A shared signal remains shared if its child subsequently leaves."""
        if (
            arrival.event.name not in self._parent_signals
            or TICK_METADATA_KEY in arrival.event.data
        ):
            return None
        assert arrival.eligible is not None
        original = self._sources[arrival.event.name].intersection(
            arrival.eligible
        )
        if len(original) == 1:
            source = next(iter(original))
            if (
                source in self._configuration
                and self._generations[source] == arrival.eligible[source]
            ):
                return source
        return None

    def _admit_parents(self, tag: Tag, busy: set[str]) -> None:
        """Freeze only the offers already present at this selector boundary."""
        self._freeze_arrivals(tag)
        by_ancestor: dict[str, dict[int, _Arrival]] = {}
        parents: list[tuple[str, _Arrival]] = []
        competitors: set[str] = set()
        seen: set[str] = set()
        shared: set[str] = set()
        start = bisect_left(self._arrivals, tag, key=lambda a: a.tag)
        end = bisect_right(self._arrivals, tag, lo=start, key=lambda a: a.tag)
        for arrival in self._arrivals[start:end]:
            if self._stale(arrival):
                continue
            sources = self._matching_sources(arrival)
            shared.update(seen.intersection(sources))
            seen.update(sources)
            for source in sources:
                for ancestor in self.statechart.ancestors_for(source):
                    by_ancestor.setdefault(ancestor, {})[arrival.order] = (
                        arrival
                    )
            parent = self._parent_source(arrival)
            if parent is not None:
                parents.append((parent, arrival))
            else:
                competitors.update(sources)
        claims: dict[str, _Arrival] = {}
        for parent, arrival in parents:
            offers = by_ancestor.get(parent, {})
            if arrival.claimed_source is not None or (
                parent not in busy and (arrival.tie_classified or not offers)
            ):
                continue
            existing = self._claimants.get(parent)
            if parent in claims or (
                existing is not None and self._parent_source(existing) == parent
            ):
                raise ValueError(
                    f"Overlapping retained occurrences for {parent}"
                )
            claims[parent] = arrival
        for _, arrival in parents:
            arrival.tie_classified = True
        for parent, arrival in claims.items():
            # A competitor changes arbitration, not the capacity of an
            # activation. The original claimant stays registered until consumed.
            self._claimants[parent] = arrival
            arrival.claimed_source = parent
            self._checked_parent_tag = min(self._checked_parent_tag, tag)
            if parent not in competitors:
                self._holds.append(
                    _ParentHold(
                        parent, arrival, by_ancestor.get(parent, {}), shared
                    )
                )

    def _admit_during_automatic(self, transitions: list[Transition]) -> None:
        # Only a due parent input under actual selected work needs a slot.
        # Independent automatic rounds need no second scan of the tied batch.
        if not self._parent_inputs or self._parent_inputs[0].tag > self._cursor:
            return
        busy = {
            parent
            for transition in transitions
            for parent in self.statechart.ancestors_for(transition.source)
        }
        for pending in self._parent_inputs:
            if pending.tag > self._cursor:
                break
            if pending.claimed_source is not None:
                continue
            if self._parent_source(pending) in busy:
                self._admit_parents(pending.tag, busy)
                self._check_overlap()

    def _admit_tie(self, head: _Arrival) -> _Arrival:
        if (
            self._parent_inputs
            and self._parent_inputs[0].tag == head.tag
            and head.tag != self._classified_head_tag
            and len(self._arrivals) > 1
            and self._arrivals[1].tag == head.tag
        ):
            self._admit_parents(head.tag, set())
            self._classified_head_tag = head.tag
            if self._holds:
                offer = self._offer()
                assert offer is not None
                return offer
        return head

    def _offer(self) -> _Arrival | None:
        if self._holds:
            self.next_event_time()
            blocked = set()
            for slot in self._holds:
                while slot.offers:
                    offer = next(iter(slot.offers.values()))
                    if not self._stale(offer):
                        break
                    self._remove_arrival(offer)
                if self._parent_source(slot.arrival) and slot.offers:
                    blocked.add(slot.arrival.order)
            return next(
                a
                for a in self._arrivals
                if a.order not in blocked and not self._stale(a)
            )
        return self._arrivals[0] if self.next_event_time() is not None else None

    def _remove_arrival(self, arrival: _Arrival) -> None:
        self._arrivals.remove(arrival)
        if (
            arrival.event.name in self._parent_signals
            and TICK_METADATA_KEY not in arrival.event.data
        ):
            self._parent_inputs.remove(arrival)
            parent = arrival.claimed_source
            if parent is not None and self._claimants.get(parent) is arrival:
                del self._claimants[parent]
        for slot in self._holds:
            slot.offers.pop(arrival.order, None)

    def _check_overlap(self) -> None:
        # The admission pass checked the initial tie. Inspect subsequent
        # parent inputs once each as their original positions become due.
        if self._cursor <= self._checked_parent_tag:
            return
        start = bisect_right(
            self._parent_inputs, self._checked_parent_tag, key=lambda a: a.tag
        )
        end = bisect_right(
            self._parent_inputs, self._cursor, lo=start, key=lambda a: a.tag
        )
        if start != end:
            for other in self._parent_inputs[start:end]:
                parent = self._parent_source(other)
                owner = (
                    self._claimants.get(parent) if parent is not None else None
                )
                if (
                    owner is not None
                    and (other.tag, other.order) > (owner.tag, owner.order)
                    and self._parent_source(owner) == parent
                ):
                    raise ValueError(
                        f"Overlapping retained occurrences for {parent}"
                    )
        self._checked_parent_tag = self._cursor

    def _eligible_states(self, arrival: _Arrival) -> set[str]:
        assert arrival.eligible is not None
        return {
            state
            for state, generation in arrival.eligible.items()
            if state in self._configuration
            and self._generations[state] == generation
        }

    def _select_event(self, *, consume: bool = False) -> Event | None:
        if self._selected is None:
            return None
        arrival = self._selected
        if consume:
            self._remove_arrival(arrival)
            self._selected = None
        return arrival.event

    def _create_stabilization_step(
        self, names: Iterable[str]
    ) -> MicroStep | None:
        regions = self._runtime_metadata["region_children"]
        if regions:
            active = names if isinstance(names, set) else set(names)
            step = ordered_initial_step(
                self.statechart, active, regions, self._completed_parents
            )
            if self._completed_parents and step is None:
                # An exhausted parallel state stays available for its join
                # or a later parent departure. Its regions have exited.
                leaves = set(self.statechart.leaf_for(active))
                root = self.statechart.root
                if root in leaves and root in self._completed_parents:
                    return MicroStep(exited_states=[root])
                return super()._create_stabilization_step(
                    leaves - self._completed_parents
                )
            return step or super()._create_stabilization_step(active)
        return super()._create_stabilization_step(names)

    def _compute_steps(self) -> list[MicroStep]:
        self._own_positions.clear()
        head = self._offer()
        if self._initialized and head is not None and head.tag <= self._cursor:
            head = self._admit_tie(head)
        if self._ready_regions:
            # A selected transition can cancel a timer that was tied with
            # its input. Decide against the live queue before reading guards.
            due: list[MicroStep] = [
                self._finalize_regions(parent, self._entry_tag)
                for parent in list(self._ready_regions)
                if head is None
                or head.tag != self._checkpoint_input
                or self._addresses_ancestor(head, parent)
            ]
            if due:
                return due
        previous_tag = self.logical_tag
        steps = self._select_steps(head)
        if not self._region_finals:
            return steps
        earlier: list[MicroStep] = []
        if self._ready_regions:
            # Keep the actual selection and its guard results. An automatic
            # round starts a new checkpoint. A transition that leaves the
            # parallel subtree must also finish its pending regions first.
            departing = {s for step in steps for s in step.exited_states}
            for parent in list(self._ready_regions):
                if self._selected is None or not departing.isdisjoint(
                    self._ready_regions[parent]
                ):
                    earlier.append(self._finalize_regions(parent, previous_tag))
            if earlier:
                # Sismic consumes the event on the first step of a selection.
                if steps:
                    earlier[0].event = steps[0].event
                removed = {s for step in earlier for s in step.exited_states}
                for step in steps:
                    step.exited_states[:] = [
                        s for s in step.exited_states if s not in removed
                    ]
        for step in steps:
            for name in step.entered_states:
                region = self._region_finals.get(name)
                if region is not None:
                    parent = self.statechart.parent_for(region)
                    assert parent is not None
                    self._ready_regions.setdefault(parent, {})[region] = name
        for parent in list(self._ready_regions):
            if not self._awaits_tied_sibling(parent):
                steps.append(self._finalize_regions(parent, self._entry_tag))
        return earlier + steps if earlier else steps

    def _awaits_tied_sibling(self, parent: str) -> bool:
        chosen = self._selected
        if chosen is None:
            return False
        following = next((a for a in self._arrivals if a is not chosen), None)
        if following is None or following.tag != chosen.tag:
            return False
        remaining = (
            self._configuration.intersection(
                self._runtime_metadata["region_children"][parent]
            )
            - self._ready_regions[parent].keys()
        )
        if remaining:
            self._checkpoint_input = chosen.tag
        return bool(remaining)

    def _addresses_ancestor(self, arrival: _Arrival, parent: str) -> bool:
        # Inspect the incoming occurrence's eligible sources, without
        # evaluating its guard. An intervening ancestor input observes the
        # exits already due even when its own guard subsequently declines.
        ancestors = {parent, *self.statechart.ancestors_for(parent)}
        return not ancestors.isdisjoint(self._matching_sources(arrival))

    def _finalize_regions(self, parent: str, tag: Tag) -> _RegionExits:
        finals = self._ready_regions.pop(parent)
        exited = []
        for region in self._runtime_metadata["region_children"][parent]:
            if region in finals:
                exited.extend((finals[region], region))
        return _RegionExits(parent, exited, tag)

    def _select_steps(self, head: _Arrival | None) -> list[MicroStep]:
        if self.time > self._cursor[0]:
            self._ordered_positions.pop(self._cursor[0], None)
            self._cursor = (self.time, 0)
        if not self._initialized:
            self._phase_tag = self._entry_tag = self._cursor
            return super()._compute_steps()

        if self._claimants:
            self._freeze_arrivals(self._cursor)
            self._check_overlap()
        automatic = super()._select_transitions(None, self._configuration)
        # Sismic has considered the enabled alternatives in declaration
        # priority order. A declined completion is spent in this round.
        self._completion_offers.clear()
        if automatic:
            if not self._claimants:
                self._freeze_arrivals(self._cursor)
            self._admit_during_automatic(automatic)
            self._phase_tag = self._cursor
            self._entry_tag = (self._cursor[0], self._cursor[1] + 1)
            return self._create_steps(None, self._sort_transitions(automatic))

        if head is None or head.tag[0] > self.time:
            return []
        head = self._admit_tie(head)
        group = None
        if (
            head.event.name in self._parent_signals
            and TICK_METADATA_KEY in head.event.data
            and len(self._arrivals) > 1
            and self._arrivals[1].tag == head.tag
        ):
            group = self._tied_offers(head.tag)
            self._order_deadline(group, head.event.data[TICK_METADATA_KEY][0])
            head = group[0]
        slot = next(
            (h for h in self._holds if h.arrival is head), None
        ) or next((h for h in self._holds if head.order in h.offers), None)
        tag = head.tag
        if slot is not None and head is slot.arrival:
            self._holds.remove(slot)
            head.dispatch_tag = self._cursor
            sources = self._matching_sources(head)
            transitions = (
                super()._select_transitions(head.event, sources)
                if sources
                else []
            )
            return self._delivery_steps(head, transitions)
        if head.eligible is None:
            head.eligible = self._activation_snapshot(tag)
        sources_for_head = self._matching_sources(head)
        if not sources_for_head:
            # Declining an irrelevant input cannot change any activation.
            # Avoid rescanning an entire tied batch for every such input.
            return self._delivery_steps(head, [])
        if group is None and len(sources_for_head) > 1:
            group = self._tied_offers(tag)
        if (
            len(sources_for_head) > 1
            and group is not None
            and not any(
                arrival is not head
                and not sources_for_head.isdisjoint(
                    self._matching_sources(arrival)
                )
                for arrival in group
            )
        ):
            # Postorder visits each region in declaration order and offers a
            # shared ancestor the arrival only after its descendants decline.
            head_transitions: list[Transition] = []
            for source in sorted(
                sources_for_head, key=lambda s: self._exit_positions[s][1]
            ):
                head_transitions = super()._select_transitions(
                    head.event, {source}
                )
                if head_transitions:
                    break
        else:
            head_transitions = super()._select_transitions(
                head.event,
                self._eligible_states(head)
                if slot is None
                else sources_for_head,
            )
        if not head_transitions:
            # Decline this disabled arrival in insertion order. Cross-source
            # ties are not reordered to retry it after another event's effect.
            return self._delivery_steps(head, [])
        if slot is not None:
            if slot.dispatch_tag is None:
                slot.dispatch_tag = max(self._cursor, tag)
            head.dispatch_tag = slot.dispatch_tag
            if slot.shared_sources.isdisjoint(sources_for_head):
                return self._delivery_steps(head, head_transitions)
        if group is None:
            group = self._tied_offers(tag)
        for arrival in group:
            if arrival.dispatch_tag is None:
                arrival.dispatch_tag = max(self._cursor, tag)
        # Only evaluate competing sources together. Evaluating a separate
        # region's guard early would move its read before the preceding
        # region's effect, changing Sismic's independent-region behavior.
        sources = [self._matching_sources(arrival) for arrival in group]
        related = set(sources[0])
        previous: set[str] | None = None
        while previous != related:
            previous = related.copy()
            for source_set in sources:
                if related & source_set:
                    related.update(source_set)
        candidates: list[tuple[_Arrival, list[Transition]]] = [
            (head, head_transitions)
        ]
        for index, arrival in enumerate(group[1:], start=1):
            if not (sources[index] & related):
                continue
            eligible = (
                self._eligible_states(arrival)
                if slot is None
                else sources[index]
            )
            candidates.append(
                (arrival, super()._select_transitions(arrival.event, eligible))
            )
        # Compare declaration priorities only at a common source. Unrelated
        # regions retain arrival order and Sismic's hierarchy rules.
        ranks: dict[str, int] = {}
        owners: dict[tuple[str, int], _Arrival] = {}
        for arrival, transitions in candidates:
            for transition in transitions:
                key = (transition.source, transition.priority)
                if key in owners and owners[key] is not arrival:
                    raise ValueError(
                        "Unordered simultaneous payloads enabling the same "
                        "declaration are not supported; supply arrival order"
                    )
                owners[key] = arrival
                ranks[transition.source] = max(
                    ranks.get(transition.source, transition.priority),
                    transition.priority,
                )
        chosen, transitions = candidates[0]
        for arrival, possible in candidates:
            winning = [t for t in possible if t.priority == ranks[t.source]]
            if winning:
                chosen, transitions = arrival, winning
                break
        return self._delivery_steps(chosen, transitions)

    def _order_deadline(self, group: list[_Arrival], parent: str) -> None:
        """Let an already-due arrival at a child's natural final run first."""
        others = group[1:]
        sources = [self._matching_sources(arrival) for arrival in others]
        if any(
            parent in matches and TICK_METADATA_KEY not in arrival.event.data
            for arrival, matches in zip(others, sources, strict=True)
        ):
            # A signal competing with the watchdog retains ordinary
            # same-source declaration priority. Other watchdogs can wait
            # together and arbitrate normally if completion declines.
            return
        finals = {
            child
            for child in self.statechart.children_for(parent)
            if isinstance(state := self.statechart.state_for(child), FinalState)
            and state.on_entry
        }
        if not finals:
            return
        for index, matches in enumerate(sources):
            if not matches or any(
                parent not in self.statechart.ancestors_for(source)
                for source in matches
            ):
                continue
            # The normal selector compares all tied offers at a common
            # source. Promoting one could promote a different, nonfinal
            # transition through that comparison.
            if any(
                i != index and not matches.isdisjoint(other)
                for i, other in enumerate(sources)
            ):
                continue
            arrival = others[index]
            # A paused parent hold only waits for its original child offers.
            # A later offer at that same tag cannot join its admitted batch.
            if any(
                arrival.order not in slot.offers
                and any(
                    slot.parent in self.statechart.ancestors_for(source)
                    for source in matches
                )
                for slot in self._holds
            ):
                continue
            possible = self.statechart.transitions_with(arrival.event.name)
            if all(t.target in finals for t in possible if t.source in matches):
                group.insert(0, group.pop(index + 1))
                return

    def _tied_offers(self, tag: Tag) -> list[_Arrival]:
        """Return live, unheld offers sharing this selection boundary."""
        self._freeze_arrivals(tag)
        group: list[_Arrival] = []
        held = {pending.arrival.order for pending in self._holds}
        for arrival in self._arrivals:
            if arrival.tag != tag:
                break
            if arrival.order not in held and not self._stale(arrival):
                group.append(arrival)
        return group

    def _create_steps(
        self, event: Event | None, transitions: Iterable[Transition]
    ) -> list[MicroStep]:
        """Order each selected exit set by source, then by region.

        Sismic still selects which states exit. The transition source and
        its active descendants exit first, innermost first. The remaining
        states then exit each region's active subtree in declaration order,
        each parent after its children.
        """
        steps = super()._create_steps(event, transitions)
        positions = self._exit_positions
        for step in steps:
            first, last = positions[step.transition.source]
            step.exited_states.sort(
                key=lambda name: (
                    not first <= positions[name][1] <= last,
                    positions[name][1],
                )
            )
        return steps

    def _delivery_steps(
        self, chosen: _Arrival, transitions: list[Transition]
    ) -> list[MicroStep]:
        self._selected = chosen
        if chosen.dispatch_tag is None:
            chosen.dispatch_tag = max(self._cursor, chosen.tag)
        self._phase_tag = chosen.dispatch_tag
        self._cursor = max(self._cursor, self._phase_tag)
        self._entry_tag = (self._phase_tag[0], self._phase_tag[1] + 1)
        if not transitions:
            return [MicroStep(event=chosen.event)]
        if len(transitions) > 1:
            source = min(
                transitions, key=lambda t: self._exit_positions[t.source][1]
            ).source
            transitions = [t for t in transitions if t.source == source]
        return self._create_steps(
            chosen.event, self._sort_transitions(transitions)
        )

    def _apply_step(self, step: MicroStep) -> MicroStep:
        if step.transition is not None:
            self._own_positions.clear()
        phase = self._phase_tag
        if isinstance(step, _RegionExits):
            self._phase_tag = step.tag
        try:
            result = self._apply_in_effect_order(step)
        finally:
            self._phase_tag = phase
        if self._completed_parents:
            self._completed_parents.difference_update(step.exited_states)
        if isinstance(step, _RegionExits):
            siblings = self._runtime_metadata["region_children"][step.parent]
            if self._configuration.isdisjoint(siblings):
                self._completed_parents.add(step.parent)
                self._completion_offers.add(step.parent)
        if step.entered_states:
            self._cursor = max(self._cursor, self._entry_tag)
        return result

    def _apply_in_effect_order(self, step: MicroStep) -> MicroStep:
        """Apply a step, running its effect right after its source exits.

        The transition source and its active descendants exit first, then
        the effect runs, then the step's other exits and its entries. Sismic
        applies the two parts in turn, keeping the selected exit order within
        each part, with its contract checks, notifications and sends. Sismic
        records history memory from the configuration at the start of each
        part; Quake does not generate history states.

        Args:
            step: A selected transition, stabilization or region-exit step.

        Returns:
            The applied step, listing its exits in the order they ran and
            its sends in the order they were made.
        """
        transition = step.transition
        if transition is None:
            return super()._apply_step(step)
        source = {
            transition.source,
            *self.statechart.descendants_for(transition.source),
        }
        own = [name for name in step.exited_states if name in source]
        rest = [name for name in step.exited_states if name not in source]
        if not rest:
            return super()._apply_step(step)
        departure = super()._apply_step(
            MicroStep(
                event=step.event, transition=transition, exited_states=own
            )
        )
        arrival = super()._apply_step(
            MicroStep(
                event=step.event,
                entered_states=step.entered_states,
                exited_states=rest,
            )
        )
        return MicroStep(
            event=step.event,
            transition=transition,
            entered_states=step.entered_states,
            exited_states=own + rest,
            sent_events=departure.sent_events + arrival.sent_events,
        )
