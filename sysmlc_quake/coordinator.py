"""Runtime coordinator for quake part-system artifacts."""

from __future__ import annotations

import enum
from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sismic.clock import SimulatedClock
from sismic.model import Event

from sysmlc_quake.codegen import (
    ROUTER_CONTEXT_KEY,
    VIA_DATA_KEY,
)
from sysmlc_quake.runtime import Interpreter

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping
    from typing import Any

    from sismic.model import MacroStep
    from sysmlc.semantics.parts.routing import PortSignalRoute

    from sysmlc_quake.parts import QuakePartSystem, RigSignalRoute


@dataclass(frozen=True)
class CoordinatedStep:
    """A sismic macro step annotated with the part instance that ran it."""

    instance: str
    step: MacroStep


class _RoutedEvent(Event):
    """An event delivered through a connection, stamped with its port."""

    __slots__ = (VIA_DATA_KEY,)


class StopReason(enum.Enum):
    """Why ``run_to_quiescence`` stopped driving the interpreters."""

    FINAL = "all final"
    QUIESCENT = "quiescent, not all final"
    TIME_BOUND = "reached time bound"
    STEP_CAP = "hit step cap"


class PartSystemCoordinator:
    """Drive one interpreter per part instance on a shared logical clock."""

    def __init__(self, system: QuakePartSystem) -> None:
        """Initialize the coordinator.

        Args:
            system: Built quake part-system artifact.
        """
        self._clock = SimulatedClock()
        self._routes = _route_map(system.routes)
        self._interpreters = {
            name: Interpreter(
                system.statecharts[name],
                initial_context={ROUTER_CONTEXT_KEY: self._route_for(name)},
                clock=self._clock,
            )
            for name in system.statecharts
        }

    @property
    def clock(self) -> SimulatedClock:
        """The shared logical clock."""
        return self._clock

    @property
    def interpreters(self) -> Mapping[str, Interpreter]:
        """Interpreters keyed by part instance name."""
        return self._interpreters.copy()

    def run(
        self, *, max_steps: int = 1000, until: float | None = None
    ) -> tuple[tuple[CoordinatedStep, ...], StopReason]:
        """Run all machines until quiescence, a time bound, or the step cap.

        Args:
            max_steps: Safety cap on total macro steps.
            until: Simulated-time upper bound; events at exactly ``until``
                still run, and a bounded stop leaves the clock at ``until``.
                ``None`` runs to quiescence.

        Returns:
            The coordinated macro-step trace and the reason the run stopped.

        Raises:
            ValueError: If ``max_steps`` is less than one.
        """
        return run_to_quiescence(
            self._interpreters, self._clock, max_steps=max_steps, until=until
        )

    def _route_for(self, source: str) -> Callable[..., None]:
        """Return a route closure bound to one source part instance."""

        def route(signal: str, port: str, /, **payload: Any) -> None:
            """Deliver ``signal`` from ``port`` to its routed targets.

            The two parameters are positional-only so a payload attribute
            named ``signal`` or ``port`` passes through ``payload`` instead
            of clashing with them.
            """
            deliveries = {
                (edge.target, edge.target_port)
                for edge in self._routes.get((source, port, signal), ())
            }
            for target, target_port in sorted(
                deliveries,
                key=lambda delivery: (delivery[0], delivery[1] or ""),
            ):
                if target_port is None:
                    # Rig peers receive one occurrence independently of
                    # accepting ports; physical interfaces remain stamped.
                    event = Event(signal, **payload)
                else:
                    event = _RoutedEvent(signal, **payload)
                    # A slot, not event data: the envelope keeps holding only
                    # model data.
                    setattr(event, VIA_DATA_KEY, target_port)
                self._interpreters[target].queue(event)

        return route


def run_to_quiescence(
    interpreters: Mapping[str, Interpreter],
    clock: SimulatedClock,
    *,
    max_steps: int = 1000,
    until: float | None = None,
) -> tuple[tuple[CoordinatedStep, ...], StopReason]:
    """Drive interpreters to quiescence, a time bound, or the step cap.

    Runs every interpreter to a fixpoint at the current clock instant, then
    advances the shared clock to the next scheduled event, repeating until
    all interpreters are final, no future event remains, the next event is
    past ``until``, or ``max_steps`` is reached. Single machines (one
    interpreter) and part systems (many) share this loop.

    Args:
        interpreters: Interpreters keyed by name, all sharing ``clock``.
        clock: The shared logical clock, advanced to each next event time.
        max_steps: Safety cap on total macro steps.
        until: Simulated-time upper bound; events at exactly ``until``
            still run, and a bounded stop leaves the clock at ``until``.
            ``None`` runs to quiescence.

    Returns:
        The coordinated macro-step trace and the reason the run stopped.

    Raises:
        ValueError: If ``max_steps`` is less than one.
    """
    if max_steps < 1:
        raise ValueError("max_steps must be at least 1")

    trace: list[CoordinatedStep] = []
    while True:
        capped = False
        while True:
            progressed = False
            for name, interpreter in interpreters.items():
                # A final machine never runs again.
                if interpreter.final:
                    continue
                step = interpreter.execute_once()
                if step is None:
                    continue
                trace.append(CoordinatedStep(name, step))
                progressed = True
                # Cap hit: keep the trace so far instead of raising.
                if len(trace) >= max_steps:
                    capped = True
                    break
            if capped or not progressed:
                break

        if capped:
            return tuple(trace), StopReason.STEP_CAP
        if all(interpreter.final for interpreter in interpreters.values()):
            return tuple(trace), StopReason.FINAL
        next_time = _next_system_event_time(interpreters.values(), clock.time)
        if next_time is None:
            return tuple(trace), StopReason.QUIESCENT
        if until is not None and next_time > until:
            # Leave the clock at the bound.
            if until > clock.time:
                clock.time = until
            return tuple(trace), StopReason.TIME_BOUND
        # Advance the clock to the next event, then settle again.
        clock.time = next_time


def _route_map(
    routes: tuple[PortSignalRoute | RigSignalRoute, ...],
) -> dict[tuple[str, str, str], tuple[PortSignalRoute | RigSignalRoute, ...]]:
    """Group routes by their ``(source, source_port, signal)`` key.

    The router looks up a send's targets by that key, so pre-indexing turns
    each delivery into a dict lookup instead of a scan over all routes.
    """
    grouped: dict[
        tuple[str, str, str], list[PortSignalRoute | RigSignalRoute]
    ] = defaultdict(list)
    for route in routes:
        grouped[(route.source, route.source_port, route.signal)].append(route)
    return {key: tuple(value) for key, value in grouped.items()}


def _next_system_event_time(
    interpreters: Iterable[Interpreter], current_time: float
) -> float | None:
    """Return the earliest future event time, or ``None`` if none remain.

    Only non-final interpreters count, so leftover timers of a machine that
    already terminated (sismic never cancels them) do not hold the clock back.
    """
    candidates = [
        candidate
        for interpreter in interpreters
        if not interpreter.final
        if (candidate := interpreter.next_event_time()) is not None
        and candidate > current_time
    ]
    return min(candidates) if candidates else None
