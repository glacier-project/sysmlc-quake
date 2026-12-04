from __future__ import annotations

import keyword
import re
from typing import TYPE_CHECKING, ClassVar, override

import syside
from sysmlc.codegen.calculations import CalculationCodeGen, CalculationHelpers
from sysmlc.codegen.names import NameRegistry
from sysmlc.codegen.python import (
    ATOM_PRECEDENCE,
    LIBRARY_FUNCTIONS,
    PythonCodeGen,
    PythonCodeGenContext,
    payload_fields,
    payload_signature,
)
from sysmlc.codegen.structured import (
    DataclassRegistry,
    GeneratedPythonModule,
    constructed_payload_definition,
    types_import_lines,
)
from sysmlc.errors import UnsupportedConstructError
from sysmlc.semantics.statemachine.interface import (
    send_receiver_is_own_port,
    send_via_port,
)
from sysmlc.sysml.queries import feature_value, structured_fields

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from sysmlc.semantics.calculations import Call
    from sysmlc.semantics.statemachine.signals import SignalCatalog
    from sysmlc.sysml.foreign_artifact.base import ForeignArtifact


def _aliased_library_functions() -> dict[str, str]:
    """Alias every shared ``math.<name>`` rendering to ``_<name>``.

    Sismic copies the preamble context while checking contracts and
    Python modules are not copyable, so quake cannot ``import math``.
    The ``_`` namespace is reserved for generated machinery, so no
    model attribute can shadow the aliases.
    """
    aliased: dict[str, str] = {}
    for qualified_name, target in LIBRARY_FUNCTIONS.items():
        if target.startswith("math."):
            aliased[qualified_name] = "_" + target.removeprefix("math.")
        else:
            aliased[qualified_name] = target
    return aliased


def _enum_member_name(preferred: str, suffix: int) -> str:
    """Return an identifier that cannot activate Python Enum machinery."""
    name = re.sub(r"[^a-zA-Z0-9_]", "_", preferred)
    if (
        not name.isidentifier()
        or name.startswith("_")
        or keyword.iskeyword(name)
        or name == "mro"
    ):
        name = f"member_{name}"
    return name if suffix == 0 else f"{name}_{suffix:02d}"


def math_import_lines() -> list[str]:
    """Render the aliased ``from math import ...`` preamble line.

    Returns:
        One import line covering every ``math.``-backed rendering in the
        shared library table, or no lines when the table has none.
    """
    names = sorted(
        target.removeprefix("math.")
        for target in LIBRARY_FUNCTIONS.values()
        if target.startswith("math.")
    )
    if not names:
        return []
    aliases = ", ".join(f"{name} as _{name}" for name in names)
    return [f"from math import {aliases}"]


# The reserved runtime names shared across quake modules. Names with a
# single owner stay with that owner (the builder's `_tick_*`/`_n_*`/
# `_w_*`/`_d_*` families, the `_`-aliased math imports above).

# Context name of the injected part-system router: render_send emits
# calls to it, the coordinator binds one per interpreter.
ROUTER_CONTEXT_KEY = "_sysmlc_route"

# Kwarg on a time trigger's reminder event carrying the (source state,
# counter variable) pair its guard checks: the builder emits it, the
# coordinator reads it to purge stale reminders.
TICK_METADATA_KEY = "_sysmlc_tick"

# Kwarg the part-system router stamps on every delivered event: the simple
# name of the receiving port. An accepter with ``via <port>`` guards on it;
# an event without the stamp (queued outside a part system) matches any port.
VIA_DATA_KEY = "_sysmlc_via"

# Sismic event-data key carrying a data-bearing signal's generated payload
# object. Modeled fields live on that object, never beside Sismic's own
# ``name``/``data``/``delay`` event attributes.
PAYLOAD_DATA_KEY = "_sysmlc_payload"

# Preamble function an accepter's payload binding renders through: it
# returns the event's payload object, or, for a low-level event queued
# with plain keyword fields, a namespace holding exactly those fields.
PAYLOAD_READER = "_sysmlc_payload_of"

# Prefix of the preamble alias a send constructs its payload class
# through. A model attribute may share the class's own name, but no model
# attribute starts with ``_``, so the alias cannot be shadowed.
PAYLOAD_CONSTRUCTOR_PREFIX = "_sysmlc_new_"


def payload_constructor(symbol: str) -> str:
    """Return the reserved preamble alias of a generated payload class."""
    return PAYLOAD_CONSTRUCTOR_PREFIX + symbol


def payload_reader_lines() -> list[str]:
    """Render the preamble definition of the payload reader.

    The function imports locally: Sismic executes the preamble with
    separate globals and locals, so a preamble function cannot see names
    the preamble imports, and module objects cannot live in the copied
    context.

    Returns:
        The function definition's source lines.
    """
    key = repr(PAYLOAD_DATA_KEY)
    return [
        f"def {PAYLOAD_READER}(event):",
        "    from types import SimpleNamespace",
        f"    if {key} in event.data:",
        f"        return event.data[{key}]",
        "    return SimpleNamespace(**event.data)",
    ]


class QuakeRenderNeeds:
    """Data the code generator fills and the builder reads back.

    Passed to every ``SismicCodeGen`` so snippets share it. It holds the
    external-import configuration, and collects three facts as snippets
    are rendered: the external names actually called, so only used imports
    are emitted, and the ``via`` sends dropped for lack of a system
    context. The builder records the generated classes its sends construct
    before any snippet renders, so they are imported under their reserved
    payload aliases.
    """

    def __init__(
        self,
        *,
        types_module: str | None = None,
        dataclasses: DataclassRegistry | None = None,
        external: list[ForeignArtifact] | None = None,
        catalog: SignalCatalog | None = None,
    ) -> None:
        """Initialize the registry.

        Args:
            types_module: The generated companion module's name, when the
                build wants one.
            dataclasses: A dataclass registry shared with other machines
                of the same build, or None for a fresh one.
            external: Optional list of foreign artifacts for external
                calc-def backing, registered on construction.
            catalog: Frozen signal channels and generated definition symbols.
        """
        self.calculations: CalculationHelpers = {}
        self.catalog = catalog
        self.undeliverable_sends: set[tuple[str, str]] = set()
        self.types_module = types_module
        self.dataclasses = (
            dataclasses
            if dataclasses is not None
            else DataclassRegistry(
                catalog.definition_symbols if catalog is not None else None
            )
        )
        self.external = external or []
        self._used_external: dict[ForeignArtifact, set[str]] = {}
        self.payload_constructors: set[str] = set()

    @property
    def used_external(self) -> dict[ForeignArtifact, set[str]]:
        """Foreign artifacts and function names actually invoked so far.

        Populated incrementally as calc-def calls backed by an external
        artifact are emitted. Callers (typically a backend that needs to
        know which support modules to bundle) should read this only after
        generation is complete.
        """
        return self._used_external

    def external_import_lines(self) -> list[str]:
        """Render sorted imports for the external functions actually called.

        A name that no rendered snippet invokes is not imported: the emitted
        statechart must not depend on the --python module on behalf of code
        that never uses it. Artifacts are walked in the order they were
        provided, so the generated imports are stable across builds.
        """
        lines: list[str] = []
        for artifact in self.external:
            names = self.used_external.get(artifact)
            if not names:
                continue
            lines.extend(
                f"from {artifact.file_name} import {name}"
                for name in sorted(names)
            )
        return lines

    def types_import_lines(self) -> list[str]:
        """Render the preamble imports for generated structured types.

        Each class a send constructs is imported a second time under its
        reserved payload alias, which the send renders against.
        """
        lines = types_import_lines(self.types_module, self.dataclasses.names())
        if self.payload_constructors:
            aliases = ", ".join(
                f"{symbol} as {payload_constructor(symbol)}"
                for symbol in sorted(self.payload_constructors)
            )
            lines.append(f"from {self.types_module} import {aliases}")
        return lines


ENUM_BASE_IMPORT = "from enum import Enum"


def types_module_for(
    name: str, registry: DataclassRegistry
) -> GeneratedPythonModule | None:
    """Render the companion module for ``registry``, enum classes included.

    Returns:
        The module, or ``None`` when nothing was registered.
    """
    has_enum = any(line.endswith("(Enum):") for line in registry.class_blocks())
    lines = registry.module_lines(
        preceding_lines=[ENUM_BASE_IMPORT] if has_enum else ()
    )
    return GeneratedPythonModule(name, tuple(lines)) if lines else None


def _enumeration_is_structured(
    definition: syside.EnumerationDefinition,
) -> bool:
    """Whether an enumeration definition carries attribute features.

    A plain or value-typed enumeration inherits only its implicit ``self``
    feature; a structured enumeration (one that specializes an attribute
    definition, like the official ``ClassificationKind``) inherits named
    attribute usages, whose per-literal ``:>>`` redefinitions cannot be
    projected to a single primitive value.

    Args:
        definition: The enumeration definition owning a referenced literal.

    Returns:
        True when the definition inherits any attribute usage feature.
    """
    for feature in definition.features.collect():
        if isinstance(feature, syside.AttributeUsage):
            return True
    return False


class SismicCodeGen(CalculationCodeGen, PythonCodeGen):
    """Python code generator for Sismic statecharts."""

    _library_functions: ClassVar[Mapping[str, str]] = (
        _aliased_library_functions()
    )

    def __init__(
        self,
        context: PythonCodeGenContext | None = None,
        *,
        needs: QuakeRenderNeeds | None = None,
        part_system_mode: bool = False,
        feature_aliases: Sequence[tuple[syside.Feature, str]] = (),
    ) -> None:
        """Initialize the generator.

        Args:
            context: General Python rendering context.
            needs: External import configuration shared by generated snippets.
            part_system_mode: True when the machine is built inside a part
                system, where ``send ... via <port>`` renders as a call to
                the injected router; false for a standalone statechart,
                where such a send is dropped.
            feature_aliases: Transition-local feature identities that should
                render as target runtime names. The comparison is by object
                identity so same-named SysML features in other scopes do not
                alias accidentally.
        """
        self._needs = needs if needs else QuakeRenderNeeds()
        super().__init__(
            context,
            external=self._needs.external,
            definition_symbols=(
                self._needs.catalog.definition_symbols
                if self._needs.catalog is not None
                else None
            ),
        )
        self.bind_calculations(self._needs.calculations)
        self._used_external = self._needs.used_external
        self._part_system_mode = part_system_mode
        self._feature_aliases = tuple(feature_aliases)

    @override
    def render_send(self, send: syside.SendActionUsage) -> str:
        """Translate a send action by its receiver semantics.

        The receiver decides the outcome: a ``via`` send routes over the
        port's interfaces in part-system mode, or is dropped (and recorded
        for a warning) when there is no part system to route it; a send
        directed ``to`` the machine's own port becomes sismic
        ``send('<Event>'[, _sysmlc_payload=_sysmlc_new_<Type>(<field>=<expr>,
        ...)])``, which dispatches the signal to the machine itself as an
        internal event. A type with fields, owned or inherited, travels as
        one instance of its generated class under the dedicated event-data
        key, so field names never meet Sismic's event attributes (``name``,
        ``data``, ``delay``). The class is called through its reserved
        preamble alias, so a model attribute named like the type cannot
        shadow it. The class is constructed with first each
        constructor argument, named by the field it binds, then each
        omitted field with the value its type gives it, so the arguments
        are evaluated once, at the send, in constructor order. An omitted
        field without a value keeps the class's placeholder, and a type
        without fields sends the bare event. The payload must be a typed
        ``new <Sig>(...)`` constructor; ``payload_signature`` rejects bare
        values.

        Args:
            send: The ``send new <Type>(<args>)`` action to translate.

        Returns:
            Python source for the resulting statement, or the empty string
            for a dropped ``via`` send.

        Raises:
            UnsupportedConstructError: If the send's ``to`` receiver is
                anything but the machine's own port, since a single
                statechart cannot deliver cross-machine addressing; or if
                an omitted field's value from its type is not a literal
                constant.
            ValueError: If the payload is not a ``new <Type>(...)`` constructor
                resolving to a named definition, if an argument does not
                bind exactly one field, or if an argument uses an
                expression shape the emitter rejects.
        """
        event_name, _arguments = payload_signature(send)
        definition = constructed_payload_definition(send)
        assert definition is not None
        if self._needs.catalog is not None:
            event_name = self._needs.catalog.channel_for(definition)
        if send.receiver_argument is not None and not send_receiver_is_own_port(
            send
        ):
            raise UnsupportedConstructError(
                f"send {event_name!r} addresses a receiver that is not the "
                "machine's own port; cross-machine 'to' addressing is not "
                "supported. Route the signal with 'via <port>' and an "
                "interface instead.",
                node=send,
            )
        kwargs = ""
        if structured_fields(definition):
            fields = self.render_fields(
                (field.name, field.value) for field in payload_fields(send)
            )
            constructor = payload_constructor(
                self._needs.dataclasses.symbol_for(definition)
            )
            kwargs = f"{PAYLOAD_DATA_KEY}={constructor}({fields})"
        delimiter = self._context.string_delimiter
        via_port = send_via_port(send)
        if via_port is not None:
            if not self._part_system_mode:
                self._needs.undeliverable_sends.add((event_name, via_port))
                return ""
            event = f"{delimiter}{event_name}{delimiter}"
            port = f"{delimiter}{via_port}{delimiter}"
            if kwargs:
                return f"{ROUTER_CONTEXT_KEY}({event}, {port}, {kwargs})"
            return f"{ROUTER_CONTEXT_KEY}({event}, {port})"
        if kwargs:
            return f"send({delimiter}{event_name}{delimiter}, {kwargs})"
        return f"send({delimiter}{event_name}{delimiter})"

    @override
    def _emit_feature_reference(
        self, expr: syside.FeatureReferenceExpression
    ) -> str:
        """Emit a bare reference, applying aliases and enum projection.

        A reference to the whole payload binding (``accept r : Reading`` then
        an effect using ``r`` on its own) renders as its configured alias,
        the payload read from sismic's runtime ``event``, mirroring the
        field-access rewrite ``r.value`` -> ``<alias>.value``.

        An enumeration literal renders as its declared value or a generated
        enum member, according to ``_emit_enum_literal``.

        Raises:
            UnsupportedConstructError: If the literal belongs to a structured
                enumeration, whose per-literal attribute state has no single
                primitive projection.
            ValueError: If the referent has no resolved name.
        """
        ref = expr.referent
        alias = None if ref is None else self._feature_alias(ref)
        if alias is not None:
            return alias
        if isinstance(ref, syside.EnumerationUsage):
            return self._emit_enum_literal(ref)
        return super()._emit_feature_reference(expr)

    def _emit_enum_literal(self, literal: syside.EnumerationUsage) -> str:
        """Emit an enumeration literal as a declared value or enum member.

        A literal with a declared value projects to that value's source
        (``LightColor::red`` -> ``"red"``, ``GradePoints::A`` -> ``4.0``);
        a plain symbolic literal (one whose enumeration declares no
        attributes) becomes a generated Python enum member
        (``Mode::idle`` -> ``Mode.idle``). Members from different enum
        definitions remain distinct even when their source names match.

        Args:
            literal: The enumeration literal referenced in an expression.

        Returns:
            Python source for the literal's value or generated member.

        Raises:
            UnsupportedConstructError: If the literal belongs to a structured
                enumeration, whose per-literal attribute state has no single
                primitive projection.
            ValueError: If a plain literal has no resolved name.
        """
        value_expression = feature_value(literal)
        if value_expression is not None:
            # A literal with a declared value projects to that value's
            # source, emitted through the general expression grammar.
            return self._emit(
                value_expression, parent_precedence=ATOM_PRECEDENCE
            )
        owner = literal.owner
        if isinstance(
            owner, syside.EnumerationDefinition
        ) and _enumeration_is_structured(owner):
            name = owner.name or "<anonymous>"
            raise UnsupportedConstructError(
                f"enumeration {name!r} is structured (its literals carry "
                "attribute values); structured enumeration literals have no "
                "single primitive projection and are not supported.",
                node=literal,
            )
        if literal.name is None:
            raise ValueError("enumeration literal has no resolved name")
        if isinstance(owner, syside.EnumerationDefinition):
            symbol, members = self._register_enum_class(owner)
            return f"{symbol}.{members[literal.name]}"
        delimiter = self._context.string_delimiter
        return f"{delimiter}{literal.name}{delimiter}"

    def _register_enum_class(
        self, definition: syside.EnumerationDefinition
    ) -> tuple[str, dict[str, str]]:
        """Register a plain enum and return its class and member symbols.

        Each literal is a member whose value is its own name, so the class
        keeps the enumeration's identity: members of different
        enumerations never compare equal. Member identifiers are allocated
        separately from source names, so reserved Python Enum names retain
        their source spelling as their value.

        Raises:
            UnsupportedConstructError: If the class name is not a valid
                Python identifier, or collides with a different generated
                type.
            ValueError: If a literal has no resolved name.
        """
        registry = self._needs.dataclasses
        symbol = registry.symbol_for(definition)
        if not symbol.isidentifier() or keyword.iskeyword(symbol):
            raise UnsupportedConstructError(
                f"enumeration name {symbol!r} is not a valid Python identifier",
                node=definition,
            )
        member_names = NameRegistry(_enum_member_name)
        members: dict[str, str] = {}
        for literal in definition.enumerated_values.collect():
            if literal.name is None:
                raise ValueError("enumeration literal has no resolved name")
            members[literal.name] = member_names.assign(
                literal.name, literal.name
            )
        lines = (
            f"class {symbol}(Enum):",
            *(f"    {member} = {name!r}" for name, member in members.items()),
        )
        registry.register(
            symbol, str(definition.qualified_name or symbol), lines
        )
        return symbol, members

    @override
    def _emit_feature_chain(self, expr: syside.FeatureChainExpression) -> str:
        """Emit a chained reference, applying transition-local aliases."""
        operands = expr.operands.collect()
        if operands and isinstance(
            operands[0], syside.FeatureReferenceExpression
        ):
            ref = operands[0].referent
            alias = None if ref is None else self._feature_alias(ref)
            if alias is not None:
                return self._emit_aliased_chain(expr, alias)
        return super()._emit_feature_chain(expr)

    def _emit_aliased_chain(
        self, expr: syside.FeatureChainExpression, alias: str
    ) -> str:
        """Emit ``alias.<chain>`` for a feature chain with an aliased root."""
        target = expr.target_feature
        if target is None:
            raise ValueError("FeatureChainExpression has no target feature")
        chain = target.chaining_features.collect() or [target]
        segments = [alias]
        for feature in chain:
            if feature.name is None:
                raise ValueError(
                    "FeatureChainExpression has an unnamed chain segment"
                )
            segments.append(feature.name)
        return ".".join(segments)

    @override
    def _emit_invocation(self, expr: Call) -> str:
        """Emit a shared library call or backend-specific calc-def call."""
        library_call = self._emit_library_invocation(expr)
        if library_call is not None:
            return library_call[0]
        external_call = self._emit_external_calculation_invocation(
            expr,
            external=self._needs.external,
            used_external=self._needs.used_external,
        )
        if external_call is not None:
            return external_call
        func = expr.function
        qn = None if func is None else func.qualified_name
        languages = sorted(
            {
                str(member.language)
                for member in (
                    func.owned_elements.collect() if func is not None else []
                )
                if isinstance(member, syside.TextualRepresentation)
            }
        )
        cause = (
            f" It has only {', '.join(languages)} textual "
            "representation(s); quake executes Python, so provide a "
            "Python representation or backing module."
            if languages
            else ""
        )
        raise UnsupportedConstructError(
            f"function {qn or '<unresolved>'!s} is not in quake's "
            f"supported set.{cause}",
            node=expr,
        )

    def _feature_alias(self, feature: syside.Feature) -> str | None:
        """Return the runtime alias for ``feature``, if one is configured."""
        for candidate, alias in self._feature_aliases:
            if feature is candidate:
                return alias
        return None
