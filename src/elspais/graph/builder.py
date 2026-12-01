# Implements: REQ-p00050-A, REQ-p00050-D, REQ-p00061-B, REQ-p00061-C
# Implements: REQ-o00050-A, REQ-o00050-B, REQ-o00050-C, REQ-o00050-D, REQ-o00050-E
# Implements: REQ-d00071-A, REQ-d00071-B, REQ-d00071-C, REQ-d00071-D
# Implements: REQ-d00216-A+B+C+D+E+F
"""Graph Builder - Constructs TraceGraph from parsed content.

This module provides the builder pattern for constructing a complete
traceability graph from parsed content.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from elspais.graph.citation_respelling import (
    apply_respellings,
    citers_of,
    journey_successor,
    plan_respellings,
    restore_respellings,
)
from elspais.graph.comment_store import update_anchors_on_rename
from elspais.graph.comments import CommentIndex, CommentThread
from elspais.graph.declarations import (
    DECLARATION_OPERATIONS,
    DECLARED_TABLES,
    build_declaration_node,
    colliding_name,
    copy_document,
    declaration_node_id,
    declared_entries,
    document_of,
    document_text,
    find_declaration,
    is_config_node,
    remove_declaration,
    rename_declaration_key,
    replace_document,
    set_declaration,
)
from elspais.graph.edge_sets import (
    TRACEABILITY_EDGE_KINDS as _TRACEABILITY_EDGE_KINDS,
)
from elspais.graph.GraphNode import (
    FileType,
    GraphNode,
    NodeKind,
    make_code_id,
    make_definition_id,
    make_file_id,
    make_remainder_id,
    make_step_id,
    make_test_id,
    parse_structural_id,
)
from elspais.graph.mutations import MutationEntry, MutationLog
from elspais.graph.parsers import ParsedContent
from elspais.graph.parsers.directives import (
    RETIRED_ASSERTION_TEXT,
    apply_directive,
    assertion_is_retired,
    canonical_assertion_text,
    directive_fields,
)
from elspais.graph.parsers.prescan import reads_test_names
from elspais.graph.reference_faults import (
    FaultClass,
    FaultCode,
    IdentifierFormFinding,
    PlaceholderFinding,
    ReferenceFault,
    StyleFinding,
    UndeclaredRelationship,
    reader_refused,
)
from elspais.graph.relations import EdgeKind, Stereotype
from elspais.graph.render import format_definition_block, render_end_marker
from elspais.graph.template_subtree import (
    copy_name_diagnostic,
    declared_originals,
    instantiate_subtree,
    owning_requirement,
    satisfies_target_fault,
    stereotype_matrix_fault,
    subtree_nodes,
)
from elspais.graph.terms import TermDictionary, TermEntry, compute_definition_hash
from elspais.utilities.patterns import INSTANCE_SEPARATOR, GrammarUnavailable
from elspais.utilities.test_identity import build_test_id


def _canonicalize_list_spacing(text: str) -> str:
    """Insert blank lines before list items that follow non-blank, non-list lines.

    Pandoc requires a blank line before the first list item.
    Returns the text with canonical spacing (unchanged if already correct).
    """
    lines = text.split("\n")
    result: list[str] = []
    for i, line in enumerate(lines):
        if (
            line.lstrip().startswith("- ")
            and i > 0
            and result
            and result[-1].strip()
            and not result[-1].lstrip().startswith("- ")
        ):
            result.append("")
        result.append(line)
    return "\n".join(result)


# Implements: REQ-d00071-C
# Default satellite kinds: children of these types don't count as "meaningful"
# for determining root vs orphan status. Configurable via [graph].satellite_kinds.
_DEFAULT_SATELLITE_KINDS = frozenset({NodeKind.ASSERTION, NodeKind.RESULT})

# Kinds that never stand as a root or an orphan. A configuration declaration
# is structure, not traceable content that failed to link, so having no
# content-level parent says nothing about it.
_NON_STANDING_KINDS = frozenset(
    {NodeKind.FILE, NodeKind.REMAINDER, NodeKind.ASSERTION, NodeKind.DECLARATION}
)

# The edges that place a node beneath content. CONTAINS edges from FILE
# nodes are structure, not a content-level link.
_CONTENT_PARENT_EDGE_KINDS = frozenset(
    {
        EdgeKind.IMPLEMENTS,
        EdgeKind.REFINES,
        EdgeKind.VERIFIES,
        EdgeKind.VALIDATES,
        EdgeKind.YIELDS,
    }
)


# Implements: REQ-d00071-A, REQ-d00071-B, REQ-d00128-I
def _parentless_standing(node: GraphNode, satellite_kinds: frozenset) -> str | None:
    """Whether *node* stands as a root, an orphan, or neither.

    A node with a content-level parent is neither. A parentless requirement
    is always a root; any other parentless node is a root when it has a
    child that is not a satellite, and an orphan otherwise.
    """
    if node.kind in _NON_STANDING_KINDS:
        return None
    if any(edge.kind in _CONTENT_PARENT_EDGE_KINDS for edge in node.iter_incoming_edges()):
        return None
    if node.kind == NodeKind.REQUIREMENT or any(
        c.kind not in satellite_kinds for c in node.iter_children()
    ):
        return "root"
    return "orphan"


def _expand_multi_assertion(resolver: Any, target_id: str) -> list[str]:
    """Expand a multi-assertion reference into its individual references.

    REQ-p00001-A+B+C -> [REQ-p00001-A, REQ-p00001-B, REQ-p00001-C]

    Which characters divide a component from its first label, and one label
    from the next, is the repository's grammar to say -- reading them off
    the string instead would find whichever of them the component happens
    to contain. A reference naming at most one label is returned as written.
    """
    parsed = resolver.parse(target_id)
    if parsed is None or len(parsed.assertions) <= 1:
        return [target_id]
    return [resolver.render_canonical(e) for e in resolver.expand(parsed)]


def _fault_record(fault: ReferenceFault) -> dict[str, Any]:
    """*fault* as plain data, so a mutation entry carrying it serializes."""
    record = asdict(fault)
    record["fault_class"] = fault.fault_class.name
    record["codes"] = list(fault.codes)
    return record


def _fault_from_record(record: dict[str, Any]) -> ReferenceFault:
    """The fault ``_fault_record`` recorded."""
    return ReferenceFault(
        **{
            **record,
            "fault_class": FaultClass[record["fault_class"]],
            "codes": tuple(record["codes"]),
        }
    )


# Implements: REQ-o00062-G
def _reattach_citation(parent: GraphNode, citer: GraphNode, record: dict[str, Any]) -> None:
    """Restore the citation edge a retirement severed, as it stood before."""
    kind = EdgeKind(record["edge_kind"])
    targets = list(record["assertion_targets"])
    trimmed = [t for t in targets if t != record["label"]]
    if trimmed:
        for edge in parent.iter_outgoing_edges():
            if edge.kind == kind and edge.target is citer and edge.assertion_targets == trimmed:
                edge.assertion_targets[:] = targets
                return
    edge = parent.link(citer, kind, targets)
    edge.metadata.update(record["metadata"])


def _satisfying(copy: GraphNode) -> GraphNode | None:
    """The requirement whose ``Satisfies:`` made *copy*, if it made it directly."""
    return next(
        (e.source for e in copy.iter_incoming_edges() if e.kind == EdgeKind.SATISFIES),
        None,
    )


def _find_edge(source: GraphNode | None, target_id: str, kind: str, targets: list[str]) -> Any:
    """The edge *source* holds to *target_id* of *kind* naming *targets*, if one."""
    if source is None:
        return None
    for edge in source.iter_outgoing_edges():
        if (
            edge.kind.value == kind
            and edge.target.id == target_id
            and list(edge.assertion_targets) == list(targets)
        ):
            return edge
    return None


def _edge_record(edge: Any) -> tuple[str, str, str, dict[str, Any], list[str]]:
    """*edge* as plain data, enough to link it again."""
    return (
        edge.source.id,
        edge.target.id,
        edge.kind.value,
        dict(edge.metadata),
        list(edge.assertion_targets or []),
    )


# Implements: REQ-o00062-G
def _ids_before(entry: MutationEntry) -> dict[str, str]:
    """The identifier each node a rename moved held before the rename.

    A record made after a rename names the renamed nodes by their new
    identifiers, and undo reads it once they hold their former ones again.
    """
    renamed: dict[str, str] = {}
    if entry.operation not in ("rename_node", "rename_assertion"):
        return renamed
    old_id, new_id = entry.before_state.get("id"), entry.after_state.get("id")
    if old_id and new_id:
        renamed[new_id] = old_id
    for old_child_id, new_child_id in entry.after_state.get("child_ids_renamed", []):
        renamed[new_child_id] = old_child_id
    return renamed


def _stereotype_value(stereotype: Any) -> str | None:
    """*stereotype* as plain data: its value, or None where none is set."""
    if stereotype is None:
        return None
    return stereotype.value if isinstance(stereotype, Stereotype) else str(stereotype)


# Implements: REQ-p00014-B, REQ-p00017-H
def _mirror_onto_instances(node: GraphNode, parent: GraphNode) -> None:
    """Give each copy of *node* its text, and each copy of *parent* its hash.

    A build copies a template's text and hash into every copy it makes, so a
    change to the template reaches the copies the same way. The directive
    is read from the text as it is for *node* itself.
    """
    for edge in node.iter_incoming_edges():
        if edge.kind == EdgeKind.INSTANCE:
            edge.source.set_label(apply_directive(edge.source, node.get_label()))
    for edge in parent.iter_incoming_edges():
        if edge.kind == EdgeKind.INSTANCE:
            edge.source.set_field("hash", parent.get_field("hash"))


def _detach_citation(node: GraphNode, citer: GraphNode, kind: EdgeKind) -> None:
    """Remove the edge a citation of *node*, an *Assertion* or a requirement, produced."""
    if node.kind == NodeKind.REQUIREMENT:
        for edge in list(node.iter_outgoing_edges()):
            if edge.kind == kind and edge.target is citer and not edge.assertion_targets:
                node.remove_edge(edge)
                return
        return
    label = node.get_field("label", "")
    for parent in node.iter_parents():
        if parent.kind != NodeKind.REQUIREMENT:
            continue
        for edge in list(parent.iter_outgoing_edges()):
            if edge.kind == kind and edge.target is citer and edge.assertion_targets == [label]:
                parent.remove_edge(edge)
                return


# The relationships a citation of an *Assertion* produces. Each is held by
# the *Assertion*'s requirement and carries the label it names.
_ASSERTION_CITATION_EDGE_KINDS = frozenset(
    {EdgeKind.IMPLEMENTS, EdgeKind.REFINES, EdgeKind.VERIFIES, EdgeKind.VALIDATES}
)


# Implements: REQ-o00062-U
def _refuse_render_hostile(text: str, field: str, *, headings: bool = True) -> None:
    """Refuse content whose rendered lines the parser reads as structure.

    A stored line the grammar reads as an End marker (or, inside an
    assertion block, a section header) changes what the surrounding
    requirement IS on the next parse, so it cannot be content.
    """
    from elspais.graph.render import parse_end_marker

    for line in text.splitlines():
        stripped = line.strip()
        if parse_end_marker(stripped) is not None:
            raise ValueError(f"{field} must not contain an End-marker line: {stripped!r}")
        if headings and re.match(r"#{1,6}\s", stripped):
            raise ValueError(f"{field} must not contain a heading line: {stripped!r}")


# Implements: REQ-o00062-U
def _refuse_title_hostile(title: str) -> None:
    """Refuse a title the render round-trip cannot carry.

    The End marker spells the title between ``*`` markers, so a ``*`` inside
    one ends the title early and the stored hash is lost on reparse; a
    newline truncates the header line to its first line.
    """
    if "*" in title:
        raise ValueError(f"Title must not contain '*': {title!r}")
    if "\n" in title or "\r" in title:
        raise ValueError("Title must not contain a line break")


# Implements: REQ-o00062-U
# The two heading words the requirement grammar claims for itself, in the
# tolerance it reads them with (optional emphasis wrap, optional trailing
# punctuation). A section stored under either is not a section on reparse.
_RESERVED_SECTION_HEADINGS = re.compile(
    r"^(?:\*\*|\*|_)?(assertions|changelog)(?:\*\*|\*|_)?[:.]?$", re.IGNORECASE
)


# Implements: REQ-o00062-U
def _refuse_heading_hostile(heading: str) -> None:
    if "\n" in heading or "\r" in heading:
        raise ValueError("Section heading must not contain a line break")
    if _RESERVED_SECTION_HEADINGS.match(heading.strip()):
        raise ValueError(
            f"Section heading {heading!r} is reserved: the parser reads it as "
            "the requirement's own Assertions/Changelog block"
        )


# Implements: REQ-o00062-V
# The edge kinds that ARE a node's placement rather than its traceability.
# Severing or rewriting one detaches content from the structure that renders
# it; the mutations that change placement (move, delete of the content) are
# the doors for that.
_PLACEMENT_EDGE_KINDS = frozenset(
    {EdgeKind.CONTAINS, EdgeKind.STRUCTURES, EdgeKind.INSTANCE, EdgeKind.DEFINES}
)


# Implements: REQ-d00285-A, REQ-d00285-G
@dataclass(frozen=True)
class IngestionFault:
    """An artifact the tool reached and could not read, in whole or in part.

    A results file that will not parse, a coverage report naming a format no
    reporter reads, a configured target whose working directory leaves the
    repository: each ends with content absent from the graph. Absent content
    is not a fact a reader can see -- a requirement with no results reads as
    untested whether the tests never ran or their report was unreadable, and
    the two call for opposite actions.

    This is not a reference fault: no reference was read, so none failed to
    bind. It sits beside the other parse-time findings for the same reason
    they do -- the point that decided to drop something records what it
    dropped and why, rather than leaving a reader to infer it from a number
    that came out lower than expected.

    Attributes:
        path: The artifact, repo-relative where the tool could place it, as
            the configuration named it otherwise. Empty where the condition
            is about a target rather than a file.
        stage: What the tool was doing when it withheld the content --
            ``"results"``, ``"coverage"`` or ``"target"``.
        cause: Why nothing was produced, in terms a reader can act on.
        line: The 1-based line the condition sits on, where it has one.
        target: The ``[[scanning.test.targets]]`` entry being read, where the
            condition arose under one.
        partial: Whether the artifact was read in part rather than not at
            all. The two call for different actions -- an artifact that
            produced nothing is a defect somebody must fix, while one read in
            part has yielded what it could and left a figure whose basis
            differs from its appearance -- so they are reported apart and
            carry their own severities (REQ-d00254-Q).
    """

    path: str
    stage: str
    cause: str
    line: int | None = None
    target: str | None = None
    partial: bool = False


# Implements: REQ-d00285-G, REQ-p00019-K
def _record_ingestion_fault(
    store: list[IngestionFault],
    path: str,
    stage: str,
    cause: str,
    line: int | None = None,
    target: str | None = None,
    partial: bool = False,
) -> None:
    """Record, once, an artifact ingestion could not read in full.

    The same artifact declined for the same cause at the same stage is one
    fact about the build. Recording it twice would make a count of findings
    read as a count of two distinct conditions.

    Ingestion reaches an artifact both before the graph exists and after it
    does, so the two holders of these faults share this one rule rather than
    each deciding when a condition is the same one again.
    """
    fault = IngestionFault(
        path=path, stage=stage, cause=cause, line=line, target=target, partial=partial
    )
    if fault in store:
        return
    store.append(fault)


# Implements: REQ-d00283-R+S+T+V, REQ-d00311-N
@dataclass(frozen=True)
class UnreadArtifact:
    """An artifact a test target names that the build did not read.

    The build records the fact and makes no judgement about it. Whether a
    target with no results is a fault or a target nobody ran depends on what
    the run executed and expected, which is a question about a request and
    not about the graph. A health check makes that judgement.

    Attributes:
        target: The ``[[scanning.test.targets]]`` entry that names the artifact.
        artifact: ``"results"`` or ``"coverage"``.
        path: The artifact, repo-relative. Empty where the target reads its
            results from the output of its runner.
        reason: ``"absent"`` when the artifact is not there, ``"running"`` when
            a run of the target started and recorded no end, so that nothing
            in its output area was read.
        started_at: When the run in progress started. Empty unless ``reason``
            is ``"running"``.
    """

    target: str
    artifact: str
    path: str
    reason: str
    started_at: str = ""


def _record_unread_artifact(store: list[UnreadArtifact], artifact: UnreadArtifact) -> None:
    """Record, once, an artifact a test target names that the build did not read."""
    if artifact not in store:
        store.append(artifact)


# Implements: REQ-d00241-F
@dataclass(frozen=True)
class UnscannedKeywordFile:
    """A file the scan reached, declined to read, and that cites anyway.

    It sits inside a directory the project declared for one of its scanning
    kinds, the ignore configuration does not exclude it, and the patterns
    that kind declares do not select it -- yet it carries a *Traceability*
    keyword. An honest zero and a dropped citation are the same number, so
    the fact that the tool passed the file over is recorded here rather than
    left to be inferred from a requirement reading as uncovered.

    This finding belongs beside the other parse-time findings in
    ``reference_faults``; it is here because it is not a reference fault --
    nothing was read, so nothing failed to bind.

    Attributes:
        path: The file, relative to the repository root.
        kind: The scanning kind whose directories contain it ("spec",
            "code", "test").
        keyword: The *Traceability* keyword as the author spelled it.
        line: The 1-based line that keyword was written on.
    """

    path: str
    kind: str
    keyword: str
    line: int


# Implements: REQ-d00274-G
@dataclass(frozen=True)
class UnboundCitation:
    """A citation in a scanned test file that found no test to attach to.

    The keyword read, the reference resolved, and then the pre-scan found no
    test declaration for it -- the comment sits above a class, below the last
    test, or past whatever window its language's pre-scan looks through. What
    it names is therefore evidence attached to nothing a test run can produce
    a result for, so it credits no coverage (REQ-d00274-H) and is recorded
    here instead.

    Silence is the whole cost of the condition: an assertion credited by such
    a citation reads as tested and never as passing, which is exactly how a
    stale result reads, and re-running the suite cannot move it.

    Attributes:
        path: The test file, as the citation's source was named.
        line: The 1-based line the citation was written on.
        keyword: The *Traceability* keyword the citation used.
        targets: The references the citation named, in the order written.
        node_id: The node the citation's comment renders from, which holds
            each unresolved reference the citation makes.
        refused: The items and labels its reader refused, each already
            reported under the class the reader reached.
    """

    path: str
    line: int
    keyword: str
    targets: tuple[str, ...]
    node_id: str = ""
    refused: frozenset[str] = frozenset()


# Implements: REQ-d00274-G
def _keyword_as_written(raw_text: str) -> str:
    """The *Traceability* keyword a citation used, as its author spelled it.

    A test file admits only ``Verifies``, but reporting the canonical
    spelling for a comment that wrote something else would name a line the
    reader cannot find. Where the text holds no keyword at all -- a citation
    carried by a test function's name -- the canonical word is the honest
    answer, because that is the relationship the name declared.
    """
    from elspais.graph.parsers.patterns import KEYWORD_PATTERN

    match = KEYWORD_PATTERN.search(raw_text or "")
    return match.group(0) if match else "Verifies"


# Implements: REQ-p00017-B, REQ-p00017-J
class RetiredRequirementError(ValueError):
    """A mutation would change a requirement whose status is in the retired role."""


class DeletionWouldRepointError(ValueError):
    """Deleting an *Assertion* would leave a reference designating something else."""


def _relabel_citations(requirement: GraphNode, old_label: str, new_label: str) -> None:
    """Respell an *Assertion* label in the citations of one requirement.

    A citation of an *Assertion* is an edge out of the requirement that owns
    it, carrying the label. Labels repeat across requirements, so only the
    owning requirement's edges designate the relabelled *Assertion*.
    """
    for edge in requirement.iter_outgoing_edges():
        if old_label in edge.assertion_targets:
            edge.assertion_targets.remove(old_label)
            edge.assertion_targets.append(new_label)


# A mutation is applied in place to this live graph, whatever level or kind of node
# it touches, and the graph stays readable between one mutation and the next.
# Implements: REQ-d00134-A, REQ-d00134-B, REQ-d00134-C
@dataclass
class TraceGraph:
    """Container for the complete traceability graph.

    Provides indexed access to all nodes and methods for graph-wide
    operations. Uses iterator-only API for traversal.

    Attributes:
        repo_root: Path to the repository root.
    """

    repo_root: Path = field(default_factory=Path.cwd)
    satellite_kinds: frozenset = field(default_factory=lambda: _DEFAULT_SATELLITE_KINDS)

    # The identifier grammar of the repository this graph holds, carried
    # down from the builder that produced it. Read through the ``resolver``
    # property, never directly: spelling an identifier without it means
    # spelling it under some other repository's grammar.
    _resolver: Any | None = field(default=None, repr=False)

    # The namespace of the repository this graph holds, carried down from
    # the builder that produced it. Read through the ``namespace``
    # property, never directly: a graph assembled by hand has neither this
    # nor a resolver, and must refuse rather than answer emptily.
    _namespace: str = field(default="", repr=False)

    @property
    def namespace(self) -> str:
        """The namespace this repository's identifiers are written in.

        Preferred from the configured resolver, which is the one authority
        for the identifier grammar, and otherwise the namespace the builder
        was given — a builder cannot be constructed without one, so a graph
        it produced can always answer.

        Raises:
            ValueError: The graph was assembled without either, and so
                cannot say which repository it holds. There is no empty
                answer: a caller asking this is about to identify a node,
                and an id naming no repository resolves against nothing.
        """
        namespace = (
            getattr(getattr(self._resolver, "config", None), "namespace", "") or self._namespace
        )
        if not namespace:
            raise ValueError(
                "This graph names no namespace and cannot say which repository "
                "it holds; a node identified by source location needs one."
            )
        return namespace

    @property
    def resolver(self) -> Any:
        """The identifier grammar this repository's identifiers are written in.

        Raises:
            GrammarUnavailable: The graph was assembled without one. A caller
                asking for it is about to spell an identifier, and there is no
                neutral spelling: the boundary characters are configuration,
                so guessing them writes a reference that reads back as a
                different requirement, or as none.
        """
        if self._resolver is None:
            raise GrammarUnavailable(
                "This graph carries no identifier grammar, so it cannot spell "
                "an identifier: the characters bounding a component from its "
                "assertion labels are configuration, not constants."
            )
        return self._resolver

    # Internal storage (prefixed) - excluded from constructor
    _roots: list[GraphNode] = field(default_factory=list, init=False)
    _index: dict[str, GraphNode] = field(default_factory=dict, init=False, repr=False)

    # Detection: orphans and unresolved references (populated at build time)
    _orphaned_ids: set[str] = field(default_factory=set, init=False)
    _unresolved_references: list[ReferenceFault] = field(default_factory=list, init=False)
    # Implements: REQ-d00272-G
    # Keyword-form findings (non-canonical case/spacing/emphasis) -- never
    # cost the edge their keyword introduces, so kept apart from
    # _unresolved_references rather than joining a bucket that counts
    # references that failed to bind.
    _style_findings: list[StyleFinding] = field(default_factory=list, init=False, repr=False)
    # Implements: REQ-d00272-O
    # Identifiers opening a comment no keyword introduces -- an intended
    # relationship that was never declared, and so not a failed reference.
    _undeclared_relationships: list[UndeclaredRelationship] = field(
        default_factory=list, init=False, repr=False
    )
    # Implements: REQ-d00272-N
    # References the configuration admits but did not spell canonically --
    # each produced its relationship, so kept apart from _unresolved_references.
    _identifier_form_findings: list[IdentifierFormFinding] = field(
        default_factory=list, init=False, repr=False
    )
    # Implements: REQ-d00287-I
    # Targets an author declared as not yet chosen. Not faults: reading one
    # succeeded, and what it says is that no target is chosen.
    _placeholder_findings: list[PlaceholderFinding] = field(
        default_factory=list, init=False, repr=False
    )
    # Implements: REQ-d00241-F
    # Files a scan reached, declined to read, and that carry a *Traceability*
    # keyword regardless. Not a reference fault: no reference was read, so
    # none failed -- what is recorded is that the tool passed the file over.
    _unscanned_keyword_files: list[UnscannedKeywordFile] = field(
        default_factory=list, init=False, repr=False
    )
    # Implements: REQ-d00274-G
    # Citations in scanned test files that found no test to attach to. Kept
    # apart from _unresolved_references because nothing failed to resolve: the
    # reference read and named a real assertion, and it is the binding to a
    # test that was never made.
    _unbound_citations: list[UnboundCitation] = field(default_factory=list, init=False, repr=False)
    # Detection: duplicate REQ IDs across files (populated at build time).
    # Maps canonical REQ ID -> ordered list of source paths defining it.
    _duplicate_req_ids: dict[str, list[str]] = field(default_factory=dict, init=False, repr=False)
    # Implements: REQ-d00285-G
    # Artifacts ingestion reached and produced nothing from. Recorded rather
    # than dropped: an unreadable report and a suite that never ran are the
    # same absence downstream, and only this list tells them apart.
    _ingestion_faults: list[IngestionFault] = field(default_factory=list, init=False, repr=False)
    # Implements: REQ-d00283-R+S+T+V, REQ-d00311-N
    # Artifacts a test target names that the build did not read, because they
    # were not there or because the run writing them had not finished.
    _unread_artifacts: list[UnreadArtifact] = field(default_factory=list, init=False, repr=False)

    # Implements: REQ-d00222-A
    _terms: TermDictionary = field(default_factory=TermDictionary, init=False)

    # Implements: REQ-d00230-A
    _comment_index: CommentIndex = field(default_factory=CommentIndex, init=False)

    # Mutation infrastructure
    _mutation_log: MutationLog = field(default_factory=MutationLog, init=False)
    _deleted_nodes: list[GraphNode] = field(default_factory=list, init=False)

    # Implements: REQ-d00130-A, REQ-d00130-B, REQ-d00130-C, REQ-d00130-D, REQ-d00130-F
    def iter_roots(self, kind: NodeKind | None = None) -> Iterator[GraphNode]:
        """Iterate root nodes, optionally filtered by NodeKind.

        Args:
            kind: If None, returns REQ + JOURNEY roots (current behavior,
                  excludes FILE nodes). If NodeKind.FILE, returns all FILE
                  nodes from _index. Otherwise, filters _roots by the
                  specified kind.

        Yields:
            GraphNode instances matching the filter criteria.
        """
        if kind is None:
            yield from self._roots
        elif kind == NodeKind.FILE:
            for node in self._index.values():
                if node.kind == NodeKind.FILE:
                    yield node
        else:
            for node in self._roots:
                if node.kind == kind:
                    yield node

    def root_count(self) -> int:
        """Return number of root nodes."""
        return len(self._roots)

    def has_root(self, node_id: str) -> bool:
        """Check if a node ID is a root."""
        return any(r.id == node_id for r in self._roots)

    def find_by_id(self, node_id: str) -> GraphNode | None:
        """Find node by ID.

        Args:
            node_id: The node ID to find.

        Returns:
            The matching GraphNode, or None if not found.
        """
        return self._index.get(node_id)

    # Implements: REQ-p00014-R
    def _resolution_class(self, target_id: str) -> FaultClass:
        """Which class an item that read but did not resolve reached.

        A label that names no assertion of a requirement that exists is a
        different finding from a requirement nothing holds: the first is
        always the author's, the second may be a sibling that has not
        authored it yet.  Reporting the later class than the reference
        reached would describe a defect the author does not have.
        """
        if self._resolver is not None:
            split = self._resolver.split_assertion_ref(target_id)
            if split is not None and self.find_by_id(split[0]) is not None:
                return FaultClass.UNKNOWN_ASSERTION
        return FaultClass.UNKNOWN_REQUIREMENT

    def make_assertion_id(self, req_id: str, label: str) -> str:
        """Compose an assertion node ID using the configured separator.

        Internal IDs are spelled in the same canonical form a reader would
        write (e.g. ``EVS-PRD-foo/A`` when ``separator="/"``), so a node's
        id and a citation of it are the same string.
        """
        return self.resolver.make_assertion_id(req_id, label)

    def all_nodes(self) -> Iterator[GraphNode]:
        """Iterate ALL nodes in graph, including orphans.

        Yields:
            All GraphNode instances in the graph.
        """
        yield from self._index.values()

    def all_connected_nodes(self, order: str = "pre") -> Iterator[GraphNode]:
        """Iterate nodes reachable from roots (excludes orphans).

        Args:
            order: Traversal order ("pre", "post", "level").

        Yields:
            GraphNode instances reachable from root nodes.
        """
        for root in self._roots:
            yield from root.walk(order)

    def nodes_by_kind(self, kind: NodeKind) -> Iterator[GraphNode]:
        """Get all nodes of a specific kind.

        Args:
            kind: The NodeKind to filter by.

        Yields:
            GraphNode instances of the specified kind.
        """
        for node in self._index.values():
            if node.kind == kind:
                yield node

    # Implements: REQ-d00130-E
    def iter_by_kind(self, kind: NodeKind) -> Iterator[GraphNode]:
        """Iterate all nodes of a specific kind from the index.

        Equivalent to nodes_by_kind() but named consistently with the
        iterator-only API convention (iter_roots, iter_children, etc.).

        Args:
            kind: The NodeKind to filter by.

        Yields:
            GraphNode instances of the specified kind.
        """
        for node in self._index.values():
            if node.kind == kind:
                yield node

    def node_count(self) -> int:
        """Return total number of nodes in the graph."""
        return len(self._index)

    def clone(self) -> TraceGraph:
        """Create a deep copy of this graph.

        All nodes, edges, and relationships are cloned. The new graph
        is completely independent - mutations to one do not affect the other.

        Returns:
            A new TraceGraph with all data deep copied.
        """
        import copy

        return copy.deepcopy(self)

    # ─────────────────────────────────────────────────────────────────────────
    # Detection API: Orphans and Unresolved References
    # ─────────────────────────────────────────────────────────────────────────

    def orphaned_nodes(self) -> Iterator[GraphNode]:
        """Iterate over orphaned nodes (nodes without parents).

        Orphans are nodes that were never linked to a parent during
        graph construction. This excludes root nodes which are intentionally
        parentless.

        Yields:
            GraphNode instances that are orphaned.
        """
        for node_id in self._orphaned_ids:
            node = self._index.get(node_id)
            if node:
                yield node

    def has_orphans(self) -> bool:
        """Check if the graph has orphaned nodes."""
        return len(self._orphaned_ids) > 0

    def orphan_count(self) -> int:
        """Return the number of orphaned nodes."""
        return len(self._orphaned_ids)

    def unresolved_references(self) -> list[ReferenceFault]:
        """Every reference fault detected during build, of every class.

        The list holds all five fault classes: a reference that did not read
        as an identifier (`FaultClass.MALFORMED`), one that read and named
        nothing the graph holds (the three `UNKNOWN_*` classes), and one that
        resolved but declares a refused relationship (`FaultClass.FORBIDDEN`).
        The report names only the `UNKNOWN_*` classes unresolved
        (REQ-d00272-P); the class on each fault says which it is.

        Returns:
            List of ReferenceFault instances.
        """
        return list(self._unresolved_references)

    def has_unresolved_references(self) -> bool:
        """Whether the graph holds a reference fault of any class."""
        return len(self._unresolved_references) > 0

    # Implements: REQ-d00272-G
    def style_findings(self) -> list[StyleFinding]:
        """Get all keyword-form style findings detected during build."""
        return list(self._style_findings)

    # Implements: REQ-d00272-O
    def undeclared_relationships(self) -> list[UndeclaredRelationship]:
        """Get every comment that cites an identifier without declaring one."""
        return list(self._undeclared_relationships)

    # Implements: REQ-d00272-N
    def identifier_form_findings(self) -> list[IdentifierFormFinding]:
        """Get every reference spelled in a non-canonical admitted form."""
        return list(self._identifier_form_findings)

    # Implements: REQ-d00287-I
    def placeholder_findings(self) -> list[PlaceholderFinding]:
        """Get every target declared as not yet chosen."""
        return list(self._placeholder_findings)

    # Implements: REQ-d00241-F
    def unscanned_keyword_files(self) -> list[UnscannedKeywordFile]:
        """Every file the scan declined to read that cites a requirement.

        A file inside a scanned directory that the ignore configuration does
        not exclude, that the patterns declared for its kind do not select,
        and that carries a *Traceability* keyword anyway. The keyword was
        never read, so nothing here says whether it would have bound -- only
        that a citation was written where the tool was not looking.
        """
        return list(self._unscanned_keyword_files)

    # Implements: REQ-d00274-G
    def unbound_citations(self) -> list[UnboundCitation]:
        """Every citation in a test file that attached to no test.

        The reference resolved; no test declaration was found beneath it. It
        contributes no coverage (REQ-d00274-H), so what it names would read as
        untested rather than as wrongly tested were this list not consulted.
        """
        return list(self._unbound_citations)

    def duplicate_req_ids(self) -> dict[str, list[str]]:
        """Return cross-file duplicate REQ IDs detected at build time.

        Maps the canonical REQ ID (the first occurrence's real ID) to the
        ordered list of source file paths that defined it. Subsequent
        occurrences are present in the graph under synthetic IDs of the form
        ``<canonical>#<file-stem>`` and carry ``is_duplicate=True`` in their
        content fields.
        """
        return {k: list(v) for k, v in self._duplicate_req_ids.items()}

    def has_duplicate_req_ids(self) -> bool:
        """Check if the graph has any cross-file duplicate REQ IDs."""
        return len(self._duplicate_req_ids) > 0

    # Implements: REQ-d00285-G
    def record_ingestion_fault(
        self,
        path: str,
        stage: str,
        cause: str,
        line: int | None = None,
        target: str | None = None,
        partial: bool = False,
    ) -> None:
        """Record an artifact an ingestion pass over this graph could not read in full."""
        _record_ingestion_fault(self._ingestion_faults, path, stage, cause, line, target, partial)

    # Implements: REQ-d00285-G
    def ingestion_faults(self) -> list[IngestionFault]:
        """Every artifact ingestion reached and produced no content from.

        A results or coverage artifact that would not parse, that no reporter
        reads, or that a configured target pointed outside the repository.
        Nothing here says a test failed -- it says a report of the run never
        became part of the graph, so any figure computed without it is
        computed over less than was measured.
        """
        return list(self._ingestion_faults)

    # Implements: REQ-d00283-R+S+T+V, REQ-d00311-N
    def record_unread_artifact(self, artifact: UnreadArtifact) -> None:
        """Record an artifact a test target names that the build did not read."""
        _record_unread_artifact(self._unread_artifacts, artifact)

    # Implements: REQ-d00283-R+S+T+V, REQ-d00311-N
    def unread_artifacts(self) -> list[UnreadArtifact]:
        """Every artifact a test target names that the build did not read."""
        return list(self._unread_artifacts)

    # ─────────────────────────────────────────────────────────────────────────
    # Reachability API
    # ─────────────────────────────────────────────────────────────────────────

    def is_reachable_to_requirement(self, node: GraphNode) -> bool:
        """Check if node is connected to any REQUIREMENT via traceability edges.

        Traverses ancestors excluding structural edges (CONTAINS, STRUCTURES).
        A node is "linked" if it can reach a REQUIREMENT through traceability
        edges like IMPLEMENTS, VERIFIES, YIELDS, etc.
        """
        for ancestor in node.ancestors(edge_kinds=_TRACEABILITY_EDGE_KINDS):
            if ancestor.kind == NodeKind.REQUIREMENT:
                return True
        return False

    def iter_unlinked(self, kind: NodeKind) -> Iterator[GraphNode]:
        """Iterate nodes of given kind that have a FILE parent but no requirement link.

        "Unlinked" means the node is structurally sound (has FILE parent via
        CONTAINS) but has no path to any REQUIREMENT through traceability edges.

        Args:
            kind: The NodeKind to check (typically TEST or CODE).

        Yields:
            Unlinked GraphNode instances.
        """
        for node in self.iter_by_kind(kind):
            # Must have a FILE parent (not a structural orphan)
            has_file_parent = any(
                p.kind == NodeKind.FILE for p in node.iter_parents(edge_kinds={EdgeKind.CONTAINS})
            )
            if has_file_parent and not self.is_reachable_to_requirement(node):
                yield node

    def iter_structural_orphans(self) -> Iterator[GraphNode]:
        """Iterate nodes that have no FILE ancestor.

        Structural orphans indicate build pipeline bugs — nodes that
        failed to wire into the file structure.
        Skips FILE nodes (they are files) and INSTANCE nodes (virtual, no file).

        Yields:
            Structurally orphaned GraphNode instances.
        """
        skip_kinds = {NodeKind.FILE}
        for node in self.all_nodes():
            if node.kind in skip_kinds:
                continue
            # INSTANCE nodes are virtual (no file) — skip
            stereotype = node.get_field("stereotype")
            if stereotype is not None and getattr(stereotype, "value", None) == "instance":
                continue
            if node.file_node() is None:
                yield node

    # ─────────────────────────────────────────────────────────────────────────
    # Mutation Infrastructure
    # ─────────────────────────────────────────────────────────────────────────

    @property
    def terms(self) -> TermDictionary:
        """Read-only access to the term dictionary."""
        return self._terms

    @property
    def mutation_log(self) -> MutationLog:
        """Access the mutation log for this graph."""
        return self._mutation_log

    def deleted_nodes(self) -> list[GraphNode]:
        """Get all nodes that have been deleted from this graph.

        Deleted nodes are preserved for delta reporting and undo operations.

        Returns:
            List of deleted GraphNode instances.
        """
        return list(self._deleted_nodes)

    def has_deletions(self) -> bool:
        """Check if any nodes have been deleted."""
        return len(self._deleted_nodes) > 0

    # Implements: REQ-d00134-F
    def undo_last(self) -> MutationEntry | None:
        """Undo the most recent mutation.

        Reverses the last mutation using its before_state and removes
        it from the mutation log.

        Returns:
            The undone MutationEntry, or None if log is empty.
        """
        entry = self._mutation_log.pop()
        if entry:
            self._apply_undo(entry)
        return entry

    # Implements: REQ-o00062-G
    def undo_to(self, mutation_id: str) -> list[MutationEntry]:
        """Undo all mutations back to (and including) a specific mutation.

        Args:
            mutation_id: The mutation ID to undo back to.

        Returns:
            List of undone MutationEntry instances in reverse order.

        Raises:
            ValueError: If the mutation_id is not found.
        """
        # Find all entries from the target to the end
        entries_to_undo = self._mutation_log.entries_since(mutation_id)
        undone: list[MutationEntry] = []

        # Undo in reverse order (most recent first)
        for _ in range(len(entries_to_undo)):
            entry = self._mutation_log.pop()
            if entry:
                self._apply_undo(entry)
                undone.append(entry)

        return undone

    # Implements: REQ-o00062-G
    def _apply_undo(self, entry: MutationEntry) -> None:
        """Apply an undo operation based on mutation type.

        Restores the graph state from entry.before_state.

        Args:
            entry: The mutation entry to reverse.
        """
        op = entry.operation

        if op == "rename_node":
            self._undo_rename_node(entry)
        elif op == "update_title":
            self._undo_update_title(entry)
        elif op == "change_status":
            self._undo_change_status(entry)
        elif op == "set_stereotype":
            self._undo_set_stereotype(entry)
        elif op == "add_requirement":
            self._undo_add_requirement(entry)
        elif op == "delete_requirement":
            self._undo_delete_requirement(entry)
        elif op == "add_edge":
            self._undo_add_edge(entry)
        elif op == "delete_edge":
            self._undo_delete_edge(entry)
        elif op == "change_edge_kind":
            self._undo_change_edge_kind(entry)
        elif op == "change_edge_targets":
            self._undo_change_edge_targets(entry)
        elif op == "add_assertion":
            self._undo_add_assertion(entry)
        elif op == "delete_assertion":
            self._undo_delete_assertion(entry)
        elif op == "update_assertion":
            self._undo_update_assertion(entry)
        elif op == "rename_assertion":
            self._undo_rename_assertion(entry)
        elif op == "move_node_to_file":
            self._undo_move_node_to_file(entry)
        elif op == "rename_file":
            self._undo_rename_file(entry)
        elif op == "add_file_node":
            self._undo_add_file_node(entry)
        elif op == "fix_broken_reference":
            self._undo_fix_broken_reference(entry)
        elif op in (
            "update_journey_field",
            "update_journey_section",
            "add_journey_section",
            "delete_journey_section",
            "reconstruct_journey_body",
        ):
            self._undo_journey_body_mutation(entry)
        elif op == "add_journey":
            self._undo_add_journey(entry)
        elif op == "delete_journey":
            self._undo_delete_journey(entry)
        elif op == "update_remainder":
            self._undo_update_remainder(entry)
        elif op == "add_remainder":
            self._undo_add_remainder(entry)
        elif op == "delete_remainder":
            self._undo_delete_remainder(entry)
        elif op == "add_changelog_entry":
            self._undo_add_changelog_entry(entry)
        elif op in DECLARATION_OPERATIONS:
            self._undo_declaration_mutation(entry)
        # Unknown operations are silently ignored (forward compatibility)

        # Implements: REQ-p00017-B, REQ-o00062-G
        # A rename respelled citations in code and test files; undoing it
        # puts their text back. A citation in another member's file is
        # restored by the federation, which can find that file.
        restore_respellings(entry.before_state.get("respelled_citations"), self._index.get)
        self.follow_unbound_citations(entry.before_state.get("respelled_citations"))

    # Implements: REQ-p00017-B, REQ-d00132-G
    def _retarget_broken_refs(self, old_id: str, new_id: str) -> None:
        """Rewrite broken references (and their leftovers) after a rename.

        Handles the renamed node as broken-ref source, as exact target, and
        as the base of assertion-suffixed targets (``old_id-<label>``, the
        form partial multi-assertion leftovers take). All ReferenceFault
        fields (diagnostic, presumed_foreign) are preserved. When a target
        changes, the source node's stored leftover field is kept in sync so
        the render agrees with the broken-reference report (REQ-d00132-G).
        """
        suffix_prefix = old_id + "-"
        for i, br in enumerate(self._unresolved_references):
            new_source = new_id if br.source_id == old_id else br.source_id
            if br.target_id == old_id:
                new_target = new_id
            elif br.target_id.startswith(suffix_prefix):
                new_target = new_id + br.target_id[len(old_id) :]
            else:
                new_target = br.target_id
            if (new_source, new_target) == (br.source_id, br.target_id):
                continue
            self._unresolved_references[i] = replace(br, source_id=new_source, target_id=new_target)
            if new_target != br.target_id:
                source_node = self._index.get(new_source)
                ref_kind = EdgeKind(br.edge_kind)
                self._remove_leftover_ref(source_node, ref_kind, br.target_id)
                self._add_leftover_ref(source_node, ref_kind, new_target)

    # Implements: REQ-o00062-G
    def _undo_rename_node(self, entry: MutationEntry) -> None:
        """Undo a node rename operation."""
        old_id = entry.before_state.get("id")
        new_id = entry.after_state.get("id")
        if old_id and new_id and new_id in self._index:
            node = self._index.pop(new_id)
            node.set_id(old_id)
            self._index[old_id] = node

        # Reverse assertion/step child-id cascade recorded during rename_node.
        for old_child_id, new_child_id in entry.after_state.get("child_ids_renamed", []):
            child = self._index.pop(new_child_id, None)
            if child is not None:
                child.set_id(old_child_id)
                self._index[old_child_id] = child

        # Reverse the broken-reference/leftover retargeting done by rename_node.
        if old_id and new_id:
            self._retarget_broken_refs(new_id, old_id)
        self._restore_journey_bodies(entry)
        self._restore_changed_copies(entry)

    # Implements: REQ-o00062-G
    def _undo_update_title(self, entry: MutationEntry) -> None:
        """Undo a title update operation."""
        node_id = entry.target_id
        old_title = entry.before_state.get("title")
        if node_id in self._index and old_title is not None:
            self._index[node_id].set_label(old_title)
            self._restore_journey_bodies(entry)
        self._restore_changed_copies(entry)

    # Implements: REQ-o00062-G
    def _undo_change_status(self, entry: MutationEntry) -> None:
        """Undo a status change operation."""
        node_id = entry.target_id
        old_status = entry.before_state.get("status")
        if node_id in self._index and old_status is not None:
            self._index[node_id].set_field("status", old_status)
        self._restore_changed_copies(entry)

    # Implements: REQ-o00062-G
    def _undo_set_stereotype(self, entry: MutationEntry) -> None:
        """Undo a set_stereotype operation (node + assertion children).

        Each node takes back the stereotype it held, including none.
        """
        node = self._index.get(entry.target_id)
        if node is not None:
            self._unbind_citations(node, entry.after_state.get("resolved_citations", []))
        self._restore_changed_copies(entry)
        self._restore_refinements(entry.after_state.get("rejudged_refinements", []))
        old = entry.before_state.get("stereotype")
        if node is not None:
            node.set_field("stereotype", Stereotype(old) if old is not None else None)
        for child_id, child_old in entry.before_state.get("assertion_stereotypes", {}).items():
            child = self._index.get(child_id)
            if child is not None:
                child.set_field(
                    "stereotype", Stereotype(child_old) if child_old is not None else None
                )

    # Implements: REQ-o00062-G
    def _undo_add_requirement(self, entry: MutationEntry) -> None:
        """Undo an add requirement operation (delete the added node)."""
        node_id = entry.target_id
        if node_id in self._index:
            node = self._index.pop(node_id)
            # Remove from roots if present
            self._roots = [r for r in self._roots if r.id != node_id]
            # Remove edges
            for parent in list(node.iter_parents()):
                parent.unlink(node)
        self._restore_reclassed_faults(entry)

    # Implements: REQ-o00062-P
    @staticmethod
    def _restore_edge_attrs(edge: Any, metadata: dict, targets: list[str]) -> None:
        """Reapply captured metadata and assertion targets to a replayed edge.

        assertion_targets is a first-class Edge attribute, not metadata.
        Dropping it silently downgrades assertion-scoped references to blanket
        whole-requirement ones. Implements: REQ-o00062-P
        """
        if edge is None:
            return
        if metadata:
            edge.metadata.update(metadata)
        if targets:
            edge.assertion_targets.clear()
            edge.assertion_targets.extend(targets)

    # Implements: REQ-o00062-P
    def _undo_delete_requirement(self, entry: MutationEntry) -> None:
        """Undo a delete requirement, restoring the node AND its attachment.

        Restoring index membership alone leaves the requirement orphaned:
        with no CONTAINS edge from its FILE it renders into no file, so a
        "successful" undo would still lose it on the next save. Both edge
        directions, assertion children, orphan bookkeeping, and root
        membership are restored too. Implements: REQ-o00062-P
        """
        if entry.before_state.get("disposition") == "retired":
            retired = self._index.get(entry.target_id)
            if retired is not None:
                retired.set_field("status", entry.before_state.get("status"))
            return

        node_id = entry.target_id
        node = None
        for i, deleted in enumerate(self._deleted_nodes):
            if deleted.id == node_id:
                node = self._deleted_nodes.pop(i)
                self._index[node_id] = node
                break
        if node is None:
            return

        # Restore the children popped alongside the node
        for child_id in entry.before_state.get(
            "structured_child_ids", entry.before_state.get("assertion_child_ids", [])
        ):
            for i, deleted in enumerate(self._deleted_nodes):
                if deleted.id == child_id:
                    self._index[child_id] = self._deleted_nodes.pop(i)
                    break

        # Replay both edge directions with their metadata and targets
        for parent_id, kind, metadata, targets in entry.before_state.get("parent_edges", []):
            parent = self._index.get(parent_id)
            if parent is not None:
                self._restore_edge_attrs(parent.link(node, EdgeKind(kind)), metadata, targets)
        for child_id, kind, metadata, targets in entry.before_state.get("child_edges", []):
            child = self._index.get(child_id)
            if child is not None:
                self._restore_edge_attrs(node.link(child, EdgeKind(kind)), metadata, targets)

        # Children orphaned by the deletion are attached again
        for child_id in entry.before_state.get("orphaned_child_ids", []):
            self._orphaned_ids.discard(child_id)

        # Restore as root if it was one
        if entry.before_state.get("was_root") and not any(r.id == node_id for r in self._roots):
            self._roots.append(node)

        # Restore broken references retired with the node (REQ-d00132-G)
        for br_dict in entry.before_state.get("purged_broken_refs", []):
            self._unresolved_references.append(ReferenceFault(**br_dict))

        # Citations of it name it again, and its copies come back.
        for record in reversed(entry.before_state.get("withdrawn_citations", [])):
            if "fault" not in record or "member" in record:
                continue
            citer = self._index.get(record["source_id"])
            if citer is not None:
                self._restore_citation(citer, record)
        for record in reversed(entry.before_state.get("withdrawn_copies", [])):
            if "member_ids" in record and "member" not in record:
                self._restore_copy(record, self._index.get)
        self._restore_reclassed_faults(entry)

    # Stored ref fields hold UNRESOLVED leftovers only (REQ-d00132-F/G):
    # build() strips refs that became edges, and the mutation paths below
    # keep the leftovers in sync so the render (derived-from-edges UNION
    # leftovers) always reflects the graph.
    _LEFTOVER_REF_FIELDS = {
        EdgeKind.IMPLEMENTS: "implements_refs",
        EdgeKind.REFINES: "refines_refs",
    }

    # Implements: REQ-d00132-G
    def _add_leftover_ref(self, node: GraphNode | None, edge_kind: EdgeKind, ref: str) -> None:
        """Record an unresolved reference so it keeps rendering.

        Implements: REQ-d00132-G
        """
        field = self._LEFTOVER_REF_FIELDS.get(edge_kind)
        if node is None or field is None or node.kind != NodeKind.REQUIREMENT:
            return
        stored = list(node.get_field(field) or [])
        if ref not in stored:
            stored.append(ref)
            node.set_field(field, stored)

    # Implements: REQ-d00132-G
    def _remove_leftover_ref(self, node: GraphNode | None, edge_kind: EdgeKind, ref: str) -> None:
        """Drop an unresolved reference that has been resolved or undone.

        Implements: REQ-d00132-G
        """
        field = self._LEFTOVER_REF_FIELDS.get(edge_kind)
        if node is None or field is None or node.kind != NodeKind.REQUIREMENT:
            return
        stored = list(node.get_field(field) or [])
        if ref in stored:
            stored.remove(ref)
            node.set_field(field, stored)

    # Implements: REQ-o00062-G
    def _undo_add_edge(self, entry: MutationEntry) -> None:
        """Undo an add edge operation."""
        if entry.after_state.get("duplicate"):
            return  # No-op was recorded; nothing to undo
        source_id = entry.before_state.get("source_id")
        target_id = entry.before_state.get("target_id")
        was_orphan = entry.before_state.get("was_orphan", False)

        if source_id and target_id:
            # Check if this was a broken reference (never created actual edge)
            if entry.after_state.get("broken"):
                # Remove from broken references
                self._unresolved_references = [
                    br
                    for br in self._unresolved_references
                    if not (br.source_id == source_id and br.target_id == target_id)
                ]
                kind_val = entry.after_state.get("edge_kind", "")
                if kind_val:
                    self._remove_leftover_ref(
                        self._index.get(source_id), EdgeKind(kind_val), target_id
                    )
            else:
                # Remove the specific edge that was added
                source = self._index.get(source_id)
                target = self._index.get(target_id)
                if source and target:
                    edge_kind_val = entry.after_state.get("edge_kind", "")
                    at = tuple(entry.after_state.get("assertion_targets", []))
                    for edge in list(target.iter_outgoing_edges()):
                        if (
                            edge.target.id == source_id
                            and edge.kind.value == edge_kind_val
                            and tuple(edge.assertion_targets) == at
                        ):
                            target.remove_edge(edge)
                            break
                    self._restore_journey_bodies(entry)

            # Restore orphan status
            if was_orphan and source_id in self._index:
                self._orphaned_ids.add(source_id)

    # Implements: REQ-o00062-G
    def _undo_delete_edge(self, entry: MutationEntry) -> None:
        """Undo a delete edge operation (restore the edge)."""
        source_id = entry.before_state.get("source_id")
        target_id = entry.before_state.get("target_id")
        edge_kind_str = entry.before_state.get("edge_kind")
        assertion_targets = entry.before_state.get("assertion_targets", [])
        old_metadata = entry.before_state.get("metadata", {})
        became_orphan = entry.after_state.get("became_orphan", False)

        if source_id and target_id and edge_kind_str:
            source = self._index.get(source_id)
            target = self._index.get(target_id)
            if source and target:
                edge_kind = EdgeKind(edge_kind_str)
                edge = target.link(source, edge_kind, assertion_targets or None)
                edge.metadata.update(old_metadata)
                self._restore_journey_bodies(entry)

                # Remove from orphans if it was marked orphan after deletion
                if became_orphan:
                    self._orphaned_ids.discard(source_id)

    # Implements: REQ-o00062-G
    def _undo_change_edge_kind(self, entry: MutationEntry) -> None:
        """Undo an edge kind change."""
        source_id = entry.before_state.get("source_id")
        target_id = entry.before_state.get("target_id")
        old_kind = entry.before_state.get("edge_kind")
        if source_id and target_id and old_kind:
            source = self._index.get(source_id)
            target = self._index.get(target_id)
            if source and target:
                # Find and update the edge (dataclass field, not _kind)
                for edge in source.iter_incoming_edges():
                    if edge.source.id == target_id:
                        edge.kind = EdgeKind(old_kind)
                        break
                self._restore_journey_bodies(entry)

    # Implements: REQ-o00062-G
    def _undo_change_edge_targets(self, entry: MutationEntry) -> None:
        """Undo an edge assertion_targets change."""
        source_id = entry.before_state.get("source_id")
        target_id = entry.before_state.get("target_id")
        old_targets = entry.before_state.get("assertion_targets", [])
        if source_id and target_id:
            source = self._index.get(source_id)
            if source:
                for edge in source.iter_incoming_edges():
                    if edge.source.id == target_id and edge.kind in (
                        EdgeKind.IMPLEMENTS,
                        EdgeKind.REFINES,
                        EdgeKind.VALIDATES,
                    ):
                        edge.assertion_targets.clear()
                        edge.assertion_targets.extend(old_targets)
                        break
                self._restore_journey_bodies(entry)

    # Implements: REQ-o00062-G
    def _undo_move_node_to_file(self, entry: MutationEntry) -> None:
        """Undo a move_node_to_file operation."""
        node_id = entry.target_id
        old_file_id = entry.before_state.get("file_id")
        new_file_id = entry.after_state.get("file_id")
        old_metadata = entry.before_state.get("metadata", {})

        if node_id and old_file_id and new_file_id:
            node = self._index.get(node_id)
            old_file = self._index.get(old_file_id)
            new_file = self._index.get(new_file_id)

            if node and old_file and new_file:
                # Unlink from new file
                new_file.unlink(node)

                # Re-link to old file with original metadata
                edge = old_file.link(node, EdgeKind.CONTAINS)
                edge.metadata.update(old_metadata)

    # Implements: REQ-o00062-G
    def _undo_rename_file(self, entry: MutationEntry) -> None:
        """Undo a rename_file operation."""
        old_id = entry.before_state.get("id")
        new_id = entry.after_state.get("id")
        old_rel_path = entry.before_state.get("relative_path")
        old_abs_path = entry.before_state.get("absolute_path")

        if old_id and new_id and new_id in self._index:
            node = self._index.pop(new_id)
            node.set_id(old_id)
            self._index[old_id] = node

            if old_rel_path is not None:
                node.set_field("relative_path", old_rel_path)
            if old_abs_path is not None:
                node.set_field("absolute_path", old_abs_path)

    # Implements: REQ-o00062-G
    def _undo_fix_broken_reference(self, entry: MutationEntry) -> None:
        """Undo a fix broken reference operation."""
        source_id = entry.before_state.get("source_id")
        old_target_id = entry.before_state.get("old_target_id")
        new_target_id = entry.after_state.get("new_target_id")
        edge_kind_str = entry.before_state.get("edge_kind")
        was_orphan = entry.before_state.get("was_orphan", False)

        if source_id and old_target_id and new_target_id and edge_kind_str:
            source = self._index.get(source_id)

            # Check if the fix was successful (actual edge created)
            if entry.after_state.get("fixed"):
                # Remove the edge that was created
                new_target = self._index.get(new_target_id)
                if source and new_target:
                    new_target.unlink(source)
                    self._restore_journey_bodies(entry)
            else:
                # Remove from broken references (with new target)
                self._unresolved_references = [
                    br
                    for br in self._unresolved_references
                    if not (br.source_id == source_id and br.target_id == new_target_id)
                ]
                self._remove_leftover_ref(source, EdgeKind(edge_kind_str), new_target_id)

            # Restore the original broken reference and its leftover (REQ-d00132-G)
            self._unresolved_references.append(
                ReferenceFault(
                    source_id=source_id,
                    target_id=old_target_id,
                    edge_kind=edge_kind_str,
                    fault_class=self._resolution_class(old_target_id),
                )
            )
            self._add_leftover_ref(source, EdgeKind(edge_kind_str), old_target_id)

            # Restore orphan status
            if was_orphan and source_id in self._index:
                self._orphaned_ids.add(source_id)

    # Implements: REQ-o00062-G
    def _undo_add_assertion(self, entry: MutationEntry) -> None:
        """Undo an add assertion operation.

        The requirement takes back its hash before the copies made of it are
        restored, since a restored copy says what its original says.
        """
        assertion_id = entry.target_id
        if assertion_id in self._index:
            node = self._index[assertion_id]
            parent = self._index.get(entry.before_state.get("parent_id", ""))
            if parent is not None and "parent_hash" in entry.before_state:
                parent.set_field("hash", entry.before_state["parent_hash"])
            self._unbind_citations(node, entry.after_state.get("resolved_citations", []))
            self._index.pop(assertion_id)
            for parent in list(node.iter_parents()):
                parent.unlink(node)
                # Restore parent hash (even if None)
                if "parent_hash" in entry.before_state:
                    parent.set_field("hash", entry.before_state["parent_hash"])

    # Implements: REQ-o00062-P
    def _undo_delete_assertion(self, entry: MutationEntry) -> None:
        """Undo a delete assertion operation.

        A retirement is undone by restoring the text. A removal is undone by
        moving every relabelled *Assertion* back, in descending order, and
        then restoring the removed one at its former position.
        """
        parent = self._index.get(entry.before_state.get("parent_id", ""))
        old_text = entry.before_state.get("text")

        if entry.before_state.get("disposition") == "removed":
            if parent is None:
                return
            for rename in reversed(entry.before_state.get("renames", [])):
                moved = self._index.get(rename["new_id"])
                if moved is not None:
                    self._relabel_assertion(moved, parent, rename["old_label"])
            for i, deleted in enumerate(self._deleted_nodes):
                if deleted.id == entry.target_id:
                    node = self._deleted_nodes.pop(i)
                    self._index[node.id] = node
                    edge = parent.link(node, EdgeKind.STRUCTURES)
                    edge.metadata["render_order"] = entry.before_state.get("render_order", 0.0)
                    break
            self._restore_journey_bodies(entry)
        else:
            node = self._index.get(entry.target_id)
            if node is None or old_text is None:
                return
            node.set_label(apply_directive(node, old_text))
            if parent is not None:
                self._unsever_citations(
                    node, parent, entry.after_state.get("severed_citations", [])
                )

        if parent is not None and "parent_hash" in entry.before_state:
            parent.set_field("hash", entry.before_state["parent_hash"])
        if entry.before_state.get("disposition") != "removed" and parent is not None:
            node = self._index.get(entry.target_id)
            if node is not None:
                _mirror_onto_instances(node, parent)

    # Implements: REQ-p00002-E
    def _undo_update_assertion(self, entry: MutationEntry) -> None:
        """Undo an assertion text update."""
        node_id = entry.target_id
        old_text = entry.before_state.get("text")
        if node_id in self._index and old_text is not None:
            node = self._index[node_id]
            # Restoring the text has to restore what the text SAYS: an
            # *Assertion* retired by a mutation and then un-retired by its
            # undo would otherwise keep the flag and stay out of every
            # denominator it had rejoined.
            node.set_label(apply_directive(node, old_text))
            parent_id = entry.before_state.get("parent_id")
            parent = self._index.get(parent_id) if parent_id else None
            if parent is not None:
                self._unsever_citations(
                    node, parent, entry.after_state.get("severed_citations", [])
                )
            self._unbind_citations(node, entry.after_state.get("resolved_citations", []))
            # Restore parent hash (even if None)
            if parent is not None and "parent_hash" in entry.before_state:
                parent.set_field("hash", entry.before_state["parent_hash"])
            if parent is not None:
                _mirror_onto_instances(node, parent)

    # Implements: REQ-o00062-G
    def _undo_rename_assertion(self, entry: MutationEntry) -> None:
        """Undo an assertion rename."""
        old_id = entry.before_state.get("id")
        new_id = entry.after_state.get("id")
        old_label = entry.before_state.get("label")
        new_label = entry.after_state.get("label")

        parent = self._index.get(entry.before_state.get("parent_id", ""))
        if old_id and new_id and new_label and old_label and new_id in self._index:
            if parent is not None:
                self._relabel_assertion(self._index[new_id], parent, old_label)
                self._reconcile_journey_bodies(*self._journeys_validating(parent))

            # Restore parent hash (even if None)
            parent_id = entry.before_state.get("parent_id")
            if parent_id and parent_id in self._index and "parent_hash" in entry.before_state:
                self._index[parent_id].set_field("hash", entry.before_state["parent_hash"])
        self._restore_changed_copies(entry)

    # Implements: REQ-o00062-G
    def _undo_journey_body_mutation(self, entry: MutationEntry) -> None:
        """Undo a journey field/section/body mutation by restoring body + fields."""
        node_id = entry.target_id
        if node_id not in self._index:
            return
        node = self._index[node_id]
        # Restore body
        old_body = entry.before_state.get("body")
        if old_body is not None:
            node.set_field("body", old_body)
        # Restore field if present (update_journey_field)
        field = entry.before_state.get("field")
        if field:
            old_value = entry.before_state.get("value")
            if field == "preamble":
                node.set_field("body_lines", old_value.splitlines() if old_value else [])
            else:
                node.set_field(field, old_value)
        # Restore section if present (update/delete section)
        old_name = entry.before_state.get("name")
        old_content = entry.before_state.get("content")
        op = entry.operation
        if op == "add_journey_section":
            # Remove the added section (last one matching after_state name)
            added_name = entry.after_state.get("name")
            sections = node.get_field("sections", [])
            for i in range(len(sections) - 1, -1, -1):
                if sections[i]["name"] == added_name:
                    sections.pop(i)
                    break
            node.set_field("sections", sections)
        elif op == "delete_journey_section" and old_name is not None:
            # Re-insert deleted section
            sections = node.get_field("sections", [])
            sections.append({"name": old_name, "content": old_content or ""})
            node.set_field("sections", sections)
        elif op == "update_journey_section" and old_name is not None:
            # Restore section name/content
            current_name = entry.after_state.get("name")
            sections = node.get_field("sections", [])
            for s in sections:
                if s["name"] == current_name:
                    s["name"] = old_name
                    if old_content is not None:
                        s["content"] = old_content
                    break
            node.set_field("sections", sections)

    # Implements: REQ-o00062-G
    def _undo_add_journey(self, entry: MutationEntry) -> None:
        """Undo an add journey operation (delete the added node)."""
        node_id = entry.target_id
        if node_id in self._index:
            node = self._index.pop(node_id)
            for parent in list(node.iter_parents()):
                parent.unlink(node)

    # Implements: REQ-o00062-P
    def _undo_delete_journey(self, entry: MutationEntry) -> None:
        """Undo a delete journey operation, restoring the node AND its edges.

        Restoring index membership alone leaves the journey orphaned: with no
        CONTAINS edge from its FILE it belongs to no file and renders nowhere,
        so a "successful" undo would still lose it on the next save. Root
        membership and both edge directions are restored too.
        """
        node_id = entry.target_id
        node = None
        for i, deleted in enumerate(self._deleted_nodes):
            if deleted.id == node_id:
                node = self._deleted_nodes.pop(i)
                self._index[node_id] = node
                break
        if node is None:
            return

        for parent_id, kind, metadata, targets in entry.before_state.get("parent_edges", []):
            parent = self._index.get(parent_id)
            if parent is None:
                continue
            self._restore_edge_attrs(parent.link(node, EdgeKind(kind)), metadata, targets)

        for child_id, kind, metadata, targets in entry.before_state.get("child_edges", []):
            child = self._index.get(child_id)
            if child is None:
                continue
            self._restore_edge_attrs(node.link(child, EdgeKind(kind)), metadata, targets)

        if entry.before_state.get("was_root") and not any(r.id == node_id for r in self._roots):
            self._roots.append(node)

    # Implements: REQ-o00062-G
    def _undo_update_remainder(self, entry: MutationEntry) -> None:
        """Undo an update_remainder by restoring original text/heading."""
        node_id = entry.target_id
        if node_id not in self._index:
            return
        node = self._index[node_id]
        old_text = entry.before_state.get("text")
        old_heading = entry.before_state.get("heading")
        if old_text is not None:
            node.set_field("text", old_text)
        if old_heading is not None:
            node.set_field("heading", old_heading)
            node._label = old_heading
        parent_id = entry.before_state.get("parent_id")
        if parent_id and parent_id in self._index and "parent_hash" in entry.before_state:
            self._index[parent_id].set_field("hash", entry.before_state["parent_hash"])

    # Implements: REQ-o00062-G
    def _undo_add_remainder(self, entry: MutationEntry) -> None:
        """Undo an add_remainder by removing the created node."""
        node_id = entry.target_id
        if node_id not in self._index:
            return
        node = self._index.pop(node_id)
        for parent in list(node.iter_parents()):
            parent.unlink(node)
        parent_id = entry.before_state.get("parent_id")
        if parent_id and parent_id in self._index and "parent_hash" in entry.before_state:
            self._index[parent_id].set_field("hash", entry.before_state["parent_hash"])

    # Implements: REQ-o00062-P
    def _undo_delete_remainder(self, entry: MutationEntry) -> None:
        """Undo a delete_remainder by re-creating and re-linking the node."""
        node_id = entry.target_id
        parent_id = entry.before_state.get("parent_id")
        if not parent_id or parent_id not in self._index:
            return
        parent = self._index[parent_id]
        heading = entry.before_state.get("heading", "")
        text = entry.before_state.get("text", "")
        render_order = entry.before_state.get("render_order", 0.0)

        node = GraphNode(id=node_id, kind=NodeKind.REMAINDER, label=heading)
        node._content = {
            "heading": heading,
            "text": text,
            "order": entry.before_state.get("order", 0),
            "parse_line": entry.before_state.get("parse_line"),
            "parse_end_line": None,
        }
        self._index[node_id] = node
        parent.link(node, EdgeKind.STRUCTURES)
        for edge in parent.iter_outgoing_edges():
            if edge.kind == EdgeKind.STRUCTURES and edge.target is node:
                edge.metadata["render_order"] = render_order
                break
        if "parent_hash" in entry.before_state:
            parent.set_field("hash", entry.before_state["parent_hash"])

    # ─────────────────────────────────────────────────────────────────────────
    # Node Mutation API
    # ─────────────────────────────────────────────────────────────────────────

    # Verifies: REQ-d00256
    def rename_node(
        self,
        old_id: str,
        new_id: str,
        *,
        citation_reader: Any | None = None,
        foreign_citers: tuple[GraphNode, ...] = (),
        foreign_references: tuple[tuple[ReferenceFault, GraphNode | None], ...] = (),
    ) -> MutationEntry:
        """Rename a node (e.g., REQ-p00001 -> REQ-p00002).

        Updates the node's ID, all edges pointing to/from this node,
        and assertion IDs if the node is a requirement. Each citation in a
        code or test file that designates the requirement or one of its
        assertions is respelled under the new identifier.

        Args:
            old_id: Current node ID.
            new_id: New node ID.
            citation_reader: The federation's identifier reader, which
                reads every member's citations. Defaults to this
                repository's own grammar.
            foreign_citers: Test nodes another member holds whose citation
                binds to no test, which no relationship reaches.
            foreign_references: The unresolved references other members of
                a federation hold, each with the node that holds it.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If old_id is not found.
            ValueError: If new_id already exists, or an unresolved reference
                names it (REQ-p00017-P).
        """
        self._refuse_retired(old_id)
        if old_id not in self._index:
            raise KeyError(f"Node '{old_id}' not found")
        if new_id in self._index:
            raise ValueError(f"Node '{new_id}' already exists")

        renamed = self._index[old_id]
        respellings = []
        if renamed.kind == NodeKind.USER_JOURNEY:
            successor = journey_successor(old_id, new_id)
            self._refuse_unresolved_naming(
                lambda target: journey_successor(new_id, new_id)(target) is not None,
                new_id,
                foreign_references,
            )
            respellings = self._plan_citation_respelling(
                citers_of([(renamed, None)])
                + citers_of(
                    (child, None)
                    for child in renamed.iter_children(edge_kinds={EdgeKind.STRUCTURES})
                    if child.kind == NodeKind.STEP
                ),
                lambda _resolver: successor,
                old_id,
                citation_reader,
                foreign_citers,
            )
        if renamed.kind == NodeKind.REQUIREMENT:
            self._refuse_unresolved_naming(
                lambda target: self._names_requirement(target, new_id),
                new_id,
                foreign_references,
            )
            respellings = self._plan_citation_respelling(
                citers_of([(renamed, None)])
                + citers_of(
                    (child, None)
                    for child in renamed.iter_children(edge_kinds={EdgeKind.STRUCTURES})
                    if child.kind == NodeKind.ASSERTION
                ),
                lambda resolver: self._successor_for_rename(resolver, old_id, new_id),
                old_id,
                citation_reader,
                foreign_citers,
            )

        node = self._index.pop(old_id)
        old_title = node.get_label()

        # Create mutation entry
        entry = MutationEntry(
            operation="rename_node",
            target_id=old_id,
            before_state={
                "id": old_id,
                "title": old_title,
                "journey_bodies": self._journey_bodies_snapshot(node),
            },
            after_state={"id": new_id, "title": old_title},
        )

        # Update node ID
        node.set_id(new_id)
        self._index[new_id] = node

        # Update roots list if this was a root
        for _i, root in enumerate(self._roots):
            if root is node:
                break  # Root reference is same object, no update needed

        # Update orphaned_ids if this was an orphan
        if old_id in self._orphaned_ids:
            self._orphaned_ids.discard(old_id)
            self._orphaned_ids.add(new_id)

        # Update broken references (and their rendered leftovers) that
        # reference this node
        self._retarget_broken_refs(old_id, new_id)

        # Collect child ID pairs for undo support (assertions and steps).
        child_ids_renamed: list[tuple[str, str]] = []

        # If this is a requirement, rename its assertion children
        if node.kind == NodeKind.REQUIREMENT:
            for child in list(node.iter_children()):
                if child.kind == NodeKind.ASSERTION:
                    assertion_label = child.get_field("label", "")
                    if assertion_label:
                        # The old id is the child's own, not a recomposition of
                        # it: composing under the wrong separator would miss the
                        # index entry and leave the assertion named for the
                        # requirement's former id.
                        old_assertion_id = child.id
                        new_assertion_id = self.make_assertion_id(new_id, assertion_label)
                        if old_assertion_id in self._index:
                            self._index.pop(old_assertion_id)
                            child.set_id(new_assertion_id)
                            self._index[new_assertion_id] = child
                            child_ids_renamed.append((old_assertion_id, new_assertion_id))

        # If this is a journey, cascade the rename to all STEP children.
        # Step IDs are "<journey_id>/N"; renaming the journey requires
        # updating both the _index keys and the node .id fields so that
        # find_by_id() and graph queries return the correct nodes.
        if node.kind == NodeKind.USER_JOURNEY:
            for child in list(node.iter_children(edge_kinds={EdgeKind.STRUCTURES})):
                if child.kind == NodeKind.STEP:
                    old_step_id = child.id
                    if old_step_id.startswith(old_id + "/"):
                        step_suffix = old_step_id[len(old_id) :]  # "/N"
                        new_step_id = new_id + step_suffix
                        if old_step_id in self._index:
                            self._index.pop(old_step_id)
                            child.set_id(new_step_id)
                            self._index[new_step_id] = child
                            child_ids_renamed.append((old_step_id, new_step_id))

        # Store cascaded pairs so _undo_rename_node can reverse them.
        entry.after_state["child_ids_renamed"] = child_ids_renamed

        # Implements: REQ-p00017-B, REQ-d00328-H
        # A Satisfies: renders the references its requirement declared, so
        # each one naming the renamed requirement is respelled. A copy is
        # named for the requirement declaring it and for its original, so
        # each copy either of them names is made again.
        if node.kind == NodeKind.REQUIREMENT:
            entry.before_state["respelled_satisfies"] = self.respell_satisfies(
                lambda resolver: self._successor_for_rename(resolver, old_id, new_id)
            )
            entry.before_state["withdrawn_copies"] = self._remake_changed_copies(
                [node], declaring=node
            )

        # Implements: REQ-d00230-C
        update_anchors_on_rename(self._comment_index, old_id, new_id, self.repo_root)

        # Implements: REQ-p00017-B
        # A journey's cached body embeds its own ID in the header line, and
        # the identifiers it validates in its metadata. Both are references
        # held in the graph to the former identifier, and a journey renders
        # from that cache -- so reconciling only the renamed node would leave
        # every journey citing it naming a requirement that no longer exists.
        cited_by = self._journeys_validating(node)
        self._reconcile_journey_bodies(node, *cited_by)
        # The reconciled journeys are named on the entry because the save
        # path derives which files to rewrite from the mutation log. A
        # journey corrected only in memory is a journey whose file still
        # holds the old identifier, which is the state B forbids.
        if cited_by:
            entry.after_state["journeys_reconciled"] = [j.id for j in cited_by]
        self._record_respellings(entry, respellings)

        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-p00017-B, REQ-p00017-O
    def _plan_citation_respelling(
        self,
        joined: list[GraphNode],
        successor_for: Any,
        designated: str,
        citation_reader: Any | None,
        foreign_citers: tuple[GraphNode, ...],
    ) -> list[Any]:
        """The citations in code and test files a rename respells, each checked.

        *joined* are the nodes a relationship joins to the renamed entity.
        A test citation that binds to no test is joined to nothing, so every
        such test this graph holds is considered too, with *foreign_citers*
        from the other members of a federation.

        Raises:
            CitationRespellingRefused: A citation would not read as intended
                after respelling (REQ-p00017-O). Nothing has changed.
        """
        unbound = [
            test
            for test in (*self.iter_by_kind(NodeKind.TEST), *foreign_citers)
            if test.get_field("binds_to_test") is False
        ]
        if not joined and not unbound:
            return []
        from elspais.utilities.patterns import FederatedIdReader

        reader = (
            citation_reader if citation_reader is not None else FederatedIdReader(self.resolver)
        )
        candidates = [(node, True) for node in joined] + [(node, False) for node in unbound]
        return plan_respellings(candidates, successor_for(reader.own), reader, designated)

    @staticmethod
    def _successor_for_rename(resolver: Any, old_id: str, new_id: str) -> Any:
        """Map a reference to the renamed requirement to its new spelling."""

        def successor(ref: str) -> str | None:
            parsed = resolver.parse(ref)
            if parsed is None or parsed.fqn != old_id:
                return None
            if parsed.assertions:
                return resolver.make_assertion_ref(new_id, list(parsed.assertions))
            return new_id

        return successor

    @staticmethod
    def _successor_for_relabel(resolver: Any, requirement_id: str, labels: dict[str, str]) -> Any:
        """Map a reference to a relabelled *Assertion* to its new spelling."""

        def successor(ref: str) -> str | None:
            parsed = resolver.parse(ref)
            if parsed is None or parsed.fqn != requirement_id:
                return None
            if not any(label in labels for label in parsed.assertions):
                return None
            return resolver.make_assertion_ref(
                requirement_id, [labels.get(label, label) for label in parsed.assertions]
            )

        return successor

    def _record_respellings(self, entry: MutationEntry, respellings: list[Any]) -> None:
        """Apply *respellings* and record them on *entry* for undo and save."""
        if not respellings:
            return
        before, after = apply_respellings(respellings)
        entry.before_state["respelled_citations"] = before
        entry.after_state["respelled_citations"] = after
        self.follow_unbound_citations(after)

    # Implements: REQ-p00017-B
    def follow_unbound_citations(self, records: list[dict] | None) -> None:
        """Bring each unbound citation this graph lists into line with its text.

        A test citation that binds to no test is listed with the references
        it names (REQ-d00274-G). Where a mutation respelled one, the list
        names what the respelled text reads as, which is what a rebuild
        would list. Idempotent, so a member and its federation may both
        apply it.
        """
        for record in records or ():
            file_node = self._index.get(record["file_id"])
            if file_node is None:
                continue
            path = file_node.get_field("relative_path")
            for index, listed in enumerate(self._unbound_citations):
                if listed.path == path and listed.line == record["line"]:
                    self._unbound_citations[index] = replace(
                        listed, targets=tuple(record.get("refs") or ())
                    )

    def _names_requirement(self, target: str, requirement_id: str) -> bool:
        """Whether *target*, as written, names *requirement_id* or one of its assertions."""
        resolver = self._resolver
        if resolver is None:
            return target == requirement_id
        parsed = resolver.parse(resolver.normalize_ref(target))
        return parsed is not None and parsed.fqn == requirement_id

    def _names_assertion(self, target: str, requirement_id: str, label: str) -> bool:
        """Whether *target*, as written, names that *Assertion* of *requirement_id*."""
        resolver = self.resolver
        parsed = resolver.parse(resolver.normalize_ref(target))
        return parsed is not None and parsed.fqn == requirement_id and label in parsed.assertions

    # Implements: REQ-p00017-P
    def _refuse_unresolved_naming(
        self,
        names: Any,
        new_id: str,
        foreign_references: tuple[tuple[ReferenceFault, GraphNode | None], ...] = (),
    ) -> None:
        """Refuse a rename onto an identifier an unresolved reference already names.

        Such a reference designates nothing now. Renaming something to the
        identifier it names would make it designate that thing, which nobody
        chose. Only a reference that failed for want of its target counts:
        one refused for its keyword or its spelling stays refused whatever
        exists.
        """
        waiting = (FaultClass.UNKNOWN_REQUIREMENT, FaultClass.UNKNOWN_ASSERTION)
        held = [(fault, self._index.get(fault.source_id)) for fault in self._unresolved_references]
        found = [
            f"{fault.source_id} ({self._held_at(citer, fault)}) names {fault.target_id}"
            for fault, citer in (*held, *foreign_references)
            if fault.fault_class in waiting and names(fault.target_id)
        ]
        if found:
            raise ValueError(
                f"Cannot rename to {new_id}: these unresolved references name it, and "
                f"the rename would make them designate it: {'; '.join(found)}. Remove or "
                f"correct them first, or choose another identifier."
            )

    @staticmethod
    def _held_at(citer: GraphNode | None, fault: ReferenceFault | None = None) -> str:
        """Where a reference is held: the file and line of its citation.

        The file's CONTAINS edge records where a node's text starts, which
        for a test is its citation comment rather than its function
        definition. A citing requirement is located at its own line.
        """
        if citer is None:
            return "location unknown"
        file_node = citer.file_node()
        path = file_node.get_field("relative_path") if file_node else None
        line = getattr(fault, "line", None) if fault is not None else None
        if line is None:
            for edge in citer.iter_incoming_edges():
                if edge.kind == EdgeKind.CONTAINS:
                    line = edge.metadata.get("start_line")
                    break
        if line is None:
            line = citer.get_field("parse_line")
        if path and line:
            return f"{path}:{line}"
        return path or "location unknown"

    # Implements: REQ-p00017-B
    @staticmethod
    def _journeys_validating(node: GraphNode) -> list[GraphNode]:
        """The journeys whose metadata cites *node* or one of its assertions.

        A VALIDATES edge runs from the requirement to the journey, so the
        journeys are reached by walking out of the cited node -- and out of
        its assertions too, since a journey may name an assertion rather
        than the whole requirement.
        """
        cited: list[GraphNode] = []
        seen: set[int] = set()
        sources = [node, *node.iter_children(edge_kinds={EdgeKind.STRUCTURES})]
        for source in sources:
            for edge in source.iter_edges_by_kind(EdgeKind.VALIDATES):
                journey = edge.target
                if journey.kind == NodeKind.USER_JOURNEY and id(journey) not in seen:
                    seen.add(id(journey))
                    cited.append(journey)
        return cited

    # Implements: REQ-o00062-A
    def update_title(self, node_id: str, new_title: str) -> MutationEntry:
        """Update requirement title. Does not affect hash.

        Args:
            node_id: The node ID to update.
            new_title: The new title. Refused when the render round-trip
                cannot carry it (REQ-o00062-U).

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If node_id is not found.
        """
        self._refuse_retired(node_id)
        _refuse_title_hostile(new_title)
        if node_id not in self._index:
            raise KeyError(f"Node '{node_id}' not found")

        node = self._index[node_id]
        old_title = node.get_label()

        entry = MutationEntry(
            operation="update_title",
            target_id=node_id,
            before_state={
                "title": old_title,
                "journey_bodies": self._journey_bodies_snapshot(node),
            },
            after_state={"title": new_title},
        )

        node.set_label(new_title)
        self._reconcile_journey_bodies(node)
        # Implements: REQ-d00328-H
        # A copy holds its original's title.
        entry.before_state["withdrawn_copies"] = self._remake_changed_copies([node])
        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-o00062-A
    def change_status(self, node_id: str, new_status: str) -> MutationEntry:
        """Change requirement status (e.g., Draft -> Active).

        Args:
            node_id: The node ID to update.
            new_status: The new status value.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If node_id is not found.
        """
        if node_id not in self._index:
            raise KeyError(f"Node '{node_id}' not found")

        node = self._index[node_id]
        old_status = node.get_field("status")

        entry = MutationEntry(
            operation="change_status",
            target_id=node_id,
            before_state={"status": old_status},
            after_state={"status": new_status},
        )

        node.set_field("status", new_status)
        # Implements: REQ-d00328-H
        # A copy holds its original's status.
        entry.before_state["withdrawn_copies"] = self._remake_changed_copies([node])
        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-p00014-E
    def set_stereotype(self, node_id: str, is_template: bool) -> MutationEntry:
        """Set or clear a requirement's ``**Template**`` marker.

        Mirrors the author-declaration path (see ``_add_requirement``): the
        node AND its assertion children are stamped TEMPLATE together, or
        the node is restored to CONCRETE and its assertion children left
        unmarked, so a toggled requirement holds what a parsed one holds.
        INSTANCE nodes are read-only synthetic content and cannot be
        (un)templated.

        Args:
            node_id: The requirement node ID to update.
            is_template: True stamps TEMPLATE; False restores CONCRETE.

        Returns:
            MutationEntry recording the operation (per-assertion prior
            stereotypes are captured in before_state for undo).

        Raises:
            KeyError: If node_id is not found.
            ValueError: If the node is not a requirement, or is an INSTANCE.
        """
        self._refuse_retired(node_id)
        if node_id not in self._index:
            raise KeyError(f"Node '{node_id}' not found")

        node = self._index[node_id]
        if node.kind != NodeKind.REQUIREMENT:
            raise ValueError(f"'{node_id}' is not a requirement")

        old = node.get_field("stereotype")
        if old == Stereotype.INSTANCE:
            raise ValueError(
                f"'{node_id}' is an instance (read-only synthetic content); "
                "it cannot be marked or unmarked as a template"
            )
        new = Stereotype.TEMPLATE if is_template else Stereotype.CONCRETE

        assertion_before: dict[str, str | None] = {}
        for child in node.iter_children():
            if child.kind == NodeKind.ASSERTION:
                assertion_before[child.id] = _stereotype_value(child.get_field("stereotype"))

        entry = MutationEntry(
            operation="set_stereotype",
            target_id=node_id,
            before_state={
                "stereotype": _stereotype_value(old),
                "assertion_stereotypes": assertion_before,
            },
            after_state={"stereotype": new.value},
        )

        # A build stamps the *Assertions* of a template and leaves those of
        # any other requirement unmarked.
        node.set_field("stereotype", new)
        for child in node.iter_children():
            if child.kind == NodeKind.ASSERTION:
                child.set_field("stereotype", new if is_template else None)

        # Implements: REQ-p00014-G, REQ-d00328-G+H
        # Whether a refinement joins the requirement, and whether a
        # Satisfies: may copy it, turn on its marker. Each refinement it
        # takes part in is judged again, then each copy of it, or of a
        # template whose refinements changed, is made again as a build
        # judges it, and each Satisfies: the marker refused is judged again.
        rejudged = self._rejudge_refinements(node)
        entry.after_state["rejudged_refinements"] = rejudged
        originals = [node]
        for record in rejudged:
            cited = self._index.get(record["cited_id"])
            if cited is not None and cited not in originals:
                originals.append(cited)
        entry.before_state["withdrawn_copies"] = self._remake_changed_copies(originals)
        if is_template:
            entry.after_state["resolved_citations"] = self._admit_satisfies(node)

        self._mutation_log.append(entry)
        return entry

    def add_changelog_entry(
        self,
        node_id: str,
        changelog_entry: dict[str, str],
    ) -> MutationEntry:
        """Add a changelog entry to a requirement.

        Creates the changelog list if it doesn't exist.  Prepends the entry
        (newest first).

        Args:
            node_id: The requirement node ID.
            changelog_entry: Dict with keys: date, hash, change_order,
                author_name, author_id, reason.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If node_id is not found.
            ValueError: If node is not a REQUIREMENT.
        """
        if node_id not in self._index:
            raise KeyError(f"Node '{node_id}' not found")

        node = self._index[node_id]
        if node.kind != NodeKind.REQUIREMENT:
            raise ValueError(f"Node '{node_id}' is not a requirement")

        old_changelog = list(node.get_field("changelog") or [])
        new_changelog = [changelog_entry] + old_changelog

        entry = MutationEntry(
            operation="add_changelog_entry",
            target_id=node_id,
            before_state={"changelog": old_changelog},
            after_state={"changelog": new_changelog, "entry": changelog_entry},
        )

        node.set_field("changelog", new_changelog)
        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-o00062-G
    def _undo_add_changelog_entry(self, entry: MutationEntry) -> None:
        """Undo an add_changelog_entry operation."""
        node_id = entry.target_id
        if node_id in self._index:
            self._index[node_id].set_field("changelog", entry.before_state.get("changelog", []))

    # Implements: REQ-o00062-A
    def add_requirement(
        self,
        req_id: str,
        title: str,
        level: str,
        status: str = "Draft",
        parent_id: str | None = None,
        edge_kind: EdgeKind = EdgeKind.IMPLEMENTS,
    ) -> MutationEntry:
        """Add a new requirement node.

        Creates a node with the specified properties and optionally
        links it to a parent. Computes initial hash (empty body = specific hash).

        Args:
            req_id: The requirement ID (e.g., "REQ-p00001").
            title: The requirement title.
            level: The requirement level ("PRD", "OPS", "DEV").
            status: The requirement status (default "Draft").
            parent_id: Optional parent node ID to link to.
            edge_kind: Edge type for parent link (default IMPLEMENTS).

        Returns:
            MutationEntry recording the operation.

        Raises:
            ValueError: If req_id already exists.
            KeyError: If parent_id is specified but not found.
        """
        _refuse_title_hostile(title)
        if req_id in self._index:
            raise ValueError(f"Node '{req_id}' already exists")
        if parent_id and parent_id not in self._index:
            raise KeyError(f"Parent node '{parent_id}' not found")

        # Create the node
        node = GraphNode(
            id=req_id,
            kind=NodeKind.REQUIREMENT,
            label=title,
        )

        # A new requirement has no Assertion, so its hash is the reserved
        # value marking content with nothing to hash (REQ-d00131-P+S).
        empty_hash = "N/A"

        node._content = {
            "level": level,
            "status": status,
            "hash": empty_hash,
        }

        # Add to index
        self._index[req_id] = node

        # Build entry with before/after state
        entry = MutationEntry(
            operation="add_requirement",
            target_id=req_id,
            before_state={},  # Node didn't exist
            after_state={
                "id": req_id,
                "title": title,
                "level": level,
                "status": status,
                "hash": empty_hash,
                "parent_id": parent_id,
            },
        )

        # Link to parent if specified
        if parent_id:
            parent = self._index[parent_id]
            parent.link(node, edge_kind)
        else:
            # No parent - this is a root node
            self._roots.append(node)

        # Implements: REQ-p00014-R, REQ-d00272-A
        # A reference to an *Assertion* of the new requirement now reaches
        # the requirement and misses only the *Assertion*.
        entry.before_state["reclassed_faults"] = self.reclass_faults_naming(req_id)

        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-p00017-D, REQ-p00017-N
    def _retire_requirement(self, node: GraphNode) -> MutationEntry:
        """Give an active requirement the retired-role status, keeping its identifier.

        The status is the one the configuration declares in the retired role.
        Where it declares several or none, the tool cannot tell which status
        the author means, so the deletion is refused and nothing changes.
        """
        from elspais.config.status_roles import StatusRole

        retired = self._status_roles().statuses_with_role(StatusRole.RETIRED)
        if len(retired) != 1:
            declared = ", ".join(retired) if retired else "none"
            raise ValueError(
                f"Cannot delete {node.id}: its status '{node.get_field('status')}' "
                f"is in the active role, so deleting it retires it in place under "
                f"its identifier, and the configuration declares "
                f"{len(retired)} statuses in the retired role ({declared}), so the "
                f"retired status is not known. Nothing was changed. Change its "
                f"status to the retired status you mean"
                + (
                    "."
                    if retired
                    else ", after declaring one under [rules.format.status_roles] retired."
                )
            )

        file_node = node.file_node()
        old_status = node.get_field("status")
        entry = MutationEntry(
            operation="delete_requirement",
            target_id=node.id,
            before_state={
                "id": node.id,
                "status": old_status,
                "disposition": "retired",
                "source_file_id": file_node.id if file_node else None,
            },
            after_state={"status": retired[0]},
        )
        node.set_field("status", retired[0])
        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-o00062-V, REQ-p00017-D
    def delete_requirement(self, node_id: str) -> MutationEntry:
        """Delete a requirement.

        A requirement in the active role is retired in place: it keeps its
        identifier and takes the retired-role status. A requirement in any
        other role that is not retired is removed as follows.

        Removes the node from the index, moves it to _deleted_nodes for
        delta tracking, removes all edges to/from this node, and marks
        children as orphans.

        Args:
            node_id: The requirement ID to delete.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If node_id is not found.
        """
        self._refuse_retired(node_id)
        if node_id not in self._index:
            raise KeyError(f"Node '{node_id}' not found")

        node = self._index[node_id]
        if node.kind != NodeKind.REQUIREMENT:
            raise ValueError(f"Node '{node_id}' is not a requirement")
        from elspais.config.status_roles import StatusRole

        if self._status_role(node) is StatusRole.ACTIVE:
            return self._retire_requirement(node)
        was_root = node in self._roots

        # Record state before deletion. The FILE node's id is recorded
        # alongside its path: a path alone does not say which repository
        # holds the file, so a replay that rebuilt the id from the path
        # could name a different repository's file of the same name.
        _fn = node.file_node()
        source_path = _fn.get_field("relative_path") if _fn else None
        source_file_id = _fn.id if _fn else None
        entry = MutationEntry(
            operation="delete_requirement",
            target_id=node_id,
            before_state={
                "id": node_id,
                "title": node.get_label(),
                "level": node.get_field("level"),
                "status": node.get_field("status"),
                "hash": node.get_field("hash"),
                "was_root": was_root,
                "parent_ids": [p.id for p in node.iter_parents()],
                "child_ids": [c.id for c in node.iter_children()],
                "source_path": source_path,
                "source_file_id": source_file_id,
                # Implements: REQ-o00062-P
                # Full edge capture so undo reattaches the requirement rather
                # than restoring an orphan that renders into no file.
                "parent_edges": [
                    (e.source.id, e.kind.value, dict(e.metadata), list(e.assertion_targets or []))
                    for e in node.iter_incoming_edges()
                ],
                "child_edges": [
                    (e.target.id, e.kind.value, dict(e.metadata), list(e.assertion_targets or []))
                    for e in node.iter_outgoing_edges()
                ],
                "assertion_child_ids": [
                    c.id for c in node.iter_children() if c.kind == NodeKind.ASSERTION
                ],
            },
            after_state={},  # Node deleted
        )

        # Remove from index
        self._index.pop(node_id)

        # Retire broken references sourced from the deleted node — a node
        # that no longer exists has no references to report as broken.
        # Recorded for undo restoration. Implements: REQ-d00132-G
        purged_broken = [br for br in self._unresolved_references if br.source_id == node_id]
        if purged_broken:
            self._unresolved_references = [
                br for br in self._unresolved_references if br.source_id != node_id
            ]
            entry.before_state["purged_broken_refs"] = [asdict(br) for br in purged_broken]

        # Move to deleted_nodes for delta tracking
        self._deleted_nodes.append(node)

        # Remove from roots if present
        if was_root:
            self._roots = [r for r in self._roots if r.id != node_id]

        # Remove from orphaned_ids if present
        self._orphaned_ids.discard(node_id)

        # Implements: REQ-p00017-H, REQ-p00014-B
        # The copies a Satisfies: made of the requirement, or of one of its
        # *Assertions*, leave with it, as a build of the saved text makes
        # none. Withdrawn before any edge is cut, while the copies can still
        # be found through their originals.
        structured = [
            c for c in node.iter_children(edge_kinds={EdgeKind.STRUCTURES}) if c.id in self._index
        ]
        removed = [node, *[c for c in structured if c.kind == NodeKind.ASSERTION]]
        removed_ids = frozenset(r.id for r in removed)
        withdrawn_copies = self._withdraw_copies_of(
            removed, failing=removed_ids, excluded=removed_ids
        )
        for edge in list(node.iter_outgoing_edges()):
            if edge.kind == EdgeKind.SATISFIES and self._index.get(edge.target.id) is edge.target:
                withdrawn_copies.append(
                    {"satisfies_copy": True, "copy_id": edge.target.id, "source_id": None}
                    | self._withdraw_copy(edge.target, None)
                )
        entry.before_state["withdrawn_copies"] = withdrawn_copies

        # Disconnect from parents
        for parent in list(node.iter_parents()):
            parent.unlink(node)

        # Implements: REQ-p00017-H
        # Each citation of the requirement or of one of its *Assertions* now
        # names nothing, so it is reported as a build reports it.
        entry.before_state["withdrawn_citations"] = self._withdraw_citations_of_removed(
            node, structured
        )

        # Everything the requirement structures goes with it: a build of the
        # saved text holds none of it. Other children become orphans.
        structured_ids = {c.id for c in structured}
        orphaned_children: list[str] = []
        for child in list(node.iter_children()):
            if child.id in structured_ids:
                # Sever the edge so undo can replay the captured child_edges
                # without duplicating it.
                if child.id in self._index:
                    self._index.pop(child.id)
                    self._deleted_nodes.append(child)
                node.unlink(child)
            else:
                node.unlink(child)
                self._orphaned_ids.add(child.id)
                orphaned_children.append(child.id)
        entry.before_state["orphaned_child_ids"] = orphaned_children
        entry.before_state["structured_child_ids"] = [c.id for c in structured]

        # Implements: REQ-p00014-R, REQ-d00272-A
        # A reference to one of its *Assertions* now names a requirement
        # nothing holds, which is as far as reading it reaches.
        entry.before_state["reclassed_faults"] = self.reclass_faults_naming(node_id)

        self._mutation_log.append(entry)
        return entry

    # ─────────────────────────────────────────────────────────────────────────
    # Assertion Mutation API
    # ─────────────────────────────────────────────────────────────────────────

    # Implements: REQ-p00017-B
    def _relabel_assertion(self, node: GraphNode, parent: GraphNode, new_label: str) -> None:
        """Move *node* to *new_label* and carry every reference the graph can write.

        The index, the node's identifier and label, the citations held on
        the owning requirement's edges, and the comment anchors all follow.
        A journey's cached body is reconciled by the caller once the whole
        mutation is applied.
        """
        old_label = node.get_field("label", "")
        new_id = self.make_assertion_id(parent.id, new_label)
        self._index.pop(node.id)
        node.set_id(new_id)
        node.set_field("label", new_label)
        self._index[new_id] = node
        _relabel_citations(parent, old_label, new_label)
        update_anchors_on_rename(
            self._comment_index,
            f"{parent.id}#{old_label}",
            f"{parent.id}#{new_label}",
            self.repo_root,
        )

    def _status_roles(self) -> Any:
        """The status roles this repository's configuration declares.

        A graph holding no configuration document reads the schema's default
        roles, which are the first layer of every configuration.
        """
        from elspais.config import get_status_roles
        from elspais.graph.held_config import config_from_nodes, iter_config_nodes

        documents = iter_config_nodes(self)
        return get_status_roles(config_from_nodes(documents) if documents else {})

    def _status_role(self, requirement: GraphNode) -> Any:
        """The status role of *requirement* under this repository's configuration."""
        return self._status_roles().role_of(requirement.get_field("status"))

    # Implements: REQ-p00017-E
    def _refuse_retired(self, node_id: str) -> None:
        """Refuse a change to the content or identifier of a retired requirement.

        *node_id* names the requirement, or a node a requirement renders: an
        *Assertion* or a section. Any other node is not a requirement's
        content and passes.
        """
        from elspais.config.status_roles import StatusRole

        node = self._index.get(node_id)
        if node is None:
            return
        if node.kind in (NodeKind.ASSERTION, NodeKind.REMAINDER):
            owners = [
                p
                for p in node.iter_parents(edge_kinds={EdgeKind.STRUCTURES})
                if p.kind == NodeKind.REQUIREMENT
            ]
            if not owners:
                return
            node = owners[0]
        if node.kind != NodeKind.REQUIREMENT:
            return
        if self._status_role(node) is StatusRole.RETIRED:
            raise RetiredRequirementError(
                f"{node.id} has status '{node.get_field('status')}', which is in "
                f"the retired role, so it is read-only. To change it, first "
                f"change its status to one outside the retired role."
            )

    def _recompute_requirement_hash(self, req_node: GraphNode) -> str:
        """Recompute and store the hash for a requirement node.

        Delegates to the canonical ``compute_hash_for_node``. Falls back to
        ``"N/A"`` when no hashable content exists (matches existing
        render-side convention for empty requirements).

        Returns:
            The new hash value.
        """
        from elspais.graph.render import compute_hash_for_node

        new_hash = compute_hash_for_node(req_node) or "N/A"
        req_node.set_field("hash", new_hash)
        return new_hash

    # Implements: REQ-d00230-C
    def rename_assertion(
        self,
        old_id: str,
        new_label: str,
        *,
        citation_reader: Any | None = None,
        foreign_citers: tuple[GraphNode, ...] = (),
        foreign_references: tuple[tuple[ReferenceFault, GraphNode | None], ...] = (),
    ) -> MutationEntry:
        """Rename assertion label (e.g., REQ-p00001-A -> REQ-p00001-D).

        Updates the assertion node ID, edges with assertion_targets,
        and recomputes the parent requirement hash.

        Args:
            old_id: Current assertion ID (e.g., "REQ-p00001-A").
            new_label: New assertion label (e.g., "D").

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If old_id is not found.
            ValueError: If the node is not an assertion or new_id exists.
        """
        self._refuse_retired(old_id)
        if old_id not in self._index:
            raise KeyError(f"Assertion '{old_id}' not found")

        node = self._index[old_id]
        if node.kind != NodeKind.ASSERTION:
            raise ValueError(f"Node '{old_id}' is not an assertion")

        # Get parent requirement
        parents = [p for p in node.iter_parents() if p.kind == NodeKind.REQUIREMENT]
        if not parents:
            raise ValueError(f"Assertion '{old_id}' has no parent requirement")
        parent = parents[0]

        # Compute new ID
        old_label = node.get_field("label", "")
        new_id = self.make_assertion_id(parent.id, new_label)

        if new_id in self._index:
            raise ValueError(f"Assertion '{new_id}' already exists")

        self._refuse_unresolved_naming(
            lambda target: self._names_assertion(target, parent.id, new_label),
            new_id,
            foreign_references,
        )
        respellings = self._plan_citation_respelling(
            citers_of([(parent, {old_label}), (node, None)]),
            lambda resolver: self._successor_for_relabel(
                resolver, parent.id, {old_label: new_label}
            ),
            old_id,
            citation_reader,
            foreign_citers,
        )

        # Record before state
        old_hash = parent.get_field("hash")
        entry = MutationEntry(
            operation="rename_assertion",
            target_id=old_id,
            before_state={
                "id": old_id,
                "label": old_label,
                "parent_id": parent.id,
                "parent_hash": old_hash,
            },
            after_state={
                "id": new_id,
                "label": new_label,
            },
            affects_hash=True,
        )

        self._relabel_assertion(node, parent, new_label)
        self._recompute_requirement_hash(parent)

        # Implements: REQ-p00017-B, REQ-d00328-H
        # Each Satisfies: naming the *Assertion* is respelled, and each copy
        # of its requirement is made again under the new label.
        entry.before_state["respelled_satisfies"] = self.respell_satisfies(
            lambda resolver: self._successor_for_relabel(
                resolver, parent.id, {old_label: new_label}
            )
        )
        entry.before_state["withdrawn_copies"] = self._remake_changed_copies([parent])

        # Implements: REQ-p00017-B
        # A journey naming this assertion holds the old label in its cached
        # body, which is what it renders from. B covers an *Assertion*'s
        # identifier as squarely as a requirement's, so the citing journeys
        # are reconciled and named on the entry for the save path to find.
        cited_by = self._journeys_validating(parent)
        if cited_by:
            self._reconcile_journey_bodies(*cited_by)
            entry.after_state["journeys_reconciled"] = [j.id for j in cited_by]
        self._record_respellings(entry, respellings)

        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-o00062-B
    def update_assertion(self, assertion_id: str, new_text: str) -> MutationEntry:
        """Update assertion text.

        Recomputes the parent requirement hash.

        Args:
            assertion_id: The assertion ID to update.
            new_text: The new assertion text.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If assertion_id is not found.
            ValueError: If the node is not an assertion.
        """
        self._refuse_retired(assertion_id)
        _refuse_render_hostile(new_text, "Assertion text")
        if assertion_id not in self._index:
            raise KeyError(f"Assertion '{assertion_id}' not found")

        node = self._index[assertion_id]
        if node.kind != NodeKind.ASSERTION:
            raise ValueError(f"Node '{assertion_id}' is not an assertion")

        # Get parent requirement
        parents = [p for p in node.iter_parents() if p.kind == NodeKind.REQUIREMENT]
        if not parents:
            raise ValueError(f"Assertion '{assertion_id}' has no parent requirement")
        parent = parents[0]

        old_text = node.get_label()
        old_hash = parent.get_field("hash")

        entry = MutationEntry(
            operation="update_assertion",
            target_id=assertion_id,
            before_state={
                "text": old_text,
                "parent_id": parent.id,
                "parent_hash": old_hash,
            },
            after_state={
                "text": new_text,
            },
            affects_hash=True,
        )

        # Update assertion text. Reading the directive here is what lets an
        # *Assertion* be retired -- or brought back -- through a mutation
        # rather than only through a file (REQ-p00002-E).
        was_retired = assertion_is_retired(node)
        node.set_label(apply_directive(node, new_text))

        # Recompute parent hash
        self._recompute_requirement_hash(parent)
        _mirror_onto_instances(node, parent)

        # Implements: REQ-p00017-H
        # Its citations change with it, as a build of the new text would.
        if assertion_is_retired(node) and not was_retired:
            entry.after_state["severed_citations"] = self._sever_citations(node, parent)
        elif was_retired and not assertion_is_retired(node):
            entry.after_state["resolved_citations"] = self._resolve_citations(node, parent)

        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-o00062-S, REQ-p00017-I
    def _next_assertion_label(self, parent: GraphNode) -> str:
        """The label following ``parent``'s last assertion in its series.

        Returns the first label in the series when the requirement has no
        assertions yet. Raises ValueError when the series is exhausted --
        a requirement that has run out of labels is one to split, not one
        to label outside its own alphabet (REQ-o00062-S).
        """
        resolver = self.resolver

        highest = -1
        for child in parent.iter_children(edge_kinds={EdgeKind.STRUCTURES}):
            if child.kind != NodeKind.ASSERTION:
                continue
            try:
                highest = max(
                    highest, resolver.parse_assertion_label_index(child.get_field("label", ""))
                )
            except ValueError:
                # A label outside the series is reported by the parser
                # (REQ-d00268-A); it must not decide where the next one lands.
                continue
        try:
            return resolver.format_assertion_label(highest + 1)
        except ValueError as exc:
            raise ValueError(
                f"Requirement '{parent.id}' has no assertion label left "
                f"in the configured series; split the requirement ({exc})"
            ) from exc

    @staticmethod
    # Implements: REQ-o00062-R
    def _order_after_assertions(parent: GraphNode, new_edge: Any) -> float:
        """A render_order placing ``new_edge`` after the last assertion.

        Falls between the last assertion and whatever follows it, so a
        trailing Rationale stays trailing. With no assertions yet, sits
        after the requirement's first child -- the preamble -- so the block
        opens ahead of the closing prose rather than beyond it.
        """
        last_assertion = None
        following = None
        for edge in parent.iter_outgoing_edges():
            if edge.kind != EdgeKind.STRUCTURES or edge is new_edge:
                continue
            order = edge.metadata.get("render_order", 0.0)
            if edge.target.kind == NodeKind.ASSERTION:
                if last_assertion is None or order > last_assertion:
                    last_assertion = order
        if last_assertion is None:
            # No assertions yet: land just past the first child.
            orders = sorted(
                e.metadata.get("render_order", 0.0)
                for e in parent.iter_outgoing_edges()
                if e.kind == EdgeKind.STRUCTURES and e is not new_edge
            )
            if not orders:
                return 0.0
            last_assertion = orders[0]
        for edge in parent.iter_outgoing_edges():
            if edge.kind != EdgeKind.STRUCTURES or edge is new_edge:
                continue
            order = edge.metadata.get("render_order", 0.0)
            if order > last_assertion and (following is None or order < following):
                following = order
        if following is None:
            return last_assertion + 1.0
        return (last_assertion + following) / 2.0

    # Implements: REQ-o00062-R
    def add_assertion(self, req_id: str, text: str) -> MutationEntry:
        """Add an assertion to a requirement, after its existing assertions.

        The label is not the caller's to choose (REQ-o00062-R): it follows
        the last existing assertion's label in the configured series, so the
        label order and the rendered order cannot disagree. The assigned
        label is reported on the returned entry.

        Args:
            req_id: The parent requirement ID.
            text: The assertion text.

        Returns:
            MutationEntry recording the operation. ``after_state["label"]``
            carries the label that was assigned.

        Raises:
            KeyError: If req_id is not found.
            ValueError: If req_id is not a requirement, or the label series
                is exhausted (REQ-o00062-S).
        """
        self._refuse_retired(req_id)
        _refuse_render_hostile(text, "Assertion text")
        if req_id not in self._index:
            raise KeyError(f"Requirement '{req_id}' not found")

        parent = self._index[req_id]
        if parent.kind != NodeKind.REQUIREMENT:
            raise ValueError(f"Node '{req_id}' is not a requirement")

        label = self._next_assertion_label(parent)
        assertion_id = self.make_assertion_id(req_id, label)
        if assertion_id in self._index:
            raise ValueError(f"Assertion '{assertion_id}' already exists")

        old_hash = parent.get_field("hash")

        # Create assertion node. Text arriving through a mutation is read for
        # a directive exactly as text arriving from a file is (REQ-p00002-E),
        # so an *Assertion* added already retired never enters a denominator.
        assertion_text = canonical_assertion_text(text)
        assertion_node = GraphNode(
            id=assertion_id,
            kind=NodeKind.ASSERTION,
            label=assertion_text,
        )
        assertion_node._content = {"label": label, **directive_fields(assertion_text)}
        # A build stamps every *Assertion* of a template as the template.
        if parent.get_field("stereotype") == Stereotype.TEMPLATE:
            assertion_node.set_field("stereotype", Stereotype.TEMPLATE)

        # Add to index and link to parent
        self._index[assertion_id] = assertion_node
        edge = parent.link(assertion_node, EdgeKind.STRUCTURES)

        # Sit after the last existing assertion, not the last child: a
        # requirement usually ends in prose, and an assertion rendered past
        # it opens a second Assertions block that the parser cannot read
        # back (REQ-o00062-R).
        edge.metadata = {"render_order": self._order_after_assertions(parent, edge)}

        # Recompute parent hash
        new_hash = self._recompute_requirement_hash(parent)

        entry = MutationEntry(
            operation="add_assertion",
            target_id=assertion_id,
            before_state={
                "parent_id": req_id,
                "parent_hash": old_hash,
            },
            after_state={
                "id": assertion_id,
                "label": label,
                "text": text,
                "parent_hash": new_hash,
            },
            affects_hash=True,
        )

        # Implements: REQ-p00017-H, REQ-d00328-H
        # A reference naming the new label reaches it, as a build of the
        # saved text binds it, and each copy of the requirement is made
        # again with it.
        entry.after_state["resolved_citations"] = self._resolve_citations(assertion_node, parent)

        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-o00062-B, REQ-p00017-A, REQ-p00017-E, REQ-p00017-K, REQ-p00017-L
    def delete_assertion(
        self,
        assertion_id: str,
        foreign_references: tuple[tuple[ReferenceFault, GraphNode | None], ...] = (),
        *,
        citation_reader: Any | None = None,
        foreign_citers: tuple[GraphNode, ...] = (),
    ) -> MutationEntry:
        """Delete an *Assertion* in the way its requirement's status role decides.

        - Active role: the *Assertion* is retired in place. Its text becomes
          the RETIRED directive and its label stays in the requirement, which
          keeps the label allocated after a save. Each citation of it keeps
          its text and is reported as unresolved.
        - Provisional or aspirational role: the *Assertion* is removed and
          each later *Assertion* takes the label before its own. Every
          reference the graph carries follows its *Assertion*. The deletion
          is refused where a reference would designate something else.
        - Retired role: the requirement is read-only, so this is refused.

        Args:
            assertion_id: The assertion ID to delete.
            foreign_references: The unresolved references other members of
                a federation hold, each with the node that holds it. A
                federation passes them because a reference this graph
                refused to wire stays with the member that wrote it.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If assertion_id is not found.
            ValueError: If the node is not an assertion, is already retired,
                belongs to a retired requirement, or its removal would
                repoint a reference.
        """
        from elspais.config.status_roles import StatusRole

        if assertion_id not in self._index:
            raise KeyError(f"Assertion '{assertion_id}' not found")

        node = self._index[assertion_id]
        if node.kind != NodeKind.ASSERTION:
            raise ValueError(f"Node '{assertion_id}' is not an assertion")

        parents = [p for p in node.iter_parents() if p.kind == NodeKind.REQUIREMENT]
        if not parents:
            raise ValueError(f"Assertion '{assertion_id}' has no parent requirement")
        parent = parents[0]
        self._refuse_retired(parent.id)

        if self._status_role(parent) is StatusRole.ACTIVE:
            return self._retire_assertion(node, parent)
        return self._remove_and_compact_assertion(
            node, parent, foreign_references, citation_reader, foreign_citers
        )

    # Implements: REQ-p00017-K
    def _retire_assertion(self, node: GraphNode, parent: GraphNode) -> MutationEntry:
        """Give *node* the RETIRED directive under its own label."""
        if assertion_is_retired(node):
            raise ValueError(f"Assertion '{node.id}' is already retired")

        old_text = node.get_label()
        old_hash = parent.get_field("hash")

        node.set_label(apply_directive(node, RETIRED_ASSERTION_TEXT))
        new_hash = self._recompute_requirement_hash(parent)
        _mirror_onto_instances(node, parent)
        severed = self._sever_citations(node, parent)

        entry = MutationEntry(
            operation="delete_assertion",
            target_id=node.id,
            before_state={
                "id": node.id,
                "label": node.get_field("label", ""),
                "text": old_text,
                "parent_id": parent.id,
                "parent_hash": old_hash,
                "disposition": "retired",
            },
            after_state={
                "id": node.id,
                "text": node.get_label(),
                "parent_hash": new_hash,
                "severed_citations": severed,
            },
            affects_hash=True,
        )
        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-p00017-H
    def _sever_citations(self, node: GraphNode, parent: GraphNode) -> list[dict[str, Any]]:
        """Report every citation of the newly retired *node* as unresolved.

        A build binds nothing to a retired *Assertion* and reports each
        citation of it, so retiring one in memory leaves the same state. A
        citation naming other labels too keeps them. A citation another
        member of a federation holds is severed here and reported by the
        federation, because that member's graph holds its unresolved
        references. Returns one record per citation, which undo reads.
        """
        label = node.get_field("label", "")
        severed: list[dict[str, Any]] = []
        for edge in list(parent.iter_outgoing_edges()):
            if (
                edge.kind not in _ASSERTION_CITATION_EDGE_KINDS
                or label not in edge.assertion_targets
            ):
                continue
            citer = edge.target
            record: dict[str, Any] = {
                "source_id": citer.id,
                "label": label,
                "edge_kind": edge.kind.value,
                "metadata": dict(edge.metadata),
                "assertion_targets": list(edge.assertion_targets),
            }
            if len(edge.assertion_targets) == 1:
                parent.remove_edge(edge)
            else:
                edge.assertion_targets.remove(label)
            if self._index.get(citer.id) is citer:
                fault = ReferenceFault(
                    source_id=citer.id,
                    target_id=node.id,
                    edge_kind=edge.kind.value,
                    fault_class=self._resolution_class(node.id),
                )
                record.update(self._withdraw_citation(citer, fault))
            severed.append(record)
        severed.extend(self._withdraw_unbound_citations({node.id}))
        severed.extend(self._withdraw_satisfies_copies(node))
        return severed

    # Implements: REQ-p00017-H, REQ-p00014-G
    def _withdraw_satisfies_copies(self, node: GraphNode) -> list[dict[str, Any]]:
        """Remake each copy that holds a copy of the retired *node*.

        A build makes no copy for a ``Satisfies:`` naming a retired
        *Assertion* and reports it. A copy made as part of a larger subtree
        keeps it, carrying the retired text.
        """
        return self._withdraw_copies_of([node], failing=frozenset({node.id}))

    # Implements: REQ-p00014-G, REQ-d00328-H
    def _rejudge_refinements(self, node: GraphNode) -> list[dict[str, Any]]:
        """Judge again each refinement the requirement *node* takes part in.

        The validation matrix admits a refinement by the markers of the
        requirements it joins, so a change to *node*'s marker can refuse a
        refinement it admitted, or admit one it refused. A refused one is
        cut and reported under the refusal; an admitted one is bound, as a
        build binds it. A refusal another member holds is reported by the
        federation, which holds that member. Returns one record per
        change, naming the requirement cited, which undo reads.
        """
        records: list[dict[str, Any]] = []
        edges = [
            *(e for e in node.iter_outgoing_edges() if e.kind == EdgeKind.REFINES),
            *(e for e in node.iter_incoming_edges() if e.kind == EdgeKind.REFINES),
        ]
        for edge in edges:
            cited, citer = edge.source, edge.target
            targets = (
                [
                    child
                    for child in cited.iter_children(edge_kinds={EdgeKind.STRUCTURES})
                    if child.kind == NodeKind.ASSERTION
                    and child.get_field("label") in edge.assertion_targets
                ]
                if edge.assertion_targets
                else [cited]
            )
            refused = [
                fault
                for target in targets
                if (
                    fault := stereotype_matrix_fault(
                        citer, target, citer.id, target.id, EdgeKind.REFINES
                    )
                )
                is not None
            ]
            if not refused:
                continue
            record: dict[str, Any] = {
                "refinement_cut": True,
                "edge": _edge_record(edge),
                "source_id": citer.id,
                "cited_id": cited.id,
            }
            cited.remove_edge(edge)
            if self._index.get(citer.id) is citer:
                record["faults"] = [self._withdraw_citation(citer, f) for f in refused]
            else:
                record["refused"] = [_fault_record(f) for f in refused]
            records.append(record)
        for fault in list(self._unresolved_references):
            citer = self._index.get(fault.source_id)
            target = self._refinement_admitted(fault, node, self._index.get)
            if citer is not None and target is not None:
                records.append(self._bind_refinement(citer, target, fault))
        return records

    # Implements: REQ-p00014-G
    def _refinement_admitted(
        self, fault: ReferenceFault, node: GraphNode, find: Any, resolver: Any = None
    ) -> GraphNode | None:
        """The node a refused ``Refines:`` *fault* names, where the matrix now admits it.

        Only a refinement joining *node*, whose marker changed, is judged
        again. *resolver* reads the target in the grammar of the repository
        owning it and *find* returns the node it names.
        """
        if (
            fault.edge_kind != EdgeKind.REFINES.value
            or fault.fault_class is not FaultClass.FORBIDDEN
        ):
            return None
        resolver = resolver if resolver is not None else self.resolver
        parsed = resolver.parse(fault.target_id)
        target = find(resolver.render_canonical(parsed)) if parsed is not None else None
        citer = find(fault.source_id)
        if target is None or citer is None or assertion_is_retired(target):
            return None
        if citer is not node and owning_requirement(target) is not node:
            return None
        if stereotype_matrix_fault(citer, target, citer.id, fault.target_id, EdgeKind.REFINES):
            return None
        return target

    def _bind_refinement(
        self, citer: GraphNode, target: GraphNode, fault: ReferenceFault
    ) -> dict[str, Any]:
        """Bind the refused refinement *fault* the matrix now admits."""
        record = self._bind_citation(citer, target, fault)
        record["refinement_bound"] = True
        record["cited_id"] = (owning_requirement(target) or target).id
        return record

    # Implements: REQ-o00062-G
    def _restore_refinements(self, records: list[dict[str, Any]]) -> None:
        """Undo ``_rejudge_refinements`` for what this graph holds.

        A refinement joining a node another member holds is joined again by
        the federation, which can find that node.
        """
        for record in reversed(records):
            if "member" in record or "refused" in record:
                continue
            citer = self._index.get(record["source_id"])
            if citer is None:
                continue
            if record.get("refinement_bound"):
                target = self._index.get(record["target_id"])
                if target is not None:
                    self._unbind_citation(citer, target, record)
                continue
            for change in reversed(record.get("faults", [])):
                self._restore_citation(citer, change)
            source_id, target_id, kind, metadata, targets = record["edge"]
            source, target = self._index.get(source_id), self._index.get(target_id)
            if source is not None and target is not None:
                TraceGraph._restore_edge_attrs(
                    source.link(target, EdgeKind(kind), list(targets)), metadata, targets
                )

    # Implements: REQ-d00328-H
    def _remake_changed_copies(
        self, originals: list[GraphNode], declaring: GraphNode | None = None
    ) -> list[dict[str, Any]]:
        """Remake the copies a change to *originals*, or to *declaring*, changes.

        A copy holds what its original holds, under an identifier composed
        from the declaring requirement's and the original's, so a change to
        either changes the copy a build of the saved text makes. Returns the
        records undo reads.
        """
        records = self._withdraw_copies_of(originals, failing=frozenset())
        if declaring is not None and any(
            e.kind == EdgeKind.SATISFIES and self._index.get(e.target.id) is e.target
            for e in declaring.iter_outgoing_edges()
        ):
            records.append(self._remake_copies(declaring, frozenset(), frozenset()))
        return records

    # Implements: REQ-o00062-G
    def _restore_changed_copies(self, entry: MutationEntry) -> None:
        """Undo the copies, and the ``Satisfies:`` text, a mutation changed here.

        Runs once the mutated node is back as it was, so a copy restored
        says what its original says again. A record made after a rename
        names the renamed nodes as the rename left them, so it is read
        through their former identifiers.
        """
        renamed = _ids_before(entry)

        def find(node_id: str) -> GraphNode | None:
            return self._index.get(renamed.get(node_id, node_id))

        for record in reversed(entry.before_state.get("withdrawn_copies", [])):
            if "member_ids" in record and "member" not in record:
                self._restore_copy(record, find)
        self.restore_satisfies(
            [r for r in entry.before_state.get("respelled_satisfies", []) if "member" not in r]
        )

    # Implements: REQ-p00017-B, REQ-p00014-U
    def respell_satisfies(self, successor_for: Any, grammar: Any = None) -> list[dict[str, Any]]:
        """Respell each ``Satisfies:`` reference this graph holds that a rename names.

        A requirement renders its ``Satisfies:`` list from the references it
        declared rather than from edges, so a rename reaches that text only
        by respelling them. *successor_for* takes a grammar and returns the
        map from a reference, in the spelling that grammar normalizes it to,
        to its new spelling, or to None where it names nothing renamed. The
        grammar is the one *grammar* returns -- that of the repository owning
        the renamed identifier -- or this graph's own, and it is asked for
        only where a requirement declares a ``Satisfies:``. Returns one record
        per requirement changed, which undo and the save read.
        """
        declaring = [
            node
            for node in self.iter_by_kind(NodeKind.REQUIREMENT)
            if node.get_field("stereotype") != Stereotype.INSTANCE
            and node.get_field("satisfies_refs")
        ]
        if not declaring:
            return []
        resolver = grammar() if grammar is not None else self.resolver
        successor = successor_for(resolver)
        records: list[dict[str, Any]] = []
        for node in declaring:
            declared = list(node.get_field("satisfies_refs") or [])
            respelled = [successor(resolver.normalize_ref(ref)) or ref for ref in declared]
            if respelled != declared:
                node.set_field("satisfies_refs", respelled)
                records.append({"node_id": node.id, "before": declared, "after": respelled})
        return records

    # Implements: REQ-o00062-G
    def restore_satisfies(self, records: list[dict[str, Any]]) -> None:
        """Undo ``respell_satisfies`` for the *records* this graph holds."""
        for record in reversed(records):
            node = self._index.get(record["node_id"])
            if node is not None:
                node.set_field("satisfies_refs", list(record["before"]))

    # Implements: REQ-p00014-G, REQ-d00328-B+H
    def _admit_satisfies(self, node: GraphNode) -> list[dict[str, Any]]:
        """Copy what each ``Satisfies:`` refused for *node*'s marker now names.

        *node* has just been marked **Template**, so a reference to it, or to
        one of its *Assertions*, that the validation matrix refused is judged
        again and copied as a build copies it. Each copy already holding
        *node* is then remade, as the bringing back of an *Assertion*
        remakes them. Returns one record per change, which undo reads.
        """
        resolved: list[dict[str, Any]] = []
        project_name = self._project_name()
        for fault in list(self._unresolved_references):
            citer = self._index.get(fault.source_id)
            original = self._satisfies_original(fault, node)
            if citer is not None and original is not None:
                resolved.append(
                    self._make_satisfies_copy(
                        citer, original, fault, lambda _o: (project_name, True)
                    )
                )
        resolved.extend(self._withdraw_copies_of([node], failing=frozenset()))
        return resolved

    # Implements: REQ-p00014-G, REQ-d00328-B+H
    def _satisfies_original(self, fault: ReferenceFault, node: GraphNode) -> GraphNode | None:
        """The original a ``Satisfies:`` *fault* names that a build now copies, if one.

        *node* has just changed: an *Assertion* brought back, which a
        reference naming it as unknown now reaches, or a requirement marked
        **Template**, which a reference to it or to one of its *Assertions*
        the validation matrix refused may now reach.
        """
        if fault.edge_kind != EdgeKind.SATISFIES.value:
            return None
        if self._fault_names_assertion(fault, node, EdgeKind.SATISFIES):
            return node
        if fault.fault_class is not FaultClass.FORBIDDEN:
            return None
        parsed = self.resolver.parse(fault.target_id)
        if parsed is None:
            return None
        target = self._index.get(self.resolver.render_canonical(parsed))
        if target is None or owning_requirement(target) is not node:
            return None
        if satisfies_target_fault(target, fault.source_id, fault.target_id) is not None:
            return None
        return target

    # Implements: REQ-p00014-R, REQ-d00272-A+S
    def reclass_faults_naming(
        self,
        requirement_id: str,
        resolver: Any = None,
        classify: Any = None,
        holds: Any = None,
    ) -> list[dict[str, Any]]:
        """Re-ask the class of each held reference that *requirement_id* decides.

        Whether the requirement exists decides how far reading a reference
        to one of its *Assertions* reached, whichever keyword introduced it,
        so a mutation adding or removing the requirement changes that class.
        A reference the validation matrix refused reached the requirement it
        names, so once nothing holds that requirement, reading it reaches
        only as far as a missing requirement. *resolver* reads the reference
        in the grammar of the repository owning the requirement, this
        graph's own unless a federation says otherwise; *classify* gives the
        class reading reached, this graph's resolution class unless a
        federation says otherwise; *holds* says whether that repository
        holds the requirement. Returns one record per changed reference,
        which undo reads.
        """
        resolver = resolver if resolver is not None else self.resolver
        if holds is None:

            def holds(node_id: str) -> bool:
                return self._index.get(node_id) is not None

        waiting = (FaultClass.UNKNOWN_REQUIREMENT, FaultClass.UNKNOWN_ASSERTION)
        refused_and_gone = not holds(requirement_id)
        changed: list[dict[str, Any]] = []
        for i, fault in enumerate(self._unresolved_references):
            refused = fault.fault_class is FaultClass.FORBIDDEN
            if fault.fault_class not in waiting and not (refused and refused_and_gone):
                continue
            parsed = resolver.parse(resolver.normalize_ref(fault.target_id))
            if parsed is None or parsed.fqn != requirement_id:
                continue
            if not parsed.assertions and not refused:
                continue
            # A refusal's explanation described the requirement it reached.
            unread = replace(fault, diagnostic="") if refused else fault
            if classify is not None:
                reached = classify(unread)
            else:
                reached = replace(unread, fault_class=self._resolution_class(fault.target_id))
            if reached == fault:
                continue
            self._unresolved_references[i] = reached
            changed.append({"before": _fault_record(fault), "after": _fault_record(reached)})
        return changed

    # Implements: REQ-o00062-G
    def restore_reclassed_faults(self, records: list[dict[str, Any]]) -> None:
        """Undo ``reclass_faults_naming`` for the *records* this graph holds."""
        for record in reversed(records):
            after = _fault_from_record(record["after"])
            for i, held in enumerate(self._unresolved_references):
                if held == after:
                    self._unresolved_references[i] = _fault_from_record(record["before"])
                    break

    def _restore_reclassed_faults(self, entry: MutationEntry) -> None:
        """Undo the reclassing a mutation made in this graph."""
        self.restore_reclassed_faults(
            [r for r in entry.before_state.get("reclassed_faults", []) if "member" not in r]
        )

    # Implements: REQ-p00017-H, REQ-p00014-B, REQ-p00014-G, REQ-d00328-G+H
    def _withdraw_copies_of(
        self,
        originals: list[GraphNode],
        failing: frozenset[str],
        excluded: frozenset[str] = frozenset(),
    ) -> list[dict[str, Any]]:
        """Remake the copies of each declaring requirement holding a copy of *originals*.

        Each such requirement's copies are remade as a build of the changed
        text makes them: its ``Satisfies:`` naming an id in *failing* is
        reported, and no copy holds an original in *excluded*. A copy
        another member holds is remade by the federation, which holds that
        member; its record names the copy and the declaring requirement.
        """
        records: list[dict[str, Any]] = []
        seen: set[str] = set()
        for original in originals:
            for edge in list(original.iter_incoming_edges()):
                if edge.kind != EdgeKind.INSTANCE:
                    continue
                copy = edge.source
                declaring_id = self.resolver.get_instance_prefix(copy.id)
                if declaring_id is None or declaring_id in seen:
                    continue
                seen.add(declaring_id)
                if self._index.get(copy.id) is copy:
                    # A declaring requirement being removed takes its copies
                    # with it.
                    declaring = self._index.get(declaring_id)
                    if declaring is not None:
                        records.append(self._remake_copies(declaring, failing, excluded))
                    continue
                # What the declarations named is read now: the owner cuts
                # the edges to *originals* before the federation remakes.
                declared = [
                    target.id
                    for e in copy.iter_incoming_edges()
                    if e.kind == EdgeKind.SATISFIES
                    for satisfied in e.source.iter_outgoing_edges()
                    if satisfied.kind == EdgeKind.SATISFIES
                    for target in declared_originals(satisfied)
                ]
                records.append(
                    {
                        "satisfies_copy": True,
                        "copy_id": copy.id,
                        "source_id": declaring_id,
                        "declared": list(dict.fromkeys(declared)),
                        "failing": sorted(failing),
                        "excluded": sorted(excluded),
                    }
                )
        return records

    # Implements: REQ-p00017-H, REQ-d00328-A+B+C+D+G+H
    def _remake_copies(
        self,
        declaring: GraphNode,
        failing: frozenset[str],
        excluded: frozenset[str],
        classify: Any = None,
        declared_ids: list[str] | None = None,
        owner_of: Any = None,
    ) -> dict[str, Any]:
        """Remake every copy *declaring*'s ``Satisfies:`` declarations made.

        The copies are withdrawn and made again, through the one copy
        builder, from the declarations that still copy something: one naming
        an id in *failing* is reported instead, and no copy holds an original
        in *excluded*. Making all of them again at once gives the copies a
        build of the changed text gives them, whichever declarations shared
        an original. *classify*, when given, returns the fault a federation
        reports for an unresolved reference. *declared_ids*, when given,
        names originals the declarations named that the copies can no longer
        reach. *owner_of*, when given, names the repository owning an
        original, which a federation knows. Returns the record undo reads.
        """
        satisfied = [
            e
            for e in declaring.iter_outgoing_edges()
            if e.kind == EdgeKind.SATISFIES and self._index.get(e.target.id) is e.target
        ]
        declared: list[GraphNode] = []
        members: dict[str, GraphNode] = {}
        for edge in satisfied:
            for target in declared_originals(edge):
                if target not in declared:
                    declared.append(target)
            for member in subtree_nodes(edge.target):
                members.setdefault(member.id, member)
        owners: dict[str, str] = {}
        for member in members.values():
            repo = member.get_field("template_repo")
            for original in member.iter_children(edge_kinds={EdgeKind.INSTANCE}):
                if repo:
                    owners[original.id] = repo
        record: dict[str, Any] = {"satisfies_remade": True, "source_id": declaring.id}
        record.update(self._withdraw_members(list(members.values())))
        faults: list[dict[str, Any]] = []
        named = list(dict.fromkeys([*(t.id for t in declared), *(declared_ids or [])]))
        for target_id in named:
            if target_id not in failing:
                continue
            fault = ReferenceFault(
                source_id=declaring.id,
                target_id=target_id,
                edge_kind=EdgeKind.SATISFIES.value,
                fault_class=self._resolution_class(target_id),
            )
            if classify is not None:
                fault = classify(fault)
            faults.append(self._withdraw_citation(declaring, fault))
        # Implements: REQ-p00014-G, REQ-d00328-G
        # A target the validation matrix refuses is reported under that
        # refusal and copied nowhere, as a build judges it.
        copied: list[GraphNode] = []
        for target in declared:
            if target.id in failing:
                continue
            refusal = satisfies_target_fault(target, declaring.id, target.id)
            if refusal is not None:
                faults.append(self._withdraw_citation(declaring, refusal))
                continue
            copied.append(target)
        record["faults"] = faults
        project_name = self._project_name()

        # A build copies the targets this graph holds first and judges which
        # copies are roots, and a federation then extends those copies with
        # what the targets another member holds ask of them; the remake
        # makes them in that order.
        def owning_repo(orig: GraphNode) -> tuple[str, bool]:
            held_here = self._index.get(orig.id) is orig
            if owner_of is not None and not held_here:
                return owner_of(orig), held_here
            # An *Assertion* the original gained since it was copied is owned
            # where its requirement is.
            requirement = owning_requirement(orig)
            repo = owners.get(orig.id) or (owners.get(requirement.id) if requirement else None)
            return repo or project_name, held_here

        made_ids: list[str] = []
        for held_here in (True, False):
            made = instantiate_subtree(
                [t for t in copied if (self._index.get(t.id) is t) == held_here],
                declaring,
                lambda orig_id: self.resolver.build_instance_id(declaring.id, orig_id),
                owning_repo,
                self._index,
                excluded,
            )
            made_ids.extend(copy.id for copy in made.copies.values())
            if held_here:
                self._admit_copy_roots(made.copies)
        record["made_ids"] = made_ids
        return record

    # Implements: REQ-d00128-I, REQ-d00328-H
    def _admit_copy_roots(self, copies: dict[str, GraphNode]) -> None:
        """Make each of *copies* a root where a build of the text makes it one.

        A build judges roots before a federation copies another member's
        template, so only a copy of an original this graph holds can be one.
        """
        for original_id, copy in copies.items():
            if original_id not in self._index or copy in self._roots:
                continue
            if _parentless_standing(copy, self.satellite_kinds) == "root":
                self._roots.append(copy)

    # Implements: REQ-p00017-H, REQ-p00014-B
    def _withdraw_copy(self, copy: GraphNode, fault: ReferenceFault | None) -> dict[str, Any]:
        """Remove *copy*, which this graph holds, with the subtree it heads.

        *fault*, when given, is reported by the requirement whose
        ``Satisfies:`` made the copy.
        """
        declaring = _satisfying(copy)
        changed = self._withdraw_members(subtree_nodes(copy))
        if fault is not None and declaring is not None:
            changed.update(self._withdraw_citation(declaring, fault))
        return changed

    def _withdraw_members(self, members: list[GraphNode]) -> dict[str, Any]:
        """Remove *members*, copies this graph holds.

        Every edge joining them to the rest of the graph is cut and
        recorded, so undo can join it again.
        """
        ids = {m.id for m in members}
        cut: list[tuple[str, str, str, dict[str, Any], list[str]]] = []
        for member in members:
            for e in list(member.iter_incoming_edges()):
                if e.source.id not in ids:
                    cut.append(_edge_record(e))
                    e.source.remove_edge(e)
            for e in list(member.iter_outgoing_edges()):
                if e.target.id not in ids:
                    cut.append(_edge_record(e))
                    member.remove_edge(e)
            self._index.pop(member.id, None)
            self._deleted_nodes.append(member)
        roots = [r.id for r in self._roots if r.id in ids]
        self._roots = [r for r in self._roots if r.id not in ids]
        return {"member_ids": [m.id for m in members], "cut_edges": cut, "roots": roots}

    # Implements: REQ-o00062-G
    def _restore_copy(self, record: dict[str, Any], find: Any) -> None:
        """Undo ``_withdraw_copy`` or ``_remake_copies``.

        *find* returns a node of the graph by id.
        """
        if record.get("satisfies_remade"):
            self._remove_copies(record.get("made_ids", []))
            declaring = find(record["source_id"])
            if declaring is not None:
                for fault in reversed(record.get("faults", [])):
                    self._restore_citation(declaring, fault)
        # The most recent withdrawal of an id is the one this record made:
        # a copy remade by a later mutation was withdrawn after it.
        for member_id in record.get("member_ids", []):
            for i in range(len(self._deleted_nodes) - 1, -1, -1):
                if self._deleted_nodes[i].id == member_id:
                    self._index[member_id] = self._deleted_nodes.pop(i)
                    break
        for root_id in record.get("roots", []):
            root = self._index.get(root_id)
            if root is not None and root not in self._roots:
                self._roots.append(root)
        for source_id, target_id, kind, metadata, targets in record.get("cut_edges", []):
            source, target = find(source_id), find(target_id)
            if source is not None and target is not None:
                TraceGraph._restore_edge_attrs(
                    source.link(target, EdgeKind(kind), list(targets)), metadata, targets
                )
        if "fault" in record and record.get("source_id"):
            declaring = self._index.get(record["source_id"])
            if declaring is not None:
                self._restore_citation(declaring, record)
        # A restored copy says what its original says now, as a build would
        # copy it: the original's own undo may have run before this one.
        for member_id in record.get("member_ids", []):
            member = self._index.get(member_id)
            if member is None:
                continue
            for e in member.iter_outgoing_edges():
                if e.kind != EdgeKind.INSTANCE:
                    continue
                if member.kind == NodeKind.ASSERTION:
                    member.set_label(apply_directive(member, e.target.get_label()))
                elif member.kind == NodeKind.REQUIREMENT:
                    member.set_field("hash", e.target.get_field("hash"))

    def _remove_copies(self, copy_ids: list[str]) -> None:
        """Remove the copies *copy_ids* names, with every edge they hold."""
        for copy_id in copy_ids:
            copy = self._index.pop(copy_id, None)
            if copy is None:
                continue
            self._roots = [r for r in self._roots if r is not copy]
            for e in list(copy.iter_incoming_edges()):
                e.source.remove_edge(e)
            for e in list(copy.iter_outgoing_edges()):
                copy.remove_edge(e)

    # Implements: REQ-p00017-H, REQ-d00274-H
    def _withdraw_unbound_citations(
        self,
        withdrawn: set[str],
        resolver: Any | None = None,
        classify: Any | None = None,
    ) -> list[dict[str, Any]]:
        """Report each test citation this graph holds that binds to no test
        and names one of the nodes *withdrawn* names, none of which a
        reference may now name.

        Such a citation produced no edge, so it is found through the record
        of unbound citations. A build reports each item the citation names,
        except an item its reader refused, which already carries its own
        fault. An item names a node in the grammar of the repository owning
        it, *resolver*, which is this graph's own unless a federation says
        otherwise; *classify* gives the fault the class reading reached,
        this graph's resolution class unless a federation says otherwise.
        """
        resolver = resolver if resolver is not None else self.resolver
        records: list[dict[str, Any]] = []
        for citation in self._unbound_citations:
            citer = self._index.get(citation.node_id)
            if citer is None:
                continue
            named: list[str] = []
            for item in citation.targets:
                if item in citation.refused:
                    continue
                for target in _expand_multi_assertion(resolver, item):
                    if target in citation.refused:
                        continue
                    parsed = resolver.parse(target)
                    if parsed is not None and resolver.render_canonical(parsed) in withdrawn:
                        named.append(target)
            for target in named:
                fault = ReferenceFault(
                    source_id=citer.id,
                    target_id=target,
                    edge_kind=EdgeKind.VERIFIES.value,
                    fault_class=self._resolution_class(target),
                )
                if classify is not None:
                    fault = classify(fault)
                record: dict[str, Any] = {"source_id": citer.id, "unbound": True}
                record.update(self._withdraw_citation(citer, fault))
                records.append(record)
        return records

    # Implements: REQ-p00017-H
    def _withdraw_citations_of_removed(
        self, node: GraphNode, structured: list[GraphNode]
    ) -> list[dict[str, Any]]:
        """Report each citation of the removed *node* or of its *Assertions*.

        Each edge is cut first, so the citing node takes the standing it has
        without any of them. An edge the cut reaches is replayed by undo from
        the edges the deletion recorded. A citation another member holds is
        reported by the federation.
        """
        cut: list[tuple[GraphNode, str, list[str]]] = []
        for edge in list(node.iter_outgoing_edges()):
            if edge.kind not in _ASSERTION_CITATION_EDGE_KINDS:
                continue
            labels = list(edge.assertion_targets or [])
            targets = (
                [self.make_assertion_id(node.id, label) for label in labels]
                if labels
                else [node.id]
            )
            cut.append((edge.target, edge.kind.value, targets))
            node.remove_edge(edge)
        records: list[dict[str, Any]] = []
        for citer, kind, targets in cut:
            for target in targets:
                record: dict[str, Any] = {
                    "source_id": citer.id,
                    "target_id": target,
                    "edge_kind": kind,
                }
                if self._index.get(citer.id) is citer:
                    fault = ReferenceFault(
                        source_id=citer.id,
                        target_id=target,
                        edge_kind=kind,
                        fault_class=self._resolution_class(target),
                    )
                    record.update(self._withdraw_citation(citer, fault))
                records.append(record)
        assertions = [c for c in structured if c.kind == NodeKind.ASSERTION]
        records.extend(self._withdraw_unbound_citations({node.id, *(a.id for a in assertions)}))
        return records

    # Implements: REQ-o00062-G
    def _unsever_citations(
        self, node: GraphNode, parent: GraphNode, severed: list[dict[str, Any]]
    ) -> None:
        """Undo ``_sever_citations`` for the citations this graph holds."""
        for record in reversed(severed):
            if "member" in record:
                continue
            if record.get("satisfies_remade"):
                self._restore_copy(record, self._index.get)
                continue
            if "fault" not in record:
                continue
            citer = self._index.get(record["source_id"])
            if citer is None:
                continue
            self._restore_citation(citer, record)
            if not record.get("unbound"):
                _reattach_citation(parent, citer, record)

    # Implements: REQ-p00017-H, REQ-d00132-G
    def _withdraw_citation(self, citer: GraphNode, fault: ReferenceFault) -> dict[str, Any]:
        """Record *fault* as an unresolved reference *citer* holds.

        The citation keeps rendering from the stored references, and the
        citer takes the standing a build gives a node without that link.
        Returns what changed, for ``_restore_citation``.
        """
        self._unresolved_references.append(fault)
        self._add_leftover_ref(citer, EdgeKind(fault.edge_kind), fault.target_id)
        changed: dict[str, Any] = {"fault": _fault_record(fault)}
        standing = _parentless_standing(citer, self.satellite_kinds)
        if standing == "root" and not self.has_root(citer.id):
            self._roots.append(citer)
            changed["became"] = "root"
        elif standing == "orphan" and citer.id not in self._orphaned_ids:
            self._orphaned_ids.add(citer.id)
            changed["became"] = "orphan"
        return changed

    # Implements: REQ-o00062-G
    def _restore_citation(self, citer: GraphNode, record: dict[str, Any]) -> None:
        """Undo ``_withdraw_citation``: drop the fault, its leftover and the standing."""
        fault = _fault_from_record(record["fault"])
        for i, held in enumerate(self._unresolved_references):
            if held == fault:
                del self._unresolved_references[i]
                break
        self._remove_leftover_ref(citer, EdgeKind(fault.edge_kind), fault.target_id)
        became = record.get("became")
        if became == "root":
            self._roots = [r for r in self._roots if r.id != citer.id]
        elif became == "orphan":
            self._orphaned_ids.discard(citer.id)

    # Implements: REQ-p00017-H
    def _resolve_citations(self, node: GraphNode, parent: GraphNode) -> list[dict[str, Any]]:
        """Bind the citations of *node*, which is no longer retired.

        Each unresolved reference this graph holds that names *node* is
        judged as a build judges it: a citation that binds to no test
        resolves and credits nothing, one the validation matrix refuses is
        reported under that refusal, and every other one becomes an edge.
        Returns one record per citation, which undo reads.
        """
        resolved: list[dict[str, Any]] = []
        project_name = self._project_name()
        for fault in list(self._unresolved_references):
            citer = self._index.get(fault.source_id)
            if citer is not None and self._fault_names_assertion(fault, node):
                resolved.append(self._bind_citation(citer, node, fault))
        # Implements: REQ-d00328-B+H
        # Copies are made once every refinement of *node* is an edge again,
        # since a template refining it joins what a Satisfies: copies. Each
        # copy already holding *node*'s requirement is remade for the same
        # reason; one another member holds is remade by the federation.
        for fault in list(self._unresolved_references):
            citer = self._index.get(fault.source_id)
            if citer is not None and self._fault_names_assertion(fault, node, EdgeKind.SATISFIES):
                resolved.append(
                    self._make_satisfies_copy(citer, node, fault, lambda _o: (project_name, True))
                )
        resolved.extend(self._withdraw_copies_of([parent], failing=frozenset()))
        return resolved

    def _fault_names_assertion(
        self, fault: ReferenceFault, node: GraphNode, kind: EdgeKind | None = None
    ) -> bool:
        """Whether *fault* is an unknown-*Assertion* reference to *node*.

        With *kind*, only a reference by that keyword; without it, a
        citation of the kind that becomes an edge to the *Assertion*.
        """
        if fault.fault_class is not FaultClass.UNKNOWN_ASSERTION:
            return False
        if kind is not None:
            if fault.edge_kind != kind.value:
                return False
        elif EdgeKind(fault.edge_kind) not in _ASSERTION_CITATION_EDGE_KINDS:
            return False
        parsed = self.resolver.parse(fault.target_id)
        return parsed is not None and self.resolver.render_canonical(parsed) == node.id

    def _project_name(self) -> str:
        """The name this repository's configuration gives the project."""
        from elspais.graph.held_config import config_from_nodes, iter_config_nodes

        documents = iter_config_nodes(self)
        if not documents:
            return ""
        return (config_from_nodes(documents).get("project") or {}).get("name") or ""

    # Implements: REQ-p00017-H, REQ-p00014-B, REQ-p00014-G
    def _make_satisfies_copy(
        self, declaring: GraphNode, original: GraphNode, fault: ReferenceFault, owning_repo: Any
    ) -> dict[str, Any]:
        """Replace *fault*, a ``Satisfies:`` of *original*, with what a build makes.

        A target the validation matrix refuses is reported under that
        refusal; any other is copied, through the one copy builder, into
        this graph, which holds *declaring*. *owning_repo* answers the
        repository owning each original, as the copy builder asks.
        """
        record: dict[str, Any] = {
            "satisfies_made": True,
            "source_id": declaring.id,
            "fault": _fault_record(fault),
        }
        self._unresolved_references.remove(fault)
        refusal = satisfies_target_fault(original, declaring.id, fault.target_id)
        if refusal is not None:
            self._unresolved_references.append(refusal)
            record["refusal"] = _fault_record(refusal)
            return record
        made = instantiate_subtree(
            [original],
            declaring,
            lambda orig_id: self.resolver.build_instance_id(declaring.id, orig_id),
            owning_repo,
            self._index,
        )
        record["member_ids"] = [copy.id for copy in made.copies.values()]
        self._admit_copy_roots(made.copies)
        record["edges"] = [_edge_record(e) for e in made.edges]
        record["relabelled"] = [
            (*_edge_record(e)[:3], list(e.assertion_targets), before)
            for e, before in made.relabelled
        ]
        return record

    # Implements: REQ-o00062-G
    def _unmake_satisfies_copy(self, record: dict[str, Any]) -> None:
        """Undo ``_make_satisfies_copy``."""
        if "refusal" in record:
            refusal = _fault_from_record(record["refusal"])
            if refusal in self._unresolved_references:
                self._unresolved_references.remove(refusal)
        self._remove_copies(record.get("member_ids", []))
        for source_id, target_id, kind, _metadata, targets in record.get("edges", []):
            source = self._index.get(source_id)
            edge = _find_edge(source, target_id, kind, targets)
            if source is not None and edge is not None:
                source.remove_edge(edge)
        for source_id, target_id, kind, targets, before in record.get("relabelled", []):
            edge = _find_edge(self._index.get(source_id), target_id, kind, targets)
            if edge is not None:
                edge.assertion_targets[:] = before
        self._unresolved_references.append(_fault_from_record(record["fault"]))

    # Implements: REQ-p00017-H, REQ-p00014-G, REQ-d00274-H
    def _bind_citation(
        self, citer: GraphNode, node: GraphNode, fault: ReferenceFault
    ) -> dict[str, Any]:
        """Replace *fault*, held by this graph, with what a build makes of it.

        *node* may be held by another member of a federation; the edge is
        held by its requirement either way.
        """
        record: dict[str, Any] = {
            "source_id": citer.id,
            "target_id": node.id,
            "fault": _fault_record(fault),
        }
        self._unresolved_references.remove(fault)
        kind = EdgeKind(fault.edge_kind)
        if citer.get_field("binds_to_test") is False:
            self._remove_leftover_ref(citer, kind, fault.target_id)
            return record
        refusal = stereotype_matrix_fault(citer, node, citer.id, fault.target_id, kind)
        if refusal is not None:
            self._unresolved_references.append(refusal)
            record["refusal"] = _fault_record(refusal)
            return record
        self._remove_leftover_ref(citer, kind, fault.target_id)
        GraphBuilder._link_resolved(citer, node, kind)
        record["linked"] = True
        if self.has_root(citer.id):
            self._roots = [r for r in self._roots if r.id != citer.id]
            record["was"] = "root"
        elif citer.id in self._orphaned_ids:
            self._orphaned_ids.discard(citer.id)
            record["was"] = "orphan"
        return record

    # Implements: REQ-o00062-G
    def _unbind_citations(self, node: GraphNode, resolved: list[dict[str, Any]]) -> None:
        """Undo ``_resolve_citations`` for the citations this graph holds."""
        for record in reversed(resolved):
            if "member" in record:
                continue
            if record.get("satisfies_remade"):
                self._restore_copy(record, self._index.get)
                continue
            if record.get("satisfies_copy"):
                continue
            if record.get("satisfies_made"):
                self._unmake_satisfies_copy(record)
                continue
            citer = self._index.get(record["source_id"])
            if citer is not None:
                self._unbind_citation(citer, node, record)

    def _unbind_citation(self, citer: GraphNode, node: GraphNode, record: dict[str, Any]) -> None:
        """Undo ``_bind_citation`` for one citation this graph holds."""
        fault = _fault_from_record(record["fault"])
        kind = EdgeKind(fault.edge_kind)
        if "refusal" in record:
            refusal = _fault_from_record(record["refusal"])
            if refusal in self._unresolved_references:
                self._unresolved_references.remove(refusal)
        if record.get("linked"):
            _detach_citation(node, citer, kind)
        self._unresolved_references.append(fault)
        self._add_leftover_ref(citer, kind, fault.target_id)
        was = record.get("was")
        if was == "root" and not self.has_root(citer.id):
            self._roots.append(citer)
        elif was == "orphan":
            self._orphaned_ids.add(citer.id)

    # Implements: REQ-p00017-L, REQ-p00017-M, REQ-p00017-B, REQ-p00017-C
    def _remove_and_compact_assertion(
        self,
        node: GraphNode,
        parent: GraphNode,
        foreign_references: tuple[tuple[ReferenceFault, GraphNode | None], ...] = (),
        citation_reader: Any | None = None,
        foreign_citers: tuple[GraphNode, ...] = (),
    ) -> MutationEntry:
        """Remove *node* and move each later label down one place in the series.

        The relabels run in ascending order, so each one lands on the label
        the previous step vacated. The entry records each former and new
        identifier, which is the mapping a process outside the graph reads.
        """
        resolver = self.resolver
        old_label = node.get_field("label", "")
        deleted_index = resolver.parse_assertion_label_index(old_label)

        moves: list[tuple[int, GraphNode]] = []
        for child in parent.iter_children(edge_kinds={EdgeKind.STRUCTURES}):
            if child.kind != NodeKind.ASSERTION or child is node:
                continue
            try:
                index = resolver.parse_assertion_label_index(child.get_field("label", ""))
            except ValueError:
                # A label outside the series is reported by the parser
                # (REQ-d00268-A); it has no place in the series to move from.
                continue
            if index > deleted_index:
                moves.append((index, child))
        moves.sort(key=lambda pair: pair[0])

        stranded = self._references_compaction_strands(
            node, parent, [n for _, n in moves], foreign_references
        )
        if stranded:
            raise DeletionWouldRepointError(
                f"Cannot delete {node.id}: {parent.id} is in the "
                f"{self._status_role(parent).value} role, so deleting it "
                f"removes the assertion and renumbers the later ones, and "
                f"these references would then designate a different assertion "
                f"or the whole requirement: {'; '.join(stranded)}. Remove or "
                f"retarget them first."
            )

        # Implements: REQ-p00017-B, REQ-p00017-O
        # Each citation in code or a test of a moving *Assertion* is
        # respelled under its new label, checked before anything moves.
        relabels = {
            child.get_field("label", ""): resolver.format_assertion_label(index - 1)
            for index, child in moves
        }
        respellings = (
            self._plan_citation_respelling(
                citers_of([(parent, set(relabels))] + [(child, None) for _i, child in moves]),
                lambda grammar: self._successor_for_relabel(grammar, parent.id, relabels),
                ", ".join(child.id for _i, child in moves),
                citation_reader,
                foreign_citers,
            )
            if relabels
            else []
        )

        old_text = node.get_label()
        old_hash = parent.get_field("hash")
        journey_bodies = self._journey_bodies_snapshot(*self._journeys_validating(parent))
        render_order = 0.0
        for edge in parent.iter_outgoing_edges():
            if edge.kind == EdgeKind.STRUCTURES and edge.target is node:
                render_order = edge.metadata.get("render_order", 0.0)
                break

        self._index.pop(node.id)
        parent.unlink(node)
        self._deleted_nodes.append(node)

        renames: list[dict[str, str]] = []
        for index, sibling in moves:
            new_label = resolver.format_assertion_label(index - 1)
            former_id = sibling.id
            former_label = sibling.get_field("label", "")
            self._relabel_assertion(sibling, parent, new_label)
            renames.append(
                {
                    "old_id": former_id,
                    "new_id": sibling.id,
                    "old_label": former_label,
                    "new_label": new_label,
                }
            )

        new_hash = self._recompute_requirement_hash(parent)

        entry = MutationEntry(
            operation="delete_assertion",
            target_id=node.id,
            before_state={
                "id": node.id,
                "label": old_label,
                "text": old_text,
                "parent_id": parent.id,
                "parent_hash": old_hash,
                "disposition": "removed",
                "render_order": render_order,
                "renames": renames,
                "journey_bodies": journey_bodies,
            },
            after_state={"parent_hash": new_hash},
            affects_hash=True,
        )
        cited_by = self._journeys_validating(parent)
        if renames and cited_by:
            self._reconcile_journey_bodies(*cited_by)
            entry.after_state["journeys_reconciled"] = [j.id for j in cited_by]
        self._record_respellings(entry, respellings)

        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-p00017-M
    def _references_compaction_strands(
        self,
        removed: GraphNode,
        parent: GraphNode,
        moved: list[GraphNode],
        foreign_references: tuple[tuple[ReferenceFault, GraphNode | None], ...] = (),
    ) -> list[str]:
        """The references a removal with compaction would leave designating something else.

        Any reference to the removed *Assertion* is one: its label passes to
        a neighbour. A reference to a moved *Assertion* is one where the tool
        cannot write it under the new label -- a citation in code or a test,
        a reference that does not resolve, or a citation from a node the
        graph renders from stored text. A reference that does not resolve
        may be held by another member of a federation, which passes it in
        *foreign_references* with the node holding it.
        """
        # A citation in code or a test is respelled and checked under
        # REQ-p00017-O, so a moving *Assertion* carries it too.
        carried = (NodeKind.REQUIREMENT, NodeKind.USER_JOURNEY, NodeKind.CODE, NodeKind.TEST)
        found: list[str] = []

        _place = self._held_at

        def _report(citer: GraphNode | None, citer_id: str, assertion: GraphNode) -> None:
            found.append(f"{citer_id} ({_place(citer)}) cites {assertion.id}")

        def _cites(assertion: GraphNode, *, any_citer: bool) -> None:
            label = assertion.get_field("label", "")
            for edge in parent.iter_outgoing_edges():
                if edge.kind == EdgeKind.STRUCTURES or label not in edge.assertion_targets:
                    continue
                if any_citer or edge.target.kind not in carried:
                    _report(edge.target, edge.target.id, assertion)
            for edge in (*assertion.iter_outgoing_edges(), *assertion.iter_incoming_edges()):
                if edge.kind == EdgeKind.STRUCTURES:
                    continue
                other = edge.target if edge.source is assertion else edge.source
                if any_citer or other.kind not in carried:
                    _report(other, other.id, assertion)
            for fault in self._unresolved_references:
                if fault.target_id == assertion.id:
                    _report(self._index.get(fault.source_id), fault.source_id, assertion)
            for fault, citer in foreign_references:
                if fault.target_id == assertion.id:
                    _report(citer, fault.source_id, assertion)

        _cites(removed, any_citer=True)
        anchor = f"{parent.id}#{removed.get_field('label', '')}"
        if self.has_comments(anchor):
            source = self.comment_source_file(anchor) or "location unknown"
            found.append(f"comments ({source}) are anchored on {removed.id}")
        for sibling in moved:
            _cites(sibling, any_citer=False)
        return found

    # ─────────────────────────────────────────────────────────────────────────
    # Edge Mutation API
    # ─────────────────────────────────────────────────────────────────────────

    # Implements: REQ-o00062-C
    def add_edge(
        self,
        source_id: str,
        target_id: str,
        edge_kind: EdgeKind,
        assertion_targets: list[str] | None = None,
        target_graph: TraceGraph | None = None,
    ) -> MutationEntry:
        """Add a new edge (reference).

        Creates a relationship from source to target. If target doesn't exist,
        adds to _unresolved_references instead of creating an edge.

        Args:
            source_id: The child/source node ID.
            target_id: The parent/target node ID.
            edge_kind: The type of relationship.
            assertion_targets: Optional assertion labels targeted.
            target_graph: Optional graph to look up target_id in. When
                provided, resolves cross-graph edges. Defaults to self.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If source_id is not found.
        """
        self._refuse_retired(source_id)
        if source_id not in self._index:
            raise KeyError(f"Source node '{source_id}' not found")

        source = self._index[source_id]
        resolve_graph = target_graph or self
        target = resolve_graph._index.get(target_id)

        # Check if source was orphan before
        was_orphan = source_id in self._orphaned_ids

        entry = MutationEntry(
            operation="add_edge",
            target_id=source_id,
            before_state={
                "source_id": source_id,
                "target_id": target_id,
                "was_orphan": was_orphan,
                "journey_bodies": self._journey_bodies_snapshot(source, target),
            },
            after_state={
                "source_id": source_id,
                "target_id": target_id,
                "edge_kind": edge_kind.value,
                "assertion_targets": assertion_targets or [],
            },
        )

        if target:
            # Check for exact duplicate edge
            new_at = tuple(assertion_targets or [])
            for existing in target.iter_outgoing_edges():
                if (
                    existing.target.id == source_id
                    and existing.kind == edge_kind
                    and tuple(existing.assertion_targets) == new_at
                ):
                    entry.after_state["duplicate"] = True
                    self._mutation_log.append(entry)
                    return entry

            # Create the edge
            target.link(source, edge_kind, assertion_targets)

            # Source is no longer orphan (it now has a parent)
            self._orphaned_ids.discard(source_id)
            self._reconcile_journey_bodies(source, target)
        else:
            # Target doesn't exist - record as broken reference
            self._unresolved_references.append(
                ReferenceFault(
                    source_id=source_id,
                    target_id=target_id,
                    edge_kind=edge_kind.value,
                    fault_class=self._resolution_class(target_id),
                )
            )
            entry.after_state["broken"] = True
            # The unresolved ref must still render (REQ-d00132-G)
            self._add_leftover_ref(source, edge_kind, target_id)

        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-o00062-V
    def change_edge_kind(
        self,
        source_id: str,
        target_id: str,
        new_kind: EdgeKind,
    ) -> MutationEntry:
        """Change edge type (e.g., IMPLEMENTS -> REFINES).

        Args:
            source_id: The child/source node ID.
            target_id: The parent/target node ID.
            new_kind: The new edge kind.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If source_id or target_id is not found.
            ValueError: If no edge exists between source and target.
        """
        self._refuse_retired(source_id)
        if source_id not in self._index:
            raise KeyError(f"Source node '{source_id}' not found")
        if target_id not in self._index:
            raise KeyError(f"Target node '{target_id}' not found")

        source = self._index[source_id]
        # target_id already validated above, used in edge lookup below

        # Find the edge from target to source (target is parent, source is child)
        edge_to_update = None
        for edge in source.iter_incoming_edges():
            if edge.source.id == target_id:
                edge_to_update = edge
                break

        if edge_to_update is None:
            raise ValueError(f"No edge exists from '{target_id}' to '{source_id}'")

        if edge_to_update.kind in _PLACEMENT_EDGE_KINDS or new_kind in _PLACEMENT_EDGE_KINDS:
            raise ValueError(
                "Edge kind changes are for traceability edges: a "
                f"{edge_to_update.kind.value} -> {new_kind.value} rewrite would "
                "detach content from the structure that renders it"
            )

        old_kind = edge_to_update.kind

        entry = MutationEntry(
            operation="change_edge_kind",
            target_id=source_id,
            before_state={
                "source_id": source_id,
                "target_id": target_id,
                "edge_kind": old_kind.value,
                "assertion_targets": list(edge_to_update.assertion_targets),
                "journey_bodies": self._journey_bodies_snapshot(source, self._index.get(target_id)),
            },
            after_state={
                "source_id": source_id,
                "target_id": target_id,
                "edge_kind": new_kind.value,
                "assertion_targets": list(edge_to_update.assertion_targets),
            },
        )

        # Update the edge kind directly (dataclass field, not _kind)
        edge_to_update.kind = new_kind
        self._reconcile_journey_bodies(source, self._index.get(target_id))

        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-o00062-C
    def change_edge_targets(
        self,
        source_id: str,
        target_id: str,
        assertion_targets: list[str],
    ) -> MutationEntry:
        """Change assertion targets on an existing IMPLEMENTS/REFINES/VALIDATES edge.

        Args:
            source_id: The child/source node ID.
            target_id: The parent/target node ID.
            assertion_targets: New assertion target labels (empty list = whole-req).

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If source_id or target_id is not found.
            ValueError: If no matching edge exists between source and target.
        """
        self._refuse_retired(source_id)
        if source_id not in self._index:
            raise KeyError(f"Source node '{source_id}' not found")
        if target_id not in self._index:
            raise KeyError(f"Target node '{target_id}' not found")

        source = self._index[source_id]

        # Find the edge from target to source (target is parent, source is child)
        edge_to_update = None
        for edge in source.iter_incoming_edges():
            if edge.source.id == target_id and edge.kind in (
                EdgeKind.IMPLEMENTS,
                EdgeKind.REFINES,
                EdgeKind.VALIDATES,
            ):
                edge_to_update = edge
                break

        if edge_to_update is None:
            raise ValueError(
                f"No IMPLEMENTS/REFINES/VALIDATES edge exists from '{target_id}' to '{source_id}'"
            )

        old_targets = list(edge_to_update.assertion_targets)

        entry = MutationEntry(
            operation="change_edge_targets",
            target_id=source_id,
            before_state={
                "source_id": source_id,
                "target_id": target_id,
                "assertion_targets": old_targets,
                "journey_bodies": self._journey_bodies_snapshot(source, self._index.get(target_id)),
            },
            after_state={
                "source_id": source_id,
                "target_id": target_id,
                "assertion_targets": list(assertion_targets),
            },
        )

        # Update assertion_targets in place
        edge_to_update.assertion_targets.clear()
        edge_to_update.assertion_targets.extend(assertion_targets)
        self._reconcile_journey_bodies(source, self._index.get(target_id))

        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-o00062-V
    def delete_edge(self, source_id: str, target_id: str) -> MutationEntry:
        """Remove an edge.

        Removes the edge from target to source. If source has no other parents
        (except roots), it may become an orphan.

        Args:
            source_id: The child/source node ID.
            target_id: The parent/target node ID.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If source_id or target_id is not found.
            ValueError: If no edge exists between source and target.
        """
        self._refuse_retired(source_id)
        if source_id not in self._index:
            raise KeyError(f"Source node '{source_id}' not found")
        if target_id not in self._index:
            raise KeyError(f"Target node '{target_id}' not found")

        source = self._index[source_id]
        target = self._index[target_id]

        # Find the edge from target to source
        edge_to_delete = None
        for edge in source.iter_incoming_edges():
            if edge.source.id == target_id:
                edge_to_delete = edge
                break

        if edge_to_delete is None:
            raise ValueError(f"No edge exists from '{target_id}' to '{source_id}'")

        if edge_to_delete.kind in _PLACEMENT_EDGE_KINDS:
            raise ValueError(
                f"Cannot delete a {edge_to_delete.kind.value} edge: it places "
                "content in its structure. Move or delete the content instead."
            )

        entry = MutationEntry(
            operation="delete_edge",
            target_id=source_id,
            before_state={
                "source_id": source_id,
                "target_id": target_id,
                "edge_kind": edge_to_delete.kind.value,
                "assertion_targets": list(edge_to_delete.assertion_targets),
                # Structural edges carry render_order, which places the child in
                # its parent's rendered text; a bare re-link would lose it.
                "metadata": dict(edge_to_delete.metadata),
                "journey_bodies": self._journey_bodies_snapshot(source, target),
            },
            after_state={
                "source_id": source_id,
                "target_id": target_id,
            },
        )

        # Remove the specific edge (not all edges between these nodes)
        target.remove_edge(edge_to_delete)
        self._reconcile_journey_bodies(source, target)

        # Check if source is now orphaned (no parents, not a root)
        if source.parent_count() == 0 and not self.has_root(source_id):
            # Only requirements can be orphaned
            if source.kind == NodeKind.REQUIREMENT:
                self._orphaned_ids.add(source_id)
                entry.after_state["became_orphan"] = True

        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-o00063
    def move_node_to_file(
        self,
        node_id: str,
        target_file_id: str,
    ) -> MutationEntry:
        """Move a content node from one FILE parent to another.

        Re-wires the CONTAINS edge from the current FILE parent to the
        target FILE node. ASSERTION and REMAINDER children follow via
        STRUCTURES edges automatically.

        Args:
            node_id: The node to move.
            target_file_id: The FILE node to move to.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If node_id or target_file_id is not found.
            ValueError: If target is not a FILE node, or node has no
                current FILE parent.
        """
        if node_id not in self._index:
            raise KeyError(f"Node '{node_id}' not found")
        # Implements: REQ-o00062-V
        _moved = self._index[node_id]
        if _moved.kind not in (NodeKind.REQUIREMENT, NodeKind.USER_JOURNEY):
            raise ValueError(
                f"Cannot move a {_moved.kind.value} node between files: only "
                "requirements and journeys are file-level content"
            )
        if target_file_id not in self._index:
            raise KeyError(f"Target file '{target_file_id}' not found")

        node = self._index[node_id]
        target_file = self._index[target_file_id]

        if target_file.kind != NodeKind.FILE:
            raise ValueError(f"Target '{target_file_id}' is not a FILE node")

        # Find current FILE parent via CONTAINS edge
        current_file = node.file_node()
        if current_file is None:
            raise ValueError(f"Node '{node_id}' has no FILE parent")

        # Get current render_order from the CONTAINS edge
        old_render_order = 0.0
        old_metadata: dict = {}
        for edge in node.iter_incoming_edges():
            if edge.source is current_file and edge.kind == EdgeKind.CONTAINS:
                old_render_order = edge.metadata.get("render_order", 0.0)
                old_metadata = dict(edge.metadata)
                break

        entry = MutationEntry(
            operation="move_node_to_file",
            target_id=node_id,
            before_state={
                "file_id": current_file.id,
                "render_order": old_render_order,
                "metadata": old_metadata,
            },
            after_state={
                "file_id": target_file_id,
            },
        )

        # Unlink from current file
        current_file.unlink(node)

        # Compute render_order at end of target file's children
        max_order = -1.0
        for edge in target_file.iter_outgoing_edges():
            if edge.kind == EdgeKind.CONTAINS:
                order = edge.metadata.get("render_order", 0.0)
                if order > max_order:
                    max_order = order
        new_order = max_order + 1.0

        # Link to target file
        new_edge = target_file.link(node, EdgeKind.CONTAINS)
        new_edge.metadata["render_order"] = new_order

        entry.after_state["render_order"] = new_order

        self._mutation_log.append(entry)
        return entry

    def add_file_node(
        self,
        absolute_path: Path,
        repo_root: Path,
        file_type: FileType,
        repo: str | None = None,
        git_branch: str | None = None,
        git_commit: str | None = None,
    ) -> MutationEntry:
        """Add a new FILE node for a file that has just been created on disk.

        The node is built via ``graph.factory.create_file_node`` so it
        matches what a full rebuild would produce — same fields, same id,
        same FileType handling. Consumers see the new FILE node on their
        next read of the graph (no separate notification channel); the
        MutationEntry is for undo and save-persistence accounting.

        Args:
            absolute_path: Path to the file on disk.
            repo_root: Repository root for computing the relative path.
            file_type: FileType classification (SPEC / CODE / TEST / etc.).
            repo: Repository identifier (None for the main project).
            git_branch: Current git branch (captured once per repo).
            git_commit: Current git commit (captured once per repo).

        Returns:
            MutationEntry recording the operation.

        Raises:
            ValueError: If a FILE node with this id already exists.
        """
        # Import here to avoid a circular import between builder and factory.
        from elspais.graph.factory import create_file_node

        # Named rather than positional: the namespace sits between the file
        # type and the repo, and a positional call that predates it lands
        # every later argument one slot early without changing arity.
        node = create_file_node(
            absolute_path,
            repo_root,
            file_type,
            self.namespace,
            repo=repo,
            git_branch=git_branch,
            git_commit=git_commit,
        )
        if node.id in self._index:
            raise ValueError(f"FILE node '{node.id}' already exists")

        self._index[node.id] = node
        self._roots.append(node)

        entry = MutationEntry(
            operation="add_file_node",
            target_id=node.id,
            before_state={},  # Node didn't exist
            after_state={
                "id": node.id,
                "relative_path": node.get_field("relative_path"),
                "absolute_path": node.get_field("absolute_path"),
                "file_type": file_type.value,
                "repo": repo,
            },
        )
        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-o00062-G
    def _undo_add_file_node(self, entry: MutationEntry) -> None:
        """Undo an add_file_node operation (remove the FILE node)."""
        node_id = entry.target_id
        node = self._index.pop(node_id, None)
        if node is None:
            return
        self._roots = [r for r in self._roots if r.id != node_id]
        # FILE nodes added via add_file_node have no incoming edges
        # (they're freshly created roots), but belt-and-suspenders: unlink
        # anything that snuck in.
        for parent in list(node.iter_parents()):
            parent.unlink(node)
        for child in list(node.iter_children()):
            node.unlink(child)

    # Implements: REQ-o00063
    def rename_file(
        self,
        file_id: str,
        new_relative_path: str,
        repo_root: Path | None = None,
    ) -> MutationEntry:
        """Rename a FILE node, updating its ID, index, and path fields.

        Args:
            file_id: The current FILE node ID (e.g. "file:spec/main.md").
            new_relative_path: New repo-relative path (e.g. "spec/renamed.md").
            repo_root: Optional repo root for computing absolute_path.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If file_id is not found.
            ValueError: If the node is not a FILE node.
        """
        if file_id not in self._index:
            raise KeyError(f"File node '{file_id}' not found")

        node = self._index[file_id]
        if node.kind != NodeKind.FILE:
            raise ValueError(f"Node '{file_id}' is not a FILE node")

        # A rename moves a file within its repository, never between
        # repositories, so the new id is written in the same namespace the
        # old one names.
        new_id = make_file_id(parse_structural_id(file_id)[1], new_relative_path)
        old_relative_path = node.get_field("relative_path")
        old_absolute_path = node.get_field("absolute_path")

        entry = MutationEntry(
            operation="rename_file",
            target_id=file_id,
            before_state={
                "id": file_id,
                "relative_path": old_relative_path,
                "absolute_path": str(old_absolute_path) if old_absolute_path else None,
            },
            after_state={
                "id": new_id,
                "relative_path": new_relative_path,
            },
        )

        # Update index
        del self._index[file_id]
        node.set_id(new_id)
        self._index[new_id] = node

        # Update path fields
        node.set_field("relative_path", new_relative_path)
        if repo_root is not None:
            node.set_field("absolute_path", str(repo_root / new_relative_path))

        self._mutation_log.append(entry)
        return entry

    # ─────────────────────────────────────────────────────────────────────────
    # Configuration declaration mutations
    # ─────────────────────────────────────────────────────────────────────────

    def _config_node_for(self, config_file_id: str) -> GraphNode:
        """The configuration document a mutation names, or a refusal."""
        node = self._index.get(config_file_id)
        if node is None:
            raise KeyError(f"Configuration document '{config_file_id}' not found")
        if not is_config_node(node):
            raise ValueError(
                f"Node '{config_file_id}' is not a configuration document, so it "
                f"declares nothing that can be changed."
            )
        return node

    def _declaration_node_for(self, node_id: str) -> GraphNode:
        """The declaration a mutation names, or a refusal."""
        node = self._index.get(node_id)
        if node is None:
            raise KeyError(f"Declaration '{node_id}' not found")
        if node.kind != NodeKind.DECLARATION:
            raise ValueError(
                f"Node '{node_id}' is not a configuration declaration, so it "
                f"cannot be changed as one."
            )
        return node

    def _sync_declaration_nodes(self, config_node: GraphNode) -> None:
        """Make the nodes beneath a document say what the document now says.

        Every edit goes through here rather than adjusting one node: an
        undo restores the document's text wholesale, so the items the nodes
        held are gone with the document they came from, and a node left
        pointing at one would report a declaration the document no longer
        makes.
        """
        declared = {
            declaration_node_id(config_node, table, name): (table, name, item)
            for table, name, item in declared_entries(config_node)
        }
        held = {
            child.id: child
            for child in config_node.iter_children(edge_kinds={EdgeKind.CONTAINS})
            if child.kind == NodeKind.DECLARATION
        }

        for node_id, (table, name, item) in declared.items():
            node = held.pop(node_id, None)
            if node is None:
                node = build_declaration_node(config_node, table, name, item)
            else:
                node.set_field("declaration", item)
            self._index[node_id] = node

        for stale in held.values():
            config_node.unlink(stale)
            self._index.pop(stale.id, None)

    # Implements: REQ-d00299-E
    def _change_declaration_document(self, config_node: GraphNode, edit: Any) -> None:
        """Apply an edit to a copy, refuse an unloadable result, then install it.

        The refusal comes before the change rather than after it. A change
        cannot produce an unparseable document -- `tomlkit` edits structure
        rather than text -- but it can produce one that parses and then
        fails validation, and a repository left holding one is a repository
        whose configuration the tool refuses on its next read. So the
        document the graph serves is never the one being judged: the edit
        lands on a copy, and a copy that will not load is dropped.

        Args:
            config_node: The configuration document being changed.
            edit: Applied to the copy, and to nothing else.

        Raises:
            ValueError: The result is a configuration this version cannot
                load. The document is untouched, and nothing has been
                recorded.
        """
        from elspais.graph.held_config import config_with

        prospective = copy_document(config_node)
        edit(prospective)

        try:
            config_with(self, config_node, prospective)
        except ValueError as refusal:
            raise ValueError(
                f"That change would leave {config_node.get_field('relative_path')} a "
                f"configuration this version cannot load, so it was not made. "
                f"Change what it declares and try again. The configuration was "
                f"refused because: {refusal}"
            ) from refusal

        config_node.set_field("config_document", prospective)
        self._sync_declaration_nodes(config_node)

    def _declaration_entry(
        self,
        operation: str,
        config_node: GraphNode,
        table: str,
        name: str,
        before_text: str,
        before_name: str | None = None,
    ) -> MutationEntry:
        """Record a declaration mutation, carrying the text it is undone to.

        The document's own text is what an undo restores, because a
        configuration is written by hand: reversing the values would
        reflow the comments, spacing and key order written around them.
        """
        node_id = declaration_node_id(config_node, table, name)
        after_state: dict[str, Any] = {
            "file_id": config_node.id,
            "table": table,
            "name": name,
            "id": node_id,
        }
        # Implements: REQ-d00299-G
        # A name declared in two documents resolves to one of them, so a
        # change to the other alters nothing a reader can see. Reporting it is
        # the difference between a change that did nothing and a change that
        # appeared to work. What is disclosed is only WHERE the name resolves
        # -- never what that document declares, which would put the shape of
        # an overlay back into the answers (REQ-d00290-B).
        resolved = find_declaration(self, table, name)
        owner = resolved.file_node() if resolved is not None else None
        if owner is not None and owner.id != config_node.id:
            after_state["shadowed_by"] = owner.get_field("relative_path")

        entry = MutationEntry(
            operation=operation,
            target_id=node_id,
            before_state={
                "file_id": config_node.id,
                "table": table,
                "name": before_name if before_name is not None else name,
                "document_text": before_text,
            },
            after_state=after_state,
        )
        self._mutation_log.append(entry)
        return entry

    def _refuse_collision(
        self, config_node: GraphNode, table: str, name: str, own: str | None
    ) -> None:
        """Refuse a name the document already declares under another case.

        A declared name is matched without regard to case, so two spellings
        differing only in case are one name: admitting the second would
        write a declaration nothing could address.
        """
        existing = colliding_name(document_of(config_node), table, name, ignoring=own)
        if existing is not None:
            raise ValueError(
                f"{config_node.get_field('relative_path')} already declares "
                f"[{table}.{existing}], and a declared name is matched without "
                f"regard to case, so '{name}' names that same declaration. "
                f"Choose another name, or change [{table}.{existing}]."
            )

    # Implements: REQ-d00299-D
    def add_declaration(
        self,
        config_file_id: str,
        table: str,
        name: str,
        settings: dict[str, Any],
    ) -> MutationEntry:
        """Declare something under a name in a configuration document.

        Args:
            config_file_id: The CONFIG FILE node to declare it in.
            table: The configuration table to declare it in.
            name: The name to declare it under.
            settings: What the declaration says, keyed as the TOML is
                written.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: No such configuration document.
            ValueError: The table holds no declarations, the name is
                empty, or the document already declares that name.
        """
        config_node = self._config_node_for(config_file_id)
        self._refuse_declared_table(table)
        if not name:
            raise ValueError(
                "A declaration is addressed by the name it is declared under, "
                "so it cannot be declared without one."
            )
        self._refuse_collision(config_node, table, name, None)

        before_text = document_text(config_node)
        self._change_declaration_document(
            config_node, lambda document: set_declaration(document, table, name, settings)
        )
        return self._declaration_entry("add_declaration", config_node, table, name, before_text)

    # Implements: REQ-d00299-D
    def update_declaration(self, declaration_id: str, settings: dict[str, Any]) -> MutationEntry:
        """Change what a declaration says, leaving the name it says it under.

        What is written replaces what was there: a setting the change
        leaves out is a setting the project no longer states.

        Args:
            declaration_id: The declaration to change.
            settings: What it says afterwards.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: The graph holds no such declaration.
        """
        node = self._declaration_node_for(declaration_id)
        config_node = node.file_node()
        if config_node is None:
            raise ValueError(f"Declaration '{declaration_id}' hangs beneath no document")
        table = str(node.get_field("declares_table"))
        name = str(node.get_field("declared_name"))

        before_text = document_text(config_node)
        self._change_declaration_document(
            config_node, lambda document: set_declaration(document, table, name, settings)
        )
        return self._declaration_entry("update_declaration", config_node, table, name, before_text)

    # Implements: REQ-d00299-D
    def rename_declaration(self, declaration_id: str, new_name: str) -> MutationEntry:
        """Respell the name a declaration is declared under.

        Nothing inside the graph references a declared name -- no
        requirement, edge or metric depends on one -- so a rename is
        coherent where a rename of a status would not be. What it can
        break is outside the graph, where a name was written down.

        Args:
            declaration_id: The declaration to rename.
            new_name: The name it is declared under afterwards.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: The graph holds no such declaration.
            ValueError: The name is empty, or the document already
                declares another under it.
        """
        node = self._declaration_node_for(declaration_id)
        config_node = node.file_node()
        if config_node is None:
            raise ValueError(f"Declaration '{declaration_id}' hangs beneath no document")
        table = str(node.get_field("declares_table"))
        name = str(node.get_field("declared_name"))
        if not new_name:
            raise ValueError(
                "A declaration is addressed by the name it is declared under, "
                "so it cannot be renamed to nothing."
            )
        self._refuse_collision(config_node, table, new_name, name)

        before_text = document_text(config_node)
        self._change_declaration_document(
            config_node, lambda document: rename_declaration_key(document, table, name, new_name)
        )
        return self._declaration_entry(
            "rename_declaration", config_node, table, new_name, before_text, before_name=name
        )

    # Implements: REQ-d00299-D
    def delete_declaration(self, declaration_id: str) -> MutationEntry:
        """Take a declaration out of the document that declares it.

        Args:
            declaration_id: The declaration to remove.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: The graph holds no such declaration.
        """
        node = self._declaration_node_for(declaration_id)
        config_node = node.file_node()
        if config_node is None:
            raise ValueError(f"Declaration '{declaration_id}' hangs beneath no document")
        table = str(node.get_field("declares_table"))
        name = str(node.get_field("declared_name"))

        before_text = document_text(config_node)
        self._change_declaration_document(
            config_node, lambda document: remove_declaration(document, table, name)
        )
        return self._declaration_entry("delete_declaration", config_node, table, name, before_text)

    def _refuse_declared_table(self, table: str) -> None:
        """Refuse a table this graph holds no declarations for.

        Which tables are held is decided in one place, and it is narrow on
        purpose: a setting becomes changeable when someone has written the
        means to change it coherently.
        """
        if table not in DECLARED_TABLES:
            held = ", ".join(DECLARED_TABLES)
            raise ValueError(
                f"'{table}' is not a configuration table held as declarations; "
                f"this graph holds {held}."
            )

    # Implements: REQ-o00062-G
    def _undo_declaration_mutation(self, entry: MutationEntry) -> None:
        """Undo a declaration mutation by restoring the document's text."""
        config_node = self._index.get(entry.before_state.get("file_id", ""))
        if config_node is None:
            return
        replace_document(config_node, entry.before_state.get("document_text", ""))
        self._sync_declaration_nodes(config_node)

    # Implements: REQ-o00062-C
    def fix_broken_reference(
        self,
        source_id: str,
        old_target_id: str,
        new_target_id: str,
    ) -> MutationEntry:
        """Fix a broken reference by changing its target.

        Finds a broken reference from source to old_target and attempts to
        redirect it to new_target. If new_target also doesn't exist, the
        reference remains broken (but with updated target).

        Args:
            source_id: The source node ID with the broken reference.
            old_target_id: The current (broken) target ID.
            new_target_id: The new target ID to point to.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If source_id is not found.
            ValueError: If no broken reference exists from source to old_target.
        """
        self._refuse_retired(source_id)
        if source_id not in self._index:
            raise KeyError(f"Source node '{source_id}' not found")

        # Find the broken reference
        broken_ref = None
        broken_ref_index = None
        for i, br in enumerate(self._unresolved_references):
            if br.source_id == source_id and br.target_id == old_target_id:
                broken_ref = br
                broken_ref_index = i
                break

        if broken_ref is None:
            raise ValueError(f"No broken reference from '{source_id}' to '{old_target_id}'")

        source = self._index[source_id]
        new_target = self._index.get(new_target_id)
        edge_kind = EdgeKind(broken_ref.edge_kind)

        # Check if source was orphan before
        was_orphan = source_id in self._orphaned_ids

        entry = MutationEntry(
            operation="fix_broken_reference",
            target_id=source_id,
            before_state={
                "source_id": source_id,
                "old_target_id": old_target_id,
                "edge_kind": broken_ref.edge_kind,
                "was_orphan": was_orphan,
                "journey_bodies": self._journey_bodies_snapshot(source, new_target),
            },
            after_state={
                "source_id": source_id,
                "new_target_id": new_target_id,
                "edge_kind": broken_ref.edge_kind,
            },
        )

        # Remove the old broken reference and its rendered leftover (REQ-d00132-G)
        self._unresolved_references.pop(broken_ref_index)
        self._remove_leftover_ref(source, edge_kind, old_target_id)

        if new_target:
            # Create valid edge
            new_target.link(source, edge_kind)
            self._reconcile_journey_bodies(source, new_target)

            # Source is no longer orphan
            self._orphaned_ids.discard(source_id)
            entry.after_state["fixed"] = True
        else:
            # New target also doesn't exist - remains broken
            self._unresolved_references.append(
                ReferenceFault(
                    source_id=source_id,
                    target_id=new_target_id,
                    edge_kind=broken_ref.edge_kind,
                    fault_class=self._resolution_class(new_target_id),
                )
            )
            self._add_leftover_ref(source, edge_kind, new_target_id)
            entry.after_state["still_broken"] = True

        self._mutation_log.append(entry)
        return entry

    # ─────────────────────────────────────────────────────────────────────────
    # Journey Mutation API
    # ─────────────────────────────────────────────────────────────────────────

    # Implements: REQ-p00014-U
    def _reconstruct_journey_body(self, node: GraphNode) -> str:
        """Rebuild body text from structured fields + live graph edges."""
        lines: list[str] = []
        # The depth the author wrote, not a fixed one: a journey carries its
        # heading level like a requirement does, and re-rendering it at some
        # other depth alters a file in a way nothing asked for.
        depth = "#" * (node.get_field("heading_level") or 2)
        lines.append(f"{depth} {node.id}: {node.get_label()}")
        actor = node.get_field("actor")
        if actor:
            lines.append(f"**Actor**: {actor}")
        goal = node.get_field("goal")
        if goal:
            lines.append(f"**Goal**: {goal}")
        context = node.get_field("context")
        if context:
            lines.append(f"**Context**: {context}")
        # Validates references from live graph edges (REQ is parent of JNY).
        # Aggregate assertion targets per source so `Validates: REQ-x-A+B`
        # round-trips instead of degrading to duplicate whole-req refs
        # (mirrors _derive_refs_for_edge_kind in graph/render.py).
        by_source: dict[str, tuple[bool, set[str]]] = {}
        for edge in node.iter_incoming_edges():
            if edge.kind != EdgeKind.VALIDATES:
                continue
            whole, labels = by_source.get(edge.source.id, (False, set()))
            if edge.assertion_targets:
                labels.update(edge.assertion_targets)
            else:
                whole = True
            by_source[edge.source.id] = (whole, labels)
        validates_refs: list[str] = []
        for src in sorted(by_source):
            whole, labels = by_source[src]
            if whole or not labels:
                validates_refs.append(src)
            if labels:
                # The separators are the owning repository's, not constants:
                # a journey citing an assertion writes the same boundary
                # characters a spec file's metadata line writes.
                validates_refs.append(self.resolver.make_assertion_ref(src, sorted(labels)))
        # Implements: REQ-d00287-I
        # A placeholder produces no edge, so re-rendering from edges alone
        # would delete it -- turning a target its author deliberately left
        # open into a journey that validates nothing and never said why.
        validates_refs.extend(node.get_field("validates_placeholders") or [])
        if validates_refs:
            lines.append(f"Validates: {', '.join(validates_refs)}")
        preamble = node.get_field("body_lines", [])
        if preamble:
            lines.append("")
            lines.extend(preamble)
        for section in node.get_field("sections", []):
            lines.append("")
            section_depth = "#" * (section.get("heading_level") or 2)
            lines.append(f"{section_depth} {section['name']}")
            lines.extend(section["content"].splitlines())
        lines.append("")
        # A journey closes on its title, as a requirement does. The
        # identifier form is still read -- it is what the tool used to emit,
        # so it is in files already -- but one form is written, or a file
        # saved twice would alternate between them.
        lines.append(render_end_marker(node.get_label(), None))
        return "\n".join(lines)

    def _journey_bodies_snapshot(self, *nodes: GraphNode | None) -> dict[str, str]:
        """Capture the exact cached body of any USER_JOURNEY among *nodes*.

        Stored in a mutation's before_state so undo restores the journey's
        body byte-for-byte; forward reconciliation canonicalizes, so
        re-reconstructing on undo would not round-trip the original text.
        """
        return {
            node.id: node.get_field("body")
            for node in nodes
            if node is not None and node.kind == NodeKind.USER_JOURNEY
        }

    # Implements: REQ-o00062-G
    def _restore_journey_bodies(self, entry: MutationEntry) -> None:
        """Restore journey bodies captured by _journey_bodies_snapshot."""
        for node_id, body in (entry.before_state.get("journey_bodies") or {}).items():
            node = self._index.get(node_id)
            if node is not None:
                node.set_field("body", body)

    # Implements: REQ-d00131-L
    def _reconcile_journey_bodies(self, *nodes: GraphNode | None) -> None:
        """Refresh the cached body of any USER_JOURNEY among *nodes*.

        Journeys render — and derive their concurrency version — from the
        cached ``body`` field, so every mutation that changes their ID,
        title, or VALIDATES edges must fold the live state back into that
        cache. Otherwise the mutation reports success while the render (and
        the version token) silently keeps the pre-mutation text.
        Implements: REQ-d00131-L, REQ-o00062-K
        """
        for node in nodes:
            if node is not None and node.kind == NodeKind.USER_JOURNEY:
                node.set_field("body", self._reconstruct_journey_body(node))

    def update_journey_field(self, node_id: str, field_name: str, value: str) -> MutationEntry:
        """Update a structured field on a USER_JOURNEY node and reconstruct body.

        Args:
            node_id: The journey node ID.
            field_name: One of 'actor', 'goal', 'context', 'preamble'.
            value: The new field value.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If node_id is not found.
            ValueError: If node is not a USER_JOURNEY or field_name is invalid.
        """
        if node_id not in self._index:
            raise KeyError(f"Node '{node_id}' not found")

        node = self._index[node_id]
        if node.kind != NodeKind.USER_JOURNEY:
            raise ValueError(f"Node '{node_id}' is not a user journey")

        valid_fields = ("actor", "goal", "context", "preamble")
        if field_name not in valid_fields:
            raise ValueError(f"Invalid field '{field_name}', must be one of {valid_fields}")

        old_body = node.get_field("body", "")

        if field_name == "preamble":
            old_value = "\n".join(node.get_field("body_lines", []))
            node.set_field("body_lines", value.splitlines() if value else [])
        else:
            old_value = node.get_field(field_name)
            node.set_field(field_name, value or None)

        new_body = self._reconstruct_journey_body(node)
        node.set_field("body", new_body)

        entry = MutationEntry(
            operation="update_journey_field",
            target_id=node_id,
            before_state={"field": field_name, "value": old_value, "body": old_body},
            after_state={"field": field_name, "value": value, "body": new_body},
        )
        self._mutation_log.append(entry)
        return entry

    def update_journey_section(
        self,
        node_id: str,
        section_name: str,
        new_name: str | None = None,
        new_content: str | None = None,
    ) -> MutationEntry:
        """Update a journey section by name.

        Args:
            node_id: The journey node ID.
            section_name: Name of the section to update.
            new_name: New section header name (None to keep current).
            new_content: New section content (None to keep current).

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If node_id not found.
            ValueError: If not a journey or section not found.
        """
        if node_id not in self._index:
            raise KeyError(f"Node '{node_id}' not found")

        node = self._index[node_id]
        if node.kind != NodeKind.USER_JOURNEY:
            raise ValueError(f"Node '{node_id}' is not a user journey")

        sections = node.get_field("sections", [])
        target = None
        for s in sections:
            if s["name"] == section_name:
                target = s
                break
        if target is None:
            raise ValueError(f"Section '{section_name}' not found in {node_id}")

        old_body = node.get_field("body", "")
        old_name = target["name"]
        old_content = target["content"]

        if new_name is not None:
            target["name"] = new_name
        if new_content is not None:
            target["content"] = new_content

        new_body = self._reconstruct_journey_body(node)
        node.set_field("body", new_body)

        entry = MutationEntry(
            operation="update_journey_section",
            target_id=node_id,
            before_state={"name": old_name, "content": old_content, "body": old_body},
            after_state={
                "name": target["name"],
                "content": target["content"],
                "body": new_body,
            },
        )
        self._mutation_log.append(entry)
        return entry

    def add_journey_section(
        self,
        node_id: str,
        name: str,
        content: str = "",
    ) -> MutationEntry:
        """Append a new section to a journey.

        Args:
            node_id: The journey node ID.
            name: Section header name.
            content: Section content text.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If node_id not found.
            ValueError: If not a journey.
        """
        if node_id not in self._index:
            raise KeyError(f"Node '{node_id}' not found")

        node = self._index[node_id]
        if node.kind != NodeKind.USER_JOURNEY:
            raise ValueError(f"Node '{node_id}' is not a user journey")

        old_body = node.get_field("body", "")
        sections = node.get_field("sections", [])
        new_section = {"name": name, "content": content}
        sections.append(new_section)
        node.set_field("sections", sections)

        new_body = self._reconstruct_journey_body(node)
        node.set_field("body", new_body)

        entry = MutationEntry(
            operation="add_journey_section",
            target_id=node_id,
            before_state={"body": old_body},
            after_state={"name": name, "content": content, "body": new_body},
        )
        self._mutation_log.append(entry)
        return entry

    def delete_journey_section(
        self,
        node_id: str,
        section_name: str,
    ) -> MutationEntry:
        """Remove a section from a journey by name.

        Args:
            node_id: The journey node ID.
            section_name: Name of the section to delete.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If node_id not found.
            ValueError: If not a journey or section not found.
        """
        if node_id not in self._index:
            raise KeyError(f"Node '{node_id}' not found")

        node = self._index[node_id]
        if node.kind != NodeKind.USER_JOURNEY:
            raise ValueError(f"Node '{node_id}' is not a user journey")

        sections = node.get_field("sections", [])
        old_body = node.get_field("body", "")
        removed = None
        new_sections = []
        for s in sections:
            if s["name"] == section_name and removed is None:
                removed = s
            else:
                new_sections.append(s)

        if removed is None:
            raise ValueError(f"Section '{section_name}' not found in {node_id}")

        node.set_field("sections", new_sections)
        new_body = self._reconstruct_journey_body(node)
        node.set_field("body", new_body)

        entry = MutationEntry(
            operation="delete_journey_section",
            target_id=node_id,
            before_state={"name": removed["name"], "content": removed["content"], "body": old_body},
            after_state={"body": new_body},
        )
        self._mutation_log.append(entry)
        return entry

    # ── REMAINDER section mutations ──

    # Implements: REQ-o00062-H
    def update_remainder(
        self,
        node_id: str,
        text: str | None = None,
        heading: str | None = None,
    ) -> MutationEntry:
        """Update text and/or heading of an existing REMAINDER node.

        Args:
            node_id: The REMAINDER node ID.
            text: New text content (None to keep current).
            heading: New heading (None to keep current).

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If node_id not found.
            ValueError: If not a REMAINDER or is a definition_block.
        """
        self._refuse_retired(node_id)
        if heading is not None:
            _refuse_heading_hostile(heading)
        if text is not None:
            _refuse_render_hostile(text, "Section text", headings=False)
        if node_id not in self._index:
            raise KeyError(f"Node '{node_id}' not found")

        node = self._index[node_id]
        if node.kind != NodeKind.REMAINDER:
            raise ValueError(f"Node '{node_id}' is not a REMAINDER")
        if node.get_field("content_type") == "definition_block":
            raise ValueError(f"Cannot edit definition_block node '{node_id}'")

        if text is None and heading is None:
            raise ValueError("At least one of text or heading must be provided")

        parents = [p for p in node.iter_parents() if p.kind == NodeKind.REQUIREMENT]
        if not parents:
            raise ValueError(f"REMAINDER '{node_id}' has no parent requirement")
        parent = parents[0]

        old_text = node.get_field("text", "")
        old_heading = node.get_field("heading", "")
        old_hash = parent.get_field("hash")

        if text is not None:
            node.set_field("text", text)
        if heading is not None:
            node.set_field("heading", heading)
            node._label = heading

        new_hash = self._recompute_requirement_hash(parent)

        entry = MutationEntry(
            operation="update_remainder",
            target_id=node_id,
            before_state={
                "text": old_text,
                "heading": old_heading,
                "parent_id": parent.id,
                "parent_hash": old_hash,
            },
            after_state={
                "text": node.get_field("text", ""),
                "heading": node.get_field("heading", ""),
                "parent_hash": new_hash,
            },
        )
        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-o00062-H
    def add_remainder(
        self,
        req_id: str,
        heading: str,
        text: str,
    ) -> MutationEntry:
        """Create a new REMAINDER node linked to a requirement.

        Args:
            req_id: The parent requirement ID.
            heading: Section heading.
            text: Section text content.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If req_id not found.
            ValueError: If req_id is not a requirement.
        """
        self._refuse_retired(req_id)
        _refuse_heading_hostile(heading)
        _refuse_render_hostile(text, "Section text", headings=False)
        if req_id not in self._index:
            raise KeyError(f"Requirement '{req_id}' not found")

        parent = self._index[req_id]
        if parent.kind != NodeKind.REQUIREMENT:
            raise ValueError(f"Node '{req_id}' is not a requirement")

        old_hash = parent.get_field("hash")

        # Generate unique section ID with m-prefix for mutation-created nodes
        max_counter = -1
        for child in parent.iter_children(edge_kinds={EdgeKind.STRUCTURES}):
            if child.kind == NodeKind.REMAINDER and ":section:m" in child.id:
                suffix = child.id.rsplit(":section:m", 1)[-1]
                try:
                    max_counter = max(max_counter, int(suffix))
                except ValueError:
                    pass
        section_id = f"{req_id}:section:m{max_counter + 1}"

        # Compute render_order as max existing STRUCTURES edge render_order + 1.0
        max_order = -1.0
        for edge in parent.iter_outgoing_edges():
            if edge.kind == EdgeKind.STRUCTURES:
                ro = edge.metadata.get("render_order", -1.0)
                if ro > max_order:
                    max_order = ro
        if max_order < 0:
            max_order = float(
                sum(1 for _ in parent.iter_children(edge_kinds={EdgeKind.STRUCTURES}))
            )
        render_order = max_order + 1.0

        section_node = GraphNode(
            id=section_id,
            kind=NodeKind.REMAINDER,
            label=heading,
        )
        section_node._content = {
            "heading": heading,
            "text": text,
            "order": int(render_order),
            "parse_line": None,
            "parse_end_line": None,
        }

        self._index[section_id] = section_node
        parent.link(section_node, EdgeKind.STRUCTURES)
        for edge in parent.iter_outgoing_edges():
            if edge.kind == EdgeKind.STRUCTURES and edge.target is section_node:
                edge.metadata["render_order"] = render_order
                break

        new_hash = self._recompute_requirement_hash(parent)

        entry = MutationEntry(
            operation="add_remainder",
            target_id=section_id,
            before_state={
                "parent_id": req_id,
                "parent_hash": old_hash,
            },
            after_state={
                "id": section_id,
                "heading": heading,
                "text": text,
                "render_order": render_order,
                "parent_hash": new_hash,
            },
        )
        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-o00062-H
    def delete_remainder(
        self,
        node_id: str,
    ) -> MutationEntry:
        """Remove a REMAINDER node from its parent requirement.

        Args:
            node_id: The REMAINDER node ID.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If node_id not found.
            ValueError: If not a REMAINDER or is a definition_block.
        """
        self._refuse_retired(node_id)
        if node_id not in self._index:
            raise KeyError(f"Node '{node_id}' not found")

        node = self._index[node_id]
        if node.kind != NodeKind.REMAINDER:
            raise ValueError(f"Node '{node_id}' is not a REMAINDER")
        if node.get_field("content_type") == "definition_block":
            raise ValueError(f"Cannot delete definition_block node '{node_id}'")

        parents = [p for p in node.iter_parents() if p.kind == NodeKind.REQUIREMENT]
        if not parents:
            raise ValueError(f"REMAINDER '{node_id}' has no parent requirement")
        parent = parents[0]

        old_hash = parent.get_field("hash")
        old_text = node.get_field("text", "")
        old_heading = node.get_field("heading", "")
        old_order = node.get_field("order", 0)
        old_parse_line = node.get_field("parse_line")

        old_render_order = 0.0
        for edge in parent.iter_outgoing_edges():
            if edge.kind == EdgeKind.STRUCTURES and edge.target is node:
                old_render_order = edge.metadata.get("render_order", 0.0)
                break

        parent.unlink(node)
        del self._index[node_id]

        new_hash = self._recompute_requirement_hash(parent)

        entry = MutationEntry(
            operation="delete_remainder",
            target_id=node_id,
            before_state={
                "parent_id": parent.id,
                "parent_hash": old_hash,
                "text": old_text,
                "heading": old_heading,
                "order": old_order,
                "parse_line": old_parse_line,
                "render_order": old_render_order,
            },
            after_state={
                "parent_hash": new_hash,
            },
        )
        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-o00062-U
    def add_journey(
        self,
        journey_id: str,
        title: str,
        file_id: str,
    ) -> MutationEntry:
        """Create a new USER_JOURNEY node and wire it to a FILE node.

        Args:
            journey_id: The journey ID (e.g., "JNY-LOGIN-01").
            title: The journey title.
            file_id: The FILE node ID to contain this journey.

        Returns:
            MutationEntry recording the operation.

        Raises:
            ValueError: If journey_id already exists.
            KeyError: If file_id is not found.
        """
        # The journey header line is grammar: an id outside its shape makes
        # the whole block loose text on the next parse.
        from elspais.graph.parsers.patterns import JNY_ID_PATTERN

        if not JNY_ID_PATTERN.match(journey_id):
            raise ValueError(
                f"Invalid journey id {journey_id!r}: expected JNY-<descriptor>-<number>"
            )
        _refuse_title_hostile(title)
        if journey_id in self._index:
            raise ValueError(f"Node '{journey_id}' already exists")
        if file_id not in self._index:
            raise KeyError(f"File node '{file_id}' not found")

        file_node = self._index[file_id]
        if file_node.kind != NodeKind.FILE:
            raise ValueError(f"Node '{file_id}' is not a FILE node")

        node = GraphNode(
            id=journey_id,
            kind=NodeKind.USER_JOURNEY,
            label=title,
        )
        node._content = {
            "actor": None,
            "goal": None,
            "context": None,
            "body_lines": [],
            "sections": [],
            "body": f"## {journey_id}: {title}\n\n{render_end_marker(journey_id, None)}",
            "parse_line": 0,
            "parse_end_line": 0,
        }

        self._index[journey_id] = node

        # Wire CONTAINS edge from file to journey
        # Compute render_order as max + 1 of existing children
        max_order = -1.0
        for edge in file_node.iter_outgoing_edges():
            if edge.kind == EdgeKind.CONTAINS:
                ro = edge.metadata.get("render_order", -1.0)
                if ro > max_order:
                    max_order = ro
        file_node.link(node, EdgeKind.CONTAINS)
        # Set render_order on the new edge
        for edge in file_node.iter_outgoing_edges():
            if edge.kind == EdgeKind.CONTAINS and edge.target is node:
                edge.metadata["render_order"] = max_order + 1.0
                break

        entry = MutationEntry(
            operation="add_journey",
            target_id=journey_id,
            before_state={},
            after_state={
                "id": journey_id,
                "title": title,
                "file_id": file_id,
            },
        )
        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-o00062-P
    def delete_journey(self, node_id: str) -> MutationEntry:
        """Delete a USER_JOURNEY node.

        Removes the node from the index, disconnects all edges
        (CONTAINS from FILE, VALIDATES to REQs), and moves to
        _deleted_nodes for delta tracking.

        Args:
            node_id: The journey node ID to delete.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If node_id is not found.
            ValueError: If node is not a USER_JOURNEY.
        """
        if node_id not in self._index:
            raise KeyError(f"Node '{node_id}' not found")

        node = self._index[node_id]
        if node.kind != NodeKind.USER_JOURNEY:
            raise ValueError(f"Node '{node_id}' is not a user journey")

        was_root = node in self._roots

        # Record state before deletion
        _fn = node.file_node()
        source_path = _fn.get_field("relative_path") if _fn else None
        validates_ids = [
            e.source.id for e in node.iter_incoming_edges() if e.kind == EdgeKind.VALIDATES
        ]

        entry = MutationEntry(
            operation="delete_journey",
            target_id=node_id,
            before_state={
                "id": node_id,
                "title": node.get_label(),
                "body": node.get_field("body", ""),
                "actor": node.get_field("actor"),
                "goal": node.get_field("goal"),
                "was_root": was_root,
                "source_path": source_path,
                "validates_ids": validates_ids,
                # Full edge capture so undo can reattach the journey rather
                # than restoring an orphan that renders into no file.
                "parent_edges": [
                    (e.source.id, e.kind.value, dict(e.metadata), list(e.assertion_targets or []))
                    for e in node.iter_incoming_edges()
                ],
                "child_edges": [
                    (e.target.id, e.kind.value, dict(e.metadata), list(e.assertion_targets or []))
                    for e in node.iter_outgoing_edges()
                ],
            },
            after_state={},
        )

        # Remove from index
        self._index.pop(node_id)
        self._deleted_nodes.append(node)

        # Remove from roots if present
        if was_root:
            self._roots = [r for r in self._roots if r.id != node_id]

        # Disconnect from parents (FILE node via CONTAINS)
        for parent in list(node.iter_parents()):
            parent.unlink(node)

        # Disconnect outgoing edges (VALIDATES)
        for child in list(node.iter_children()):
            node.unlink(child)

        self._mutation_log.append(entry)
        return entry

    # Implements: REQ-d00131-L
    def reconstruct_journey_body(self, node_id: str) -> MutationEntry:
        """Reconstruct a journey's body from its structured fields.

        Called after title or edge changes that affect the body text.

        Args:
            node_id: The journey node ID.

        Returns:
            MutationEntry recording the operation.

        Raises:
            KeyError: If node_id not found.
            ValueError: If not a journey.
        """
        if node_id not in self._index:
            raise KeyError(f"Node '{node_id}' not found")

        node = self._index[node_id]
        if node.kind != NodeKind.USER_JOURNEY:
            raise ValueError(f"Node '{node_id}' is not a user journey")

        old_body = node.get_field("body", "")
        new_body = self._reconstruct_journey_body(node)
        node.set_field("body", new_body)

        entry = MutationEntry(
            operation="reconstruct_journey_body",
            target_id=node_id,
            before_state={"body": old_body},
            after_state={"body": new_body},
        )
        self._mutation_log.append(entry)
        return entry

    # ─────────────────────────────────────────────────────────────────────────
    # Comment Delegates (Implements: REQ-d00230-A)
    # ─────────────────────────────────────────────────────────────────────────

    # Implements: REQ-d00230-A
    def iter_comments(self, anchor: str) -> Iterator[CommentThread]:
        """Yield comment threads for an anchor."""
        return self._comment_index.iter_threads(anchor)

    # Implements: REQ-d00230-A
    def comment_count(self, anchor: str) -> int:
        """Count comment threads for an anchor."""
        return self._comment_index.thread_count(anchor)

    # Implements: REQ-d00230-A
    def has_comments(self, anchor: str) -> bool:
        """Check if any comment threads exist for an anchor."""
        return self._comment_index.has_threads(anchor)

    # Implements: REQ-d00230-A
    def iter_orphaned_comments(self) -> Iterator[CommentThread]:
        """Yield orphaned comment threads."""
        return self._comment_index.iter_orphaned()

    # Implements: REQ-d00230-A
    def add_comment_thread(self, thread: CommentThread, source_file: str) -> None:
        """Add a comment thread to the in-memory index."""
        self._comment_index.add_thread(thread, source_file)

    # Implements: REQ-d00230-A
    def find_comment_thread(self, comment_id: str) -> tuple[str, CommentThread] | None:
        """Find a thread containing a comment by its ID.

        Returns (anchor, thread) or None if not found.
        """
        return self._comment_index.find_thread(comment_id)

    # Implements: REQ-d00230-A
    def remove_comment_thread(self, comment_id: str) -> str | None:
        """Remove a thread by its root comment ID from the in-memory index.

        Returns the anchor of the removed thread, or None if not found.
        """
        return self._comment_index.remove_thread(comment_id)

    # Implements: REQ-d00230-A
    def iter_comments_for_card(self, node_id: str) -> Iterator[tuple[str, list[CommentThread]]]:
        """Yield (anchor, threads) pairs for all anchors belonging to a node."""
        for anchor in self._comment_index.iter_all_anchors_for_node(node_id):
            threads = list(self._comment_index.iter_threads(anchor))
            if threads:
                yield anchor, threads

    # Implements: REQ-d00230-A
    def comment_source_file(self, anchor: str) -> str | None:
        """Return the JSONL source file path for an anchor."""
        return self._comment_index.source_file_for(anchor)


class GraphBuilder:
    """Builder for constructing TraceGraph from parsed content.

    Usage:
        builder = GraphBuilder(namespace="REQ")
        for content in parsed_contents:
            builder.add_parsed_content(content)
        graph = builder.build()

    Note on Privileged Access:
        GraphBuilder directly accesses GraphNode._content during construction.
        This is intentional - as the construction layer, GraphBuilder has
        "friend class" privileges to efficiently build node content without
        the overhead of set_field() calls. This pattern is acceptable because:
        1. GraphBuilder is the ONLY external class with this access
        2. Access occurs only during initial construction
        3. Post-construction, all access should use get_field()/set_field()
    """

    # Implements: REQ-d00222-D
    def __init__(
        self,
        *,
        namespace: str,
        repo_root: Path | None = None,
        satellite_kinds: list[str] | None = None,
        resolver: Any,
        project_name: str = "",
        link_results_to_tests: bool = True,
    ) -> None:
        """Initialize the graph builder.

        Args:
            repo_root: Repository root path.
            satellite_kinds: NodeKind values (e.g. ["assertion", "result"])
                that don't count as meaningful children for root/orphan
                classification. Defaults to ASSERTION and RESULT.
            resolver: The identifier grammar of the repository being built.
                Required: every identifier this builder composes — assertion
                ids, expanded multi-assertion references — is spelled with
                the boundary characters this grammar declares, and there is
                no neutral spelling to fall back on. Its namespace must be
                the one passed here; the two describe the same repository.
            namespace: The namespace of the repository whose content this
                graph holds. Required and non-empty: nodes identified by
                source location name their repository, so a graph that
                cannot say which repository it is holding cannot identify
                what is in it. Also attributes ``TermEntry.namespace``.
            project_name: Human-readable repo/project name (from
                ``[project].name`` in config). Used to tag in-repo
                INSTANCE clones with ``template_repo`` so the viewer's
                provenance affordance fires uniformly for both in-repo
                and cross-repo INSTANCE nodes.
            link_results_to_tests: When True (default), a RESULT node
                with a ``test_id`` queues a YIELDS pending link to the
                matching TEST node; an unresolved target becomes a broken
                reference.  Set to False for aggregate/lcov
                result-crediting mode (e.g. Dart/Flutter): RESULT nodes
                are still created and feed ``_compute_cwd_status``, but
                no per-test YIELDS link is created so unmatched test_ids
                never produce broken references.
        """
        self.repo_root = repo_root or Path.cwd()
        if not namespace:
            raise ValueError(
                "GraphBuilder requires the namespace of the repository whose "
                "content it holds: its nodes name that repository in their ids."
            )
        self._namespace = namespace
        if resolver is None:
            raise GrammarUnavailable(
                "GraphBuilder requires the identifier grammar of the repository "
                "whose content it holds: it composes identifiers, and the "
                "characters that bound their parts are configuration."
            )
        resolver_namespace = getattr(getattr(resolver, "config", None), "namespace", "")
        if resolver_namespace != namespace:
            raise ValueError(
                f"GraphBuilder was given the grammar of {resolver_namespace!r} to "
                f"build {namespace!r}. A grammar governs its own repository's "
                f"identifiers alone, so the two name one repository or neither."
            )
        self._project_name = project_name
        self._link_results_to_tests = link_results_to_tests
        self._resolver = resolver
        if satellite_kinds is not None:
            self.satellite_kinds = frozenset(NodeKind(s) for s in satellite_kinds)
        else:
            self.satellite_kinds = _DEFAULT_SATELLITE_KINDS
        self._nodes: dict[str, GraphNode] = {}
        # The fourth element is the verdict dict Task 3's reader attached to
        # the raw item that named this target (empty when the surface that
        # queued the link carries none), consulted only if the target turns
        # out missing when links are resolved.
        self._pending_links: list[
            tuple[str, str, EdgeKind, dict[tuple[str, str], tuple[FaultClass, tuple[str, ...]]]]
        ] = []
        # Implements: REQ-d00269-D
        # self._unbound_refs holds the references of each citation that binds
        # to no test. The build judges each one like any other reference.
        # Consequently, a reference that names nothing is reported. The build
        # creates no edge from any of them (REQ-d00274-H).
        self._unbound_refs: list[
            tuple[str, str, EdgeKind, dict[tuple[str, str], tuple[FaultClass, tuple[str, ...]]]]
        ] = []
        # Implements: REQ-d00254-G
        # Source RESULT->TEST links for test_id-less reporters (e.g. flutter-
        # machine), matched by real source-file path + test() source line rather
        # than test_id. Tuple: (result_id, source_file, line, root_file,
        # root_line); resolved at build() time once every TEST node and its FILE
        # parent exist -- trying (source_file, line) first, then falling back to
        # (root_file or source_file, root_line) for testWidgets() results whose
        # test.line is a framework wrapper. A result recording neither line
        # binds by its recorded name where exactly one TEST carries it
        # (REQ-d00284-E). Any other result binds to every TEST in the file.
        self._pending_source_result_links: list[
            tuple[str, str, int | None, str | None, int | None]
        ] = []
        # Implements: REQ-d00329-G+H
        # File-level RESULT nodes, each with the repo-relative test file it
        # stands for. Each is linked once every per-test result is linked,
        # because it decides only the tests no per-test result reaches.
        self._pending_file_result_links: list[tuple[str, str]] = []
        # Implements: REQ-d00222-A
        self._pending_terms: list[tuple[str, dict]] = []  # (node_id, parsed_data)
        # Implements: REQ-p00014-B
        # (declaring_id, template_id, the verdict dict its reference list carried)
        self._satisfies_links: list[
            tuple[str, str, dict[tuple[str, str], tuple[FaultClass, tuple[str, ...]]]]
        ] = []
        # Detection: broken references
        self._unresolved_references: list[ReferenceFault] = []
        # Implements: REQ-d00272-G
        self._style_findings: list[StyleFinding] = []
        # Implements: REQ-d00272-O
        self._undeclared_relationships: list[UndeclaredRelationship] = []
        # Implements: REQ-d00272-N
        self._identifier_form_findings: list[IdentifierFormFinding] = []
        self._placeholder_findings: list[PlaceholderFinding] = []
        # Implements: REQ-d00241-F
        self._unscanned_keyword_files: list[UnscannedKeywordFile] = []
        # Implements: REQ-d00274-G
        self._unbound_citations: list[UnboundCitation] = []
        # Detection: duplicate REQ IDs across files. Maps the canonical (real)
        # requirement ID -> ordered list of source paths that defined it. First
        # occurrence keeps the real ID; subsequent occurrences get a synthetic
        # ID (see _add_requirement) but their source paths are recorded here.
        self._duplicate_req_ids: dict[str, list[str]] = {}
        # Implements: REQ-d00285-G
        self._ingestion_faults: list[IngestionFault] = []
        # Implements: REQ-d00283-R+S+T+V, REQ-d00311-N
        self._unread_artifacts: list[UnreadArtifact] = []

    # Implements: REQ-d00285-G
    def record_ingestion_fault(
        self,
        path: str,
        stage: str,
        cause: str,
        line: int | None = None,
        target: str | None = None,
        partial: bool = False,
    ) -> None:
        """Record an artifact ingestion reached and could not read in full."""
        _record_ingestion_fault(self._ingestion_faults, path, stage, cause, line, target, partial)

    # Implements: REQ-d00283-R+S+T+V, REQ-d00311-N
    def record_unread_artifact(self, artifact: UnreadArtifact) -> None:
        """Record an artifact a test target names that the build did not read."""
        _record_unread_artifact(self._unread_artifacts, artifact)

    # Implements: REQ-d00241-F
    def record_unscanned_keyword_file(self, path: str, kind: str, keyword: str, line: int) -> None:
        """Record a file the scan declined to read that cites a requirement.

        One file is recorded once. Two scanning kinds may both reach a file
        and both decline it; that is one file the tool passed over, not two,
        and reporting it twice would say the opposite.
        """
        if any(existing.path == path for existing in self._unscanned_keyword_files):
            return
        self._unscanned_keyword_files.append(
            UnscannedKeywordFile(path=path, kind=kind, keyword=keyword, line=line)
        )

    # Implements: REQ-d00128-D
    def register_file_node(self, file_node: GraphNode) -> None:
        """Register a FILE node in the builder's node index.

        FILE nodes are created by factory.py and registered here so they
        appear in the final graph index. They are NOT added to orphan
        candidates — FILE nodes are always parentless but not orphans.

        Args:
            file_node: A GraphNode with kind == NodeKind.FILE.
        """
        self._nodes[file_node.id] = file_node

    # Implements: REQ-d00299-D
    def register_declaration_node(self, node: GraphNode) -> None:
        """Register a configuration DECLARATION node in the builder's index.

        Created by factory.py from the document its FILE node holds and
        registered here so it appears in the final graph index and is
        addressable. It is already linked beneath that FILE node.

        Args:
            node: A GraphNode with kind == NodeKind.DECLARATION.
        """
        self._nodes[node.id] = node

    def _to_relative_path(self, source_id: str) -> str:
        """Convert an absolute source path to a relative path.

        Args:
            source_id: Absolute or relative file path.

        Returns:
            Path relative to repo_root, or the original path if not under repo_root.
        """
        try:
            return str(Path(source_id).relative_to(self.repo_root))
        except ValueError:
            return source_id

    # Implements: REQ-d00128-D
    def add_parsed_content(
        self, content: ParsedContent, file_node: GraphNode | None = None
    ) -> None:
        """Add parsed content to the graph.

        Args:
            content: Parsed content from a parser.
            file_node: Optional FILE node to wire CONTAINS edges from.
        """
        if content.content_type == "requirement":
            self._add_requirement(content)
            # Wire CONTAINS from FILE to REQUIREMENT (top-level)
            if file_node is not None:
                node = self._nodes.get(content.parsed_data.get("id", ""))
                if node:
                    self._wire_contains_edge(file_node, node, content)
        elif content.content_type == "journey":
            self._add_journey(content)
            if file_node is not None:
                node = self._nodes.get(content.parsed_data.get("id", ""))
                if node:
                    self._wire_contains_edge(file_node, node, content)
        elif content.content_type == "code_ref":
            self._add_code_ref(content)
            if file_node is not None:
                source_ctx = getattr(content, "source_context", None)
                source_id = source_ctx.source_id if source_ctx else "code"
                code_id = make_code_id(source_id, content.start_line)
                node = self._nodes.get(code_id)
                if node:
                    self._wire_contains_edge(file_node, node, content)
        elif content.content_type == "test_ref":
            self._add_test_ref(content)
            if file_node is not None:
                # Find the test node that was just created.  Mirror the ID
                # computation in _add_test_ref exactly so we find the right
                # node when function_line differs from start_line (e.g. Dart
                # prescan anchors to the test() call line, not the comment).
                data = content.parsed_data
                source_ctx = getattr(content, "source_context", None)
                source_id = source_ctx.source_id if source_ctx else "test"
                func_name = data.get("function_name")
                class_name = data.get("class_name")
                if func_name:
                    rel_path = self._to_relative_path(source_id)
                    test_id = build_test_id(rel_path, func_name, class_name)
                else:
                    func_line = data.get("function_line", content.start_line)
                    anchor_line = func_line or content.start_line
                    test_id = make_test_id(source_id, anchor_line)
                node = self._nodes.get(test_id)
                if node:
                    self._wire_contains_edge(file_node, node, content)
        elif content.content_type == "test_result":
            self._add_test_result(content)
            if file_node is not None:
                node = self._nodes.get(content.parsed_data.get("id", ""))
                if node:
                    self._wire_contains_edge(file_node, node, content)
        elif content.content_type == "definition_block":
            # Implements: REQ-d00222-A
            self._add_definition_block(content)
            if file_node is not None:
                data = content.parsed_data
                source_ctx = getattr(content, "source_context", None)
                source_path = source_ctx.source_id if source_ctx else ""
                rel_source = self._to_relative_path(source_path) if source_path else source_path
                remainder_id = data.get("id") or make_definition_id(
                    self._namespace, rel_source, content.start_line
                )
                node = self._nodes.get(remainder_id)
                if node:
                    self._wire_contains_edge(file_node, node, content)
        elif content.content_type == "remainder":
            self._add_remainder(content)
            # Wire CONTAINS from FILE to file-level REMAINDER
            if file_node is not None:
                data = content.parsed_data
                source_ctx = getattr(content, "source_context", None)
                source_path = source_ctx.source_id if source_ctx else ""
                rel_source = self._to_relative_path(source_path) if source_path else source_path
                remainder_id = data.get("id") or make_remainder_id(
                    self._namespace, rel_source, content.start_line
                )
                node = self._nodes.get(remainder_id)
                if node:
                    self._wire_contains_edge(file_node, node, content)
        elif content.content_type == "reference_fault":
            # Implements: REQ-d00269-H, REQ-p00019-A
            # No node is created and no CONTAINS edge wired -- the physical
            # line already round-trips via the remainder gatherer. The FILE
            # node is the only anchor available for a fault with no CODE/TEST
            # node of its own (an empty reference list, a trailing separator).
            data = content.parsed_data
            source_id = file_node.id if file_node is not None else data.get("source_id", "")
            self._unresolved_references.append(
                ReferenceFault(
                    source_id=source_id,
                    target_id=data["raw"],
                    edge_kind=data.get("edge_kind") or "",
                    fault_class=data["fault_class"],
                    codes=data["codes"],
                    line=content.start_line,
                )
            )
        elif content.content_type == "style_finding":
            # Implements: REQ-d00272-G
            data = content.parsed_data
            source_id = file_node.id if file_node is not None else data.get("source_id", "")
            self._style_findings.append(
                StyleFinding(source_id=source_id, code=data["code"], line=content.start_line)
            )
        elif content.content_type == "identifier_form_finding":
            # Implements: REQ-d00272-N
            # The relationship was produced; only its spelling is reported,
            # so this joins no bucket that counts references that failed.
            data = content.parsed_data
            source_id = file_node.id if file_node is not None else data.get("source_id", "")
            self._identifier_form_findings.append(
                IdentifierFormFinding(
                    source_id=source_id,
                    text=data["text"],
                    codes=tuple(data["codes"]),
                    line=content.start_line,
                )
            )
        elif content.content_type == "placeholder_declaration":
            # Implements: REQ-d00287-I
            # No relationship was named, so nothing is wired; the declaration
            # is carried so a blank deliberately left stays visible.
            data = content.parsed_data
            source_id = file_node.id if file_node is not None else data.get("source_id", "")
            self._placeholder_findings.append(
                PlaceholderFinding(
                    source_id=source_id,
                    text=data["text"],
                    keyword=data["keyword"],
                    line=content.start_line,
                )
            )
        elif content.content_type == "undeclared_relationship":
            # Implements: REQ-d00272-O
            # No node, no edge: reading an informal citation as a
            # declaration is exactly the inference this vocabulary exists
            # to refuse.  The FILE node anchors it, since the line
            # declared nothing that could carry it.
            data = content.parsed_data
            source_id = file_node.id if file_node is not None else data.get("source_id", "")
            self._undeclared_relationships.append(
                UndeclaredRelationship(
                    source_id=source_id, text=data["text"], line=content.start_line
                )
            )

    # Implements: REQ-d00129-A, REQ-d00129-B, REQ-p00050-E
    def _add_requirement(self, content: ParsedContent) -> None:
        """Add a requirement node and its assertions."""
        data = content.parsed_data
        req_id = data["id"]

        # Cross-file REQ ID collision: when the same canonical ID is defined in
        # two source files, the first definition keeps the real ID and any
        # subsequent definition gets a synthetic ID like ``REQ-X#<file-stem>``.
        # The ``#`` is invalid in all canonical component styles (numeric,
        # camelCase, PascalCase, snake_case, kebab-case), so the synthetic ID
        # cannot collide with a real ID. Both nodes carry their own content,
        # assertions, and parent edges; nothing is merged.
        source_ctx = getattr(content, "source_context", None)
        source_path_raw = source_ctx.source_id if source_ctx else ""
        source_path_rel = self._to_relative_path(source_path_raw) if source_path_raw else ""
        canonical_id = req_id
        is_duplicate_occurrence = False
        if req_id in self._nodes:
            is_duplicate_occurrence = True
            file_stem = Path(source_path_rel).stem if source_path_rel else "dup"
            synthetic_id = f"{req_id}#{file_stem}"
            n = 2
            while synthetic_id in self._nodes:
                synthetic_id = f"{req_id}#{file_stem}__{n}"
                n += 1
            # Guard against a configured ID resolver (e.g. a permissive
            # `component.style = "regex"` pattern) that would accept the
            # synthetic form as a real canonical ID. If that ever happened, a
            # later human-authored ID could collide with the synthetic and
            # disguise itself as a duplicate. Refuse to build with a clear
            # message rather than silently producing wrong duplicate reports.
            if self._resolver.is_valid(synthetic_id):
                raise ValueError(
                    f"Cannot disambiguate duplicate REQ ID {canonical_id!r}: "
                    f"the configured ID resolver accepts the synthetic form "
                    f"{synthetic_id!r} as a real ID. Tighten the configured "
                    f"`component.style` pattern so it cannot match a '#' "
                    f"character, or resolve the source-file collision."
                )
            data["id"] = synthetic_id
            req_id = synthetic_id

        if is_duplicate_occurrence:
            entry = self._duplicate_req_ids.setdefault(canonical_id, [])
            if not entry:
                first_node = self._nodes.get(canonical_id)
                first_source = first_node.get_field("source_file", "") if first_node else ""
                if first_source:
                    entry.append(first_source)
            if source_path_rel:
                entry.append(source_path_rel)

        # Create requirement node
        node = GraphNode(
            id=req_id,
            kind=NodeKind.REQUIREMENT,
            label=data.get("title", ""),
        )
        # Implements: REQ-p00014-C
        # Implements: REQ-d00129-C
        # Implements: REQ-d00131-B
        node._content = {
            "level": data.get("level"),
            "status": data.get("status"),
            "hash": data.get("hash"),
            "changelog": data.get("changelog", []),
            "stereotype": Stereotype.CONCRETE,
            "parse_line": content.start_line,
            "parse_end_line": content.end_line,
            # Store reference lists for render protocol
            "implements_refs": data.get("implements", []),
            "refines_refs": data.get("refines", []),
            "satisfies_refs": data.get("satisfies", []),
            # Implements: REQ-d00252-A
            "integrates_refs": data.get("integrates", []),
            # Implements: REQ-d00272-K
            # The raw items the reader refused. They stay in
            # ``integrates_refs`` so rendering returns the author's own text
            # unchanged, and are named here so the federation pass wires no
            # relationship for an item whose verdict already withheld one.
            "integrates_refused": sorted(
                {
                    raw
                    for (kw, raw), verdict in (data.get("reference_verdicts") or {}).items()
                    if kw == EdgeKind.INTEGRATES.value and reader_refused(verdict)
                }
            ),
            "heading_level": data.get("heading_level", 2),
            "assertions_heading_level": data.get("assertions_heading_level"),
            "changelog_heading_level": data.get("changelog_heading_level"),
            # Track source file path so a subsequent collision can record where
            # this (first) definition came from.
            "source_file": source_path_rel,
        }
        if is_duplicate_occurrence:
            node._content["is_duplicate"] = True
            node._content["original_id"] = canonical_id
        # Extract rationale from sections for format validation (require_rationale)
        for section in data.get("sections", []):
            if section.get("heading", "").lower() == "rationale":
                node._content["rationale"] = section.get("content", "")
                break
        self._nodes[req_id] = node

        # Collect all children (assertions + sections) with line numbers,
        # then add in document order so iter_children() yields document order.
        children_with_lines: list[tuple[int, GraphNode]] = []

        # Create assertion nodes
        for assertion in data.get("assertions", []):
            assertion_id = self._resolver.make_assertion_id(req_id, assertion["label"])
            assertion_line = assertion.get("line", content.start_line)
            # Implements: REQ-p00002-E
            # A directive at the head of the text is read here, once, and
            # recorded on the node -- every later reader asks the node rather
            # than re-reading the prose. The label carries the CANONICAL
            # spelling, so a recognized directive written in any admitted case
            # renders in the one form; text carrying no directive, or one the
            # tool does not recognize, is stored exactly as authored.
            assertion_text = canonical_assertion_text(assertion["text"])
            assertion_node = GraphNode(
                id=assertion_id,
                kind=NodeKind.ASSERTION,
                label=assertion_text,
            )
            assertion_node._content = {
                "label": assertion["label"],
                "parse_line": assertion_line,
                "parse_end_line": None,
                **directive_fields(assertion_text),
            }
            self._nodes[assertion_id] = assertion_node
            children_with_lines.append((assertion_line, assertion_node))

        # Create REMAINDER child nodes from non-normative sections
        # Each section (preamble, Rationale, Notes, etc.) becomes its own node
        # so that the requirement can be reconstructed from the graph.
        _has_list_spacing_fix = False
        for idx, section in enumerate(data.get("sections", [])):
            section_id = f"{req_id}:section:{idx}"
            section_line = section.get("line", content.start_line)
            section_text = section["content"]
            canonical_text = _canonicalize_list_spacing(section_text)
            if canonical_text != section_text:
                _has_list_spacing_fix = True
                section_text = canonical_text
            section_node = GraphNode(
                id=section_id,
                kind=NodeKind.REMAINDER,
                label=section["heading"],
            )
            section_node._content = {
                "heading": section["heading"],
                "text": section_text,
                "order": idx,
                "parse_line": section_line,
                "parse_end_line": None,
                "content_line": section.get("content_line", section_line),
            }
            # Preserve heading style for assertion sub-headings (* ** _ hash)
            if "heading_style" in section:
                section_node._content["heading_style"] = section["heading_style"]
            # Preserve heading_level for section depth canonicalization (REQ-d00250-A)
            if "heading_level" in section:
                section_node._content["heading_level"] = section["heading_level"]
            # Implements: REQ-d00132-O
            # Text that follows a definition list inside a section continues
            # that section; it renders below the definition list, not under a
            # second heading.
            if section.get("continuation"):
                section_node._content["continuation"] = True
            self._nodes[section_id] = section_node
            children_with_lines.append((section_line, section_node))

        # Implements: REQ-d00222-A
        # Create REMAINDER children from definition blocks in requirement preamble/sections
        for def_idx, defn in enumerate(data.get("definitions", [])):
            def_id = f"{req_id}:def:{def_idx}"
            def_line = defn.get("line", content.start_line)
            def_node = GraphNode(
                id=def_id,
                kind=NodeKind.REMAINDER,
                label=defn.get("term", ""),
            )
            def_node._content = {
                "text": format_definition_block(defn),
                "content_type": "definition_block",
                "term": defn.get("term", ""),
                "definition": defn.get("definition", ""),
                "collection": defn.get("collection", False),
                "indexed": defn.get("indexed", True),
                "parse_line": def_line,
                "parse_end_line": None,
            }
            self._nodes[def_id] = def_node
            children_with_lines.append((def_line, def_node))
            self._pending_terms.append((def_id, defn))

        # Add children in document order (sorted by line number)
        # Implements: REQ-d00128-F
        children_with_lines.sort(key=lambda x: x[0])
        for line_num, child_node in children_with_lines:
            edge = node.link(child_node, EdgeKind.STRUCTURES)
            edge.metadata = {"render_order": float(line_num)}

        # Mark node dirty for any condition that would change the file on save
        parse_dirty_reasons: list[str] = []
        if data.get("has_redundant_refs"):
            parse_dirty_reasons.append("duplicate_refs")
        # Check for consecutive assertions without blank-line separators
        assertions_data = data.get("assertions", [])
        if len(assertions_data) >= 2:
            for i in range(len(assertions_data) - 1):
                a_line = assertions_data[i].get("line", 0)
                a_lines = len(assertions_data[i].get("text", "").split("\n"))
                b_line = assertions_data[i + 1].get("line", 0)
                if b_line <= a_line + a_lines:
                    parse_dirty_reasons.append("assertion_spacing")
                    break
        if _has_list_spacing_fix:
            parse_dirty_reasons.append("list_spacing")
        stored_hash = data.get("hash")
        if stored_hash:
            from elspais.graph.render import compute_hash_for_node

            computed = compute_hash_for_node(node)
            if computed and stored_hash != computed:
                parse_dirty_reasons.append("stale_hash")

        # Section header depth validation
        # Implements: REQ-d00250-B, REQ-d00250-C
        req_depth = data.get("heading_level", 2)
        min_child_depth = req_depth + 1
        has_section_block = False
        section_too_shallow = False

        # Assertions block
        assertions_d = data.get("assertions_heading_level")
        if assertions_d is not None:
            has_section_block = True
            if assertions_d < min_child_depth:
                section_too_shallow = True

        # Changelog block
        changelog_d = data.get("changelog_heading_level")
        if changelog_d is not None:
            has_section_block = True
            if changelog_d < min_child_depth:
                section_too_shallow = True

        # Named sections and hash sub-headings (entries in data["sections"])
        # Note: preamble has no header so it isn't included in `sections` from
        # the transformer with a meaningful heading_level — but its dict has
        # heading="preamble"; skip it defensively.
        effective_assertions_depth = (
            min(max(assertions_d, min_child_depth), 6)
            if assertions_d is not None
            else min(min_child_depth, 6)
        )
        for sec in data.get("sections", []):
            if sec.get("heading") == "preamble":
                continue
            sec_style = sec.get("heading_style")
            sec_d = sec.get("heading_level")
            if sec_d is None:
                continue
            if sec_style is None:
                # Named section directly under the requirement.
                has_section_block = True
                if sec_d < min_child_depth:
                    section_too_shallow = True
            elif sec_style == "hash":
                # Hash sub-heading inside the assertion block; parent is the
                # (effective) assertions header.
                if sec_d < effective_assertions_depth + 1:
                    section_too_shallow = True

        # H6 ceiling: if req+1 would exceed 6 AND the req has any section
        # block, the situation is unfixable.
        unfixable = has_section_block and min_child_depth > 6

        if section_too_shallow and not unfixable:
            parse_dirty_reasons.append("section_header_depth")

        if parse_dirty_reasons:
            node._content["parse_dirty"] = True
            node._content["parse_dirty_reasons"] = parse_dirty_reasons

        if unfixable:
            existing = node._content.get("parse_unfixable_reasons", [])
            node._content["parse_unfixable_reasons"] = existing + ["section_header_depth_unfixable"]

        # Queue implements/refines links for later resolution. The verdict
        # dict Task 3's reader carried for this requirement's reference
        # lists rides along, so a malformed or duplicated item is classified
        # the same way here as in a code or test annotation (REQ-d00272-K).
        req_verdicts = data.get("reference_verdicts") or {}
        for impl_ref in data.get("implements", []):
            self._pending_links.append((req_id, impl_ref, EdgeKind.IMPLEMENTS, req_verdicts))

        for refine_ref in data.get("refines", []):
            self._pending_links.append((req_id, refine_ref, EdgeKind.REFINES, req_verdicts))

        # Implements: REQ-p00014-B, REQ-d00272-K
        # The verdict its item carried rides along exactly as it does for
        # Implements and Refines: a Satisfies target reads through the one
        # reader, so a malformed or repeated item is classified the same way
        # here as under any other keyword.
        for sat_ref in data.get("satisfies", []):
            self._satisfies_links.append((req_id, sat_ref, req_verdicts))

        # Implements: REQ-d00252, REQ-d00272-K
        # An Integrates item the reader refused is reported here, under the
        # class the reader reached. Its target is resolved by the federation
        # pass rather than by pending-link resolution, so without this the
        # refusal reaches no surface at all.
        for (kw, raw), verdict in req_verdicts.items():
            if kw != EdgeKind.INTEGRATES.value or not reader_refused(verdict):
                continue
            fault_class, codes = verdict
            self._unresolved_references.append(
                ReferenceFault(
                    source_id=req_id,
                    target_id=raw,
                    edge_kind=EdgeKind.INTEGRATES.value,
                    fault_class=fault_class,
                    codes=codes,
                )
            )

        # Implements: REQ-d00287-I
        # Kept on the node as well as reported: a placeholder produces no
        # edge, and a metadata line re-rendered from edges alone would
        # delete the author's declared blank.
        node.set_field("reference_placeholders", list(data.get("reference_placeholders") or []))
        for declared, keyword in data.get("reference_placeholders") or []:
            self._placeholder_findings.append(
                PlaceholderFinding(
                    source_id=node.id,
                    text=declared,
                    keyword=keyword,
                    line=content.start_line,
                )
            )

        # Implements: REQ-p00014-E
        # Author-declared TEMPLATE marker: stamp the REQ and its assertions
        # so the parser-only Stereotype is correct before subtree-cloning runs.
        if data.get("template"):
            node.set_field("stereotype", Stereotype.TEMPLATE)
            for _line_num, child_node in children_with_lines:
                if child_node.kind == NodeKind.ASSERTION:
                    child_node.set_field("stereotype", Stereotype.TEMPLATE)

    # Implements: REQ-d00256-A
    def _add_journey(self, content: ParsedContent) -> None:
        """Add a user journey node."""
        data = content.parsed_data
        journey_id = data["id"]

        node = GraphNode(
            id=journey_id,
            kind=NodeKind.USER_JOURNEY,
            label=data.get("title", ""),
        )
        node._content = {
            "actor": data.get("actor"),
            "goal": data.get("goal"),
            "context": data.get("context"),
            "body": content.raw_text,
            "body_lines": data.get("body_lines", []),
            "sections": data.get("sections", []),
            # The depth the journey was authored at. The parser reads it; a
            # node that did not carry it is re-rendered at a fixed depth, so
            # saving a journey moved its heading.
            "heading_level": data.get("heading_level"),
            # Implements: REQ-d00288-C, REQ-d00288-D
            # What the author wrote where the validation targets go. An
            # absent line and one whose targets name nothing this estate
            # holds both leave no edge, and only these say which happened.
            "validates_declared": data.get("validates_declared", False),
            "validates_placeholders": list(data.get("validates_placeholders") or []),
            "parse_line": content.start_line,
            "parse_end_line": content.end_line,
        }
        self._nodes[journey_id] = node

        # Implements: REQ-d00287-I
        for declared in node.get_field("validates_placeholders") or []:
            self._placeholder_findings.append(
                PlaceholderFinding(
                    source_id=journey_id,
                    text=declared,
                    keyword="validates",
                    line=content.start_line,
                )
            )

        # Implements: REQ-d00256-A
        # Create one STEP node per numbered step in the ## Steps section,
        # linked from the journey via STRUCTURES edges (read-only; never rendered).
        step_children: list[tuple[int, GraphNode]] = []
        for step in data.get("steps", []):
            step_id = make_step_id(journey_id, step["n"])
            step_node = GraphNode(
                id=step_id,
                kind=NodeKind.STEP,
                label=step["text"],
            )
            step_node._content = {
                "n": step["n"],
                "label": str(step["n"]),
                "parse_line": step["line"],
                "parse_end_line": None,
            }
            self._nodes[step_id] = step_node
            step_children.append((step["line"], step_node))

        step_children.sort(key=lambda x: x[0])
        for line_num, step_node in step_children:
            edge = node.link(step_node, EdgeKind.STRUCTURES)
            edge.metadata = {"render_order": float(line_num)}

        # Queue validates links for later resolution. Same verdict-threading
        # as a requirement's Implements/Refines (REQ-d00272-K): a journey's
        # Validates: is read through the same reader, so it is classified
        # the same way.
        jny_verdicts = data.get("reference_verdicts") or {}
        for addr_ref in data.get("validates", []):
            self._pending_links.append((journey_id, addr_ref, EdgeKind.VALIDATES, jny_verdicts))

        # Implements: REQ-p00014-V, REQ-p00014-R
        # A declaration outside the metadata produced no relationship. Saying
        # so is the whole point of refusing to read it: a journey that
        # validates less than its author wrote must not look like a journey
        # that validated everything.
        for section_name, declared in data.get("misplaced_validates", []):
            where = f'section "{section_name}"' if section_name else "a section"
            self._unresolved_references.append(
                ReferenceFault(
                    source_id=journey_id,
                    target_id=declared,
                    edge_kind="validates",
                    fault_class=FaultClass.FORBIDDEN,
                    diagnostic=(
                        f"declared in {where} rather than in the journey's "
                        f"metadata, so it validates nothing. Move the "
                        f"declaration up to the metadata, beside Actor and Goal."
                    ),
                )
            )

    # Implements: REQ-d00254-D
    def _add_code_ref(self, content: ParsedContent) -> None:
        """Add code reference nodes.

        Stores function_name and class_name from the parser's pre-scan
        context on each CODE node. This metadata enables TEST→CODE
        linking by function name matching.
        """
        data = content.parsed_data
        source_ctx = getattr(content, "source_context", None)
        source_id = source_ctx.source_id if source_ctx else "code"

        func_name = data.get("function_name")
        class_name = data.get("class_name")
        # Whether a citation sits in a function is the pre-scan's answer to
        # give, and it gives 0 where it found none. Defaulting to the
        # citation's own line invents an enclosing function one line long,
        # which reads downstream exactly like a real one and costs the
        # citation the block of code it precedes.
        func_line = data.get("function_line", 0)

        # Build a descriptive label that includes function context
        if func_name and class_name:
            label = f"Code: {class_name}.{func_name} at {source_id}:{content.start_line}"
        elif func_name:
            label = f"Code: {func_name} at {source_id}:{content.start_line}"
        else:
            label = f"Code at {source_id}:{content.start_line}"

        all_refs = [(ref, EdgeKind.IMPLEMENTS) for ref in data.get("implements", [])] + [
            (ref, EdgeKind.VERIFIES) for ref in data.get("verifies", [])
        ]
        forbidden = data.get("forbidden") or []
        verdicts = data.get("reference_verdicts") or {}

        def _ensure_code_node() -> str:
            code_id = make_code_id(source_id, content.start_line)
            if code_id not in self._nodes:
                node = GraphNode(
                    id=code_id,
                    kind=NodeKind.CODE,
                    label=label,
                )
                # Implements: REQ-d00129-C
                node.set_field("parse_line", content.start_line)
                node.set_field("parse_end_line", content.end_line)
                # Implements: REQ-d00131-F
                # Store raw comment text for render protocol
                node.set_field("raw_text", content.raw_text)
                # Store function context for TEST→CODE linking
                if func_name:
                    node.set_field("function_name", func_name)
                if class_name:
                    node.set_field("class_name", class_name)
                if func_line:
                    node.set_field("function_line", func_line)
                func_end_line = data.get("function_end_line", 0)
                if func_end_line:
                    node.set_field("function_end_line", func_end_line)
                self._nodes[code_id] = node
            return code_id

        for ref, edge_kind in all_refs:
            code_id = _ensure_code_node()
            self._pending_links.append((code_id, ref, edge_kind, verdicts))

        # Implements: REQ-d00272-J
        # A keyword a code file may not use is read, not passed over: the
        # relationship it would have declared is refused and reported,
        # anchored to the same CODE node an admitted keyword would use.
        if forbidden:
            code_id = _ensure_code_node()
            self._unresolved_references.extend(
                self._forbidden_keyword_faults(
                    code_id,
                    data.get("forbidden_keyword", ""),
                    forbidden,
                    verdicts,
                    "code",
                )
            )

    # Implements: REQ-d00274-G, REQ-d00274-H
    def _add_test_ref(self, content: ParsedContent) -> None:
        """Add test reference nodes.

        Uses canonical test IDs when function/class context is available
        from the parser. Falls back to line-based IDs for references
        outside of functions.
        """
        data = content.parsed_data
        source_ctx = getattr(content, "source_context", None)
        source_id = source_ctx.source_id if source_ctx else "test"

        # Compute relative path for canonical IDs
        func_name = data.get("function_name")
        class_name = data.get("class_name")
        func_line = data.get("function_line", content.start_line)

        if func_name:
            # Canonical ID: test:relative_path::ClassName::function_name
            rel_path = self._to_relative_path(source_id)
            test_id = build_test_id(rel_path, func_name, class_name)
            label = f"{class_name}::{func_name}" if class_name else func_name
            source_line = func_line
        else:
            # Fallback: line-based ID keyed on the owning unit's line when a
            # prescan supplied one (e.g. Dart test() call line), else the ref line.
            # func_line==0 is text_prescan's "no function context" sentinel;
            # in that case fall back to the comment's own line so each ref
            # gets a distinct id (the pre-843a571d behaviour).
            anchor_line = func_line or content.start_line
            test_id = make_test_id(source_id, anchor_line)
            label = f"Test at {source_id}:{anchor_line}"
            source_line = anchor_line

        # The parser says whether this citation found a test. False is its
        # answer and nothing else's: a citation the parser never judged (a
        # test function emitted by the unlinked-test pass, a name-carried
        # reference) leaves the key absent and is bound by construction.
        # Implements: REQ-d00329-F+J
        # A citation bound to its file, in a file whose target's exit status
        # is the file's result, is credited as a citation bound to a test:
        # the file's result reaches it.
        binds_to_file = bool(data.get("binds_to_file"))
        binds_to_test = binds_to_file or data.get("binds_to_test") is not False

        if test_id not in self._nodes:
            node = GraphNode(
                id=test_id,
                kind=NodeKind.TEST,
                label=label,
            )
            # Implements: REQ-d00129-C
            node.set_field("parse_line", source_line)
            node.set_field("parse_end_line", content.end_line)
            # Implements: REQ-d00131-G
            # Store raw comment text for render protocol
            node.set_field("raw_text", content.raw_text)
            # Implements: REQ-d00332-H
            # function_end_line records the last line of the declaration. A
            # group of tests is one such declaration. If a result binds to a
            # test inside the group, then the result also reaches the group.
            extent_end = data.get("function_end_line") or 0
            if extent_end > source_line:
                node.set_field("function_end_line", extent_end)
            # Implements: REQ-d00284-E
            # The name the test's runner records for it, where the scan could
            # read one. A result recording no source line binds by it.
            if data.get("test_name"):
                node.set_field("test_name", data["test_name"])
            # Implements: REQ-d00274-G
            # The node is still built, because the comment is still a line of
            # the file and has to render back out where it was written. What
            # it does not get is the relationship below.
            if not binds_to_test:
                node.set_field("binds_to_test", False)
            # Implements: REQ-d00329-F
            if binds_to_file:
                node.set_field("binds_to_file", True)
            self._nodes[test_id] = node
        elif content.raw_text:
            # Implements: REQ-d00131-G
            # A test cited from a second place in its file holds that comment
            # too, under the line it starts on: the file is written back from
            # what its nodes hold, so a comment held nowhere would be lost.
            node = self._nodes[test_id]
            further = dict(node.get_field("further_citations") or {})
            further[content.start_line] = content.raw_text
            node.set_field("further_citations", further)

        verdicts = data.get("reference_verdicts") or {}
        refs = data.get("verifies", [])
        if not binds_to_test:
            # Implements: REQ-d00274-H
            # No result can ever reach a node standing where no test was
            # declared, so an edge from here would credit the assertions as
            # tested and leave them permanently short of passing. The
            # citation is recorded instead of counted -- unconditionally,
            # because what a citation credits is not a matter of how loudly
            # the project asked to hear about it.
            for val_ref in refs:
                self._unbound_refs.append((test_id, val_ref, EdgeKind.VERIFIES, verdicts))
            if refs:
                self._unbound_citations.append(
                    UnboundCitation(
                        path=self._to_relative_path(source_id),
                        line=content.start_line,
                        keyword=_keyword_as_written(content.raw_text),
                        targets=tuple(refs),
                        node_id=test_id,
                        refused=frozenset(
                            item for keyword, item in verdicts if keyword == EdgeKind.VERIFIES.value
                        ),
                    )
                )
        else:
            for val_ref in refs:
                self._pending_links.append((test_id, val_ref, EdgeKind.VERIFIES, verdicts))

        # Implements: REQ-d00272-J
        # A keyword a test file may not use (anything but Verifies) is read,
        # not passed over: the relationship it would have declared is
        # refused and reported.  This code attaches no function context here,
        # even where one is available. If it attached one, then the
        # function's line would count as "emitted". Consequently, the third
        # pass would not give the test function its own node.
        forbidden = data.get("forbidden") or []
        if forbidden:
            self._unresolved_references.extend(
                self._forbidden_keyword_faults(
                    test_id,
                    data.get("forbidden_keyword", ""),
                    forbidden,
                    verdicts,
                    "test",
                )
            )

    # Implements: REQ-d00254-I
    def _add_test_result(self, content: ParsedContent) -> None:
        """Add a test result node.

        Creates a RESULT node and queues a YIELDS edge to the
        referenced TEST node (via test_id). Does NOT auto-create TEST
        nodes — if test_id doesn't exist at link resolution time, it
        becomes a broken reference (same as Implements: REQ-nonexistent).

        TEST nodes are created by the TestParser scanning actual test files.
        """
        data = content.parsed_data
        result_id = data["id"]
        test_id = data.get("test_id")  # e.g., "test:path::Class::func"
        # Create a readable label from test name and class
        test_name = data.get("name", "")
        classname = data.get("classname", "")
        # Extract just the class name from dotted path
        # e.g., "TestGraphBuilder" from "tests.core.test_builder.TestGraphBuilder"
        short_class = classname.split(".")[-1] if classname else ""
        label = f"{short_class}::{test_name}" if short_class else test_name

        source_ctx = getattr(content, "source_context", None)
        source_path = data.get("source_path") or (source_ctx.source_id if source_ctx else None)

        node = GraphNode(
            id=result_id,
            kind=NodeKind.RESULT,
            label=label,
        )
        node._content = {
            "status": data.get("status"),
            "test_id": test_id,
            "duration": data.get("duration"),
            "name": test_name,
            "classname": classname,
            "message": data.get("message"),
            # Implements: REQ-d00322-M
            # What the test printed, where its reporter carries it.
            "output": data.get("output"),
            "parse_line": content.start_line,
            "parse_end_line": content.end_line,
            "source_path": source_path,
            "source_file": data.get("source_file") or source_path,
            "match": data.get("match", "aggregate"),
            "line": data.get("line"),
            "root_line": data.get("root_line"),
            "root_file": data.get("root_file"),
            # Implements: REQ-d00294-G
            "runner_file": data.get("runner_file"),
            "carried": data.get("carried", False),
            # Implements: REQ-d00323-T
            # Why the results of this result's target are carried by the
            # commit their run executed at. Empty for results produced at the
            # commit the report describes.
            "carried_reason": data.get("carried_reason", ""),
            # Implements: REQ-d00323-L+M
            # The run that executed the test of a Retained Result, and why a
            # later run retained it. Absent for every other result.
            "retained_from": data.get("retained_from"),
            "retained_reason": data.get("retained_reason"),
            "target": data.get("target"),
            # Results-file provenance: where this result was RECORDED
            # (e.g. junit.xml path + <testcase> line), distinct from
            # source_path/source_file which name the test's source.
            "result_file": data.get("result_file"),
            "result_line": data.get("result_line"),
            # Implements: REQ-d00294-C+F
            # The environment this result record was written in, where the target
            # declared where to read one. It is a field of its own and never
            # part of the label, so a test whose results carry no environment
            # is named exactly as it was before.
            "environment": data.get("environment"),
            # Implements: REQ-d00284-C
            # Why a recorded name picked out no single test, and what it did
            # pick out, so a result that binds to nothing can be reported
            # rather than silently contributing no verdict.
            "name_match": data.get("name_match"),
            "name_candidates": data.get("name_candidates"),
            # Implements: REQ-d00327-G
            # The origin this result's relative paths were read from, and the
            # path it binds through where that names no test file scanned for
            # its target, so a result binding to nothing can say why.
            "path_origin": data.get("path_origin"),
            "unscanned_path": data.get("unscanned_path"),
        }
        self._nodes[result_id] = node

        # Queue edge to parent TEST node if test_id is provided.
        # In aggregate result-crediting mode (link_results_to_tests=False)
        # the RESULT node exists to feed _compute_cwd_status but no
        # per-test YIELDS link is created -- unmatched test_ids must not
        # become broken references (applies only when default link mode is
        # enabled).
        if test_id and self._link_results_to_tests and data.get("match") != "aggregate":
            # Implements: REQ-d00127-E
            self._pending_links.append((result_id, test_id, EdgeKind.YIELDS, {}))
        elif data.get("match") == "file" and self._link_results_to_tests:
            # Implements: REQ-d00329-G+H
            source_file = node.get_field("source_file")
            if source_file:
                self._pending_file_result_links.append((result_id, source_file))
        elif data.get("match") == "source" and self._link_results_to_tests:
            # Implements: REQ-d00254-G
            # Source-matching reporters (e.g. flutter-machine) emit no test_id;
            # they match RESULT->TEST by real source-file path + test() source
            # line. Queue (result_id, source_file, line) resolved once all
            # TEST/FILE nodes exist (see build()): line-precise when it
            # resolves, file-granular fallback otherwise.
            source_file = node.get_field("source_file")
            if source_file:
                self._pending_source_result_links.append(
                    (
                        result_id,
                        source_file,
                        data.get("line"),
                        data.get("root_file"),
                        data.get("root_line"),
                    )
                )

    # Implements: REQ-d00222-A
    def _add_definition_block(self, content: ParsedContent) -> None:
        """Add a definition block as a REMAINDER node with content_type field."""
        data = content.parsed_data
        source_ctx = getattr(content, "source_context", None)
        source_path = source_ctx.source_id if source_ctx else ""

        rel_source = self._to_relative_path(source_path) if source_path else source_path
        remainder_id = data.get("id") or make_definition_id(
            self._namespace, rel_source, content.start_line
        )
        text = content.raw_text or ""

        node = GraphNode(
            id=remainder_id,
            kind=NodeKind.REMAINDER,
            label=data.get("term", text[:50]),
        )
        node._content = {
            "text": text,
            "content_type": "definition_block",
            "term": data.get("term", ""),
            "definition": data.get("definition", ""),
            "collection": data.get("collection", False),
            "indexed": data.get("indexed", True),
            "parse_line": content.start_line,
            "parse_end_line": content.end_line,
        }
        self._nodes[remainder_id] = node
        self._pending_terms.append((remainder_id, data))

    # Implements: REQ-d00129-C
    def _add_remainder(self, content: ParsedContent) -> None:
        """Add a remainder/unclaimed content node."""
        data = content.parsed_data
        source_ctx = getattr(content, "source_context", None)
        source_path = source_ctx.source_id if source_ctx else ""

        # Use provided ID or generate from source location (repo-relative to
        # keep generated artifacts stable across worktrees).
        rel_source = self._to_relative_path(source_path) if source_path else source_path
        remainder_id = data.get("id") or make_remainder_id(
            self._namespace, rel_source, content.start_line
        )
        text = data.get("text", content.raw_text or "")

        node = GraphNode(
            id=remainder_id,
            kind=NodeKind.REMAINDER,
            label=text[:50] + "..." if len(text) > 50 else text,
        )
        node._content = {
            "text": text,
            "parse_line": content.start_line,
            "parse_end_line": content.end_line,
        }
        self._nodes[remainder_id] = node

    # Implements: REQ-d00128-D, REQ-d00128-E
    def _wire_contains_edge(
        self, file_node: GraphNode, content_node: GraphNode, content: ParsedContent
    ) -> None:
        """Wire a CONTAINS edge from a FILE node to a top-level content node.

        Sets edge metadata with start_line, end_line, and render_order.
        Uses start_line as render_order so that elements are rendered in
        their original file position regardless of parser execution order.

        Args:
            file_node: The FILE parent node.
            content_node: The content node to link.
            content: The parsed content (for line range info).
        """
        edge = file_node.link(content_node, EdgeKind.CONTAINS)
        edge.metadata = {
            "start_line": content.start_line,
            "end_line": content.end_line,
            "render_order": float(content.start_line),
        }

    # Implements: REQ-d00081-D+G
    def _expand_multi_assertion(self, target_id: str) -> list[str]:
        """Expand a multi-assertion reference into its individual references.

        REQ-p00001-A+B+C -> [REQ-p00001-A, REQ-p00001-B, REQ-p00001-C]

        Which characters divide a component from its first label, and one
        label from the next, is the repository's grammar to say — reading
        them off the string instead would find whichever of them the
        component happens to contain.
        """
        return _expand_multi_assertion(self._resolver, target_id)

    # Implements: REQ-p00014-R
    def _resolution_class(self, target_id: str) -> FaultClass:
        """Which class an item that read but did not resolve reached.

        A label that names no assertion of a requirement that exists is a
        different finding from a requirement nothing holds: the first is
        always the author's, the second may be a sibling that has not
        authored it yet.  Reporting the later class than the reference
        reached would describe a defect the author does not have.
        """
        split = self._resolver.split_assertion_ref(target_id)
        if split is not None and split[0] in self._nodes:
            return FaultClass.UNKNOWN_ASSERTION
        return FaultClass.UNKNOWN_REQUIREMENT

    # Implements: REQ-d00252-K
    def _fault_verdict(
        self,
        target_id: str,
        keyword: str,
        verdicts: dict[tuple[str, str], tuple[FaultClass, tuple[str, ...]]],
    ) -> tuple[FaultClass, tuple[str, ...]]:
        """The class and codes for *target_id*, from its parsed verdict or
        resolution.

        A verdict Task 3's reader carried (grammar-level: the item never
        matched any member's identifier) always wins when present; an item
        that matched but names a node this graph does not hold falls back to
        ``_resolution_class``, since no grammar-level verdict exists for it
        (REQ-d00269-G reads a multi-assertion item's expanded labels
        individually, and only the whole item's raw text is ever a verdict
        key).

        Prose accompanies an answer only where the input determines it.  A
        cause is already named by the code, the file and the line the
        reference was written on, and that code's documented meaning
        (REQ-d00252-K), and all three reach every surface; a sentence
        guessing at a defect would add a fourth naming that the input does
        not support.  ``_fault_diagnostic`` is therefore keyed on the codes
        and stays silent for the fallback path, where an item that parsed
        perfectly and is simply absent has no defect to describe.
        """
        if (keyword, target_id) in verdicts:
            return verdicts[(keyword, target_id)]
        return self._resolution_class(target_id), ()

    # Implements: REQ-d00272-O, REQ-d00269-F
    def _fault_diagnostic(self, target_id: str, codes: tuple[str, ...]) -> str:
        """What to tell the author about a reference that produced nothing.

        Only what the codes determine. A separator defect is answered by the
        separators this repository configures, which the author cannot read
        off the failing line; content the grammar could not account for is
        answered by naming both halves of the item, since the codes and the
        verbatim text never say where one ends and the other begins
        (REQ-d00272-O). An item that is the identifier of a copy a
        ``Satisfies:`` made is answered by the original the copy was made
        from (REQ-d00272-T). Everything else gets nothing rather than a guess.
        """
        # Implements: REQ-d00272-T
        # The graph holds the copy under exactly this text, so the input
        # determines the original.
        if FaultCode.NOT_AN_IDENTIFIER in codes:
            copy_name = copy_name_diagnostic(target_id, self._nodes.get(target_id))
            if copy_name:
                return copy_name
        assertions = getattr(getattr(self._resolver, "config", None), "assertions", None)
        if assertions is None:
            return ""
        configured = (
            f"This repository writes an *Assertion* label after "
            f"{assertions.separator!r} and joins two labels with "
            f"{assertions.multi_separator!r}."
        )
        if FaultCode.WRONG_ASSERTION_SEPARATOR in codes or FaultCode.WRONG_MULTI_SEPARATOR in codes:
            return configured
        if FaultCode.IDENTIFIER_WITH_TRAILING_TEXT in codes:
            split = self._resolver.opening_reference(target_id)
            if split is None or not split[1]:
                return ""
            found, trailing = split
            return (
                f"Read {found!r} and then {trailing.strip()!r}, which no "
                f"identifier accounts for. {configured}"
            )
        return ""

    # Implements: REQ-d00272-A, REQ-d00272-J
    def _forbidden_keyword_faults(
        self,
        source_id: str,
        keyword: str,
        targets: list[str],
        verdicts: dict[tuple[str, str], tuple[FaultClass, tuple[str, ...]]],
        file_kind: str,
    ) -> list[ReferenceFault]:
        """The faults a keyword *file_kind* may not use produces for *targets*.

        ``FORBIDDEN`` is the last stage of reading, and an item only arrives
        there by having read: the keyword refuses a relationship the item
        successfully named.  An item that never read stopped earlier and
        carries its own verdict, which is reported instead -- stamping the
        refusal on it would report a later stage than reading reached
        (REQ-d00272-A) and describe it as resolving, which it did not.

        The verdict is looked up against the item as written, before any
        multi-*Assertion* expansion: the reader keys a verdict by the whole
        item's raw text, and an expanded label is not that key.
        """
        faults: list[ReferenceFault] = []
        for raw_target in targets:
            if (keyword, raw_target) in verdicts:
                fault_class, codes = verdicts[(keyword, raw_target)]
                faults.append(
                    ReferenceFault(
                        source_id=source_id,
                        target_id=raw_target,
                        edge_kind=keyword,
                        fault_class=fault_class,
                        codes=codes,
                    )
                )
                continue
            for expanded in self._expand_multi_assertion(raw_target):
                faults.append(
                    ReferenceFault(
                        source_id=source_id,
                        target_id=expanded,
                        edge_kind=keyword,
                        fault_class=FaultClass.FORBIDDEN,
                        diagnostic=(
                            f"'{keyword.capitalize()}:' is not a valid keyword in "
                            f"a {file_kind} file; the declaration is refused."
                        ),
                    )
                )
        return faults

    # Implements: REQ-p00014-B, REQ-p00014-C, REQ-d00069-H, REQ-p00014-L
    def _instantiate_satisfies_templates(self) -> None:
        """Clone template subtrees for each Satisfies declaration.

        Sub-pass 1: Mark template nodes as stereotype=TEMPLATE.
        Sub-pass 2: Clone subtrees with composite IDs and INSTANCE edges.
        """
        if not self._satisfies_links:
            return

        # Collect all template roots first (a template may be referenced
        # by multiple declaring reqs)
        template_roots: dict[str, list[str]] = {}  # template_id -> [declaring_ids]
        # Implements: REQ-d00272-K
        # An item its reader already refused never reaches template lookup:
        # its verdict decided it binds nothing, and finding the node anyway
        # would return the relationship the verdict withheld. It is reported
        # under the class the reader reached, not the resolution-stage one.
        #
        # One entry per refused ITEM, not per (declaring, target) pair: the
        # commonest reason an item is refused is that it repeats a sibling,
        # and every instance of a repeat is reported. Keyed by the pair, the
        # instances would collapse into the one report that keeping the first
        # instance already produces -- the silence this assertion exists to
        # remove.
        refused_items: list[tuple[str, str, FaultClass, tuple[str, ...]]] = []
        # Implements: REQ-p00014-Q, REQ-d00328-A
        # A multi-assertion item names each of its *Assertions*, as it does
        # under every other keyword.
        satisfies_links: list[tuple[str, str]] = []
        for declaring_id, raw_target, verdicts in self._satisfies_links:
            refused = verdicts.get((EdgeKind.SATISFIES.value, raw_target))
            if reader_refused(refused):
                assert refused is not None
                refused_items.append((declaring_id, raw_target, refused[0], refused[1]))
                continue
            for template_id in self._expand_multi_assertion(raw_target):
                satisfies_links.append((declaring_id, template_id))
                template_roots.setdefault(template_id, []).append(declaring_id)

        # Sub-pass 1: Validate template-marker on each Satisfies target.
        # Implements: REQ-p00014-F, REQ-p00014-G
        # Composite targets (containing INSTANCE_SEPARATOR) are deferred to
        # sub-pass 2 — their INSTANCE may be cloned by a sibling satisfier
        # later in this same call.
        for template_id in list(template_roots.keys()):
            template_node = self._nodes.get(template_id)
            # Implements: REQ-p00017-H
            # A retired *Assertion* is held but is not a target: a Satisfies
            # naming one is reported as naming an *Assertion* that does not
            # exist, as a reference by any other keyword is.
            if template_node is not None and assertion_is_retired(template_node):
                template_node = None
            if not template_node:
                if INSTANCE_SEPARATOR in template_id:
                    # Defer to sub-pass 2; the INSTANCE may yet be cloned.
                    continue
                # Genuinely missing — record a plain broken-ref and skip clone.
                # Implements: REQ-d00328-G
                for declaring_id in template_roots[template_id]:
                    self._unresolved_references.append(
                        ReferenceFault(
                            source_id=declaring_id,
                            target_id=template_id,
                            edge_kind=EdgeKind.SATISFIES.value,
                            fault_class=self._resolution_class(template_id),
                        )
                    )
                template_roots[template_id] = []
                continue
            # Implements: REQ-p00014-G, REQ-d00328-G
            # A target the matrix refuses is reported and not cloned, so no
            # INSTANCE subtree is made against a node that is not a template.
            # The verdict depends on the target alone, so every declaring
            # requirement receives the same one.
            matrix_faults = [
                fault
                for declaring_id in template_roots[template_id]
                if (fault := satisfies_target_fault(template_node, declaring_id, template_id))
                is not None
            ]
            if matrix_faults:
                self._unresolved_references.extend(matrix_faults)
                template_roots[template_id] = []

        # Sub-pass 2: Clone & link. Skip any satisfies-link whose template was
        # rejected in sub-pass 1 (template_roots[t] emptied). A composite
        # target names a copy, so it is judged only once the copies the other
        # targets make exist.
        cloneable_links = [(d, t) for d, t in satisfies_links if template_roots.get(t)]
        for composite in (False, True):
            # Every target of one declaring requirement is copied in one
            # call, so the copy holds what the targets ask of it together.
            targets_of: dict[str, list[GraphNode]] = {}
            for declaring_id, template_id in cloneable_links:
                if (INSTANCE_SEPARATOR in template_id) != composite:
                    continue
                template_node = self._nodes.get(template_id)
                # Implements: REQ-p00017-H
                if template_node is not None and assertion_is_retired(template_node):
                    template_node = None
                declaring_node = self._nodes.get(declaring_id)
                if not template_node or not declaring_node:
                    # Composite that still doesn't resolve after cloning
                    # passes -- genuinely broken.
                    # Implements: REQ-d00328-G
                    if not template_node and composite:
                        self._unresolved_references.append(
                            ReferenceFault(
                                source_id=declaring_id,
                                target_id=template_id,
                                edge_kind=EdgeKind.SATISFIES.value,
                                fault_class=self._resolution_class(template_id),
                            )
                        )
                    continue
                # Implements: REQ-p00014-G, REQ-d00328-G
                # A composite target resolves only once a sibling satisfier
                # has cloned it, so it is judged here rather than in
                # sub-pass 1.
                matrix_fault = satisfies_target_fault(template_node, declaring_id, template_id)
                if matrix_fault is not None:
                    self._unresolved_references.append(matrix_fault)
                    continue
                targets = targets_of.setdefault(declaring_id, [])
                if template_node not in targets:
                    targets.append(template_node)

            # The copy of a requirement target is the subtree rooted at it:
            # the target with its *Assertions*, plus every template that
            # refines a member, recursively, with theirs. An *Assertion*
            # target copies its requirement holding that *Assertion* and the
            # templates refining it. Every original lives in this
            # repository, which the copies name.
            # Implements: REQ-d00129-C, REQ-d00128-J, REQ-d00128-K, REQ-p00014-M
            # Implements: REQ-d00328-A+B+C+D
            for declaring_id, targets in targets_of.items():
                instantiate_subtree(
                    targets,
                    self._nodes[declaring_id],
                    lambda orig_id, declaring_id=declaring_id: self._resolver.build_instance_id(
                        declaring_id, orig_id
                    ),
                    lambda _orig: (self._project_name, True),
                    self._nodes,
                )

        # Implements: REQ-d00272-K+T
        # Reported once every copy exists, so an item naming a copy made in
        # this same pass is answered by the original it was made from.
        for declaring_id, template_id, fault_class, codes in refused_items:
            self._unresolved_references.append(
                ReferenceFault(
                    source_id=declaring_id,
                    target_id=template_id,
                    edge_kind=EdgeKind.SATISFIES.value,
                    fault_class=fault_class,
                    codes=codes,
                    diagnostic=self._fault_diagnostic(template_id, codes),
                )
            )

    # Implements: REQ-p00014-B, REQ-p00014-G
    def _preresolve_template_refines(self) -> set[tuple[str, str, str]]:
        """Link every template-to-template REFINES before instantiation.

        A ``Refines:`` declared by a template-marked requirement against a
        template-marked target is the edge that forms a template subtree,
        and a ``Satisfies:`` declaration clones the subtree, so these edges
        are needed before any clone is made. Every other pending link waits:
        the validation matrix judges them against INSTANCE nodes that do
        not exist until instantiation. An item the reader refused, a target
        that does not resolve, and a retired *Assertion* are all left to the
        main resolution loop, which reports them under the class they
        reached.

        Returns the ``(source, target, kind)`` triples that became edges so
        the main loop links and judges none of them a second time.
        """
        linked: set[tuple[str, str, str]] = set()
        for source_id, raw_target, edge_kind, verdicts in self._pending_links:
            if edge_kind != EdgeKind.REFINES:
                continue
            if (edge_kind.value, raw_target) in verdicts:
                continue
            source = self._nodes.get(source_id)
            if (
                source is None
                or source.kind != NodeKind.REQUIREMENT
                or source.get_field("stereotype") != Stereotype.TEMPLATE
            ):
                continue
            for target_id in self._expand_multi_assertion(raw_target):
                target = self._nodes.get(target_id)
                if target is None or assertion_is_retired(target):
                    continue
                if target.get_field("stereotype") != Stereotype.TEMPLATE:
                    continue
                self._link_resolved(source, target, edge_kind)
                linked.add((source_id, target_id, edge_kind.value))
        return linked

    @staticmethod
    def _link_resolved(source: GraphNode, target: GraphNode, edge_kind: EdgeKind) -> None:
        """Create the edge a resolved reference declares.

        The cited node holds the edge to the citing one. A reference naming
        an *Assertion* is held by the *Assertion*'s requirement with the
        label recorded on the edge, so the citing node appears under the
        requirement with an *Assertion* badge rather than under the
        *Assertion* node itself.
        """
        if target.kind == NodeKind.ASSERTION:
            parent_reqs = [p for p in target.iter_parents() if p.kind == NodeKind.REQUIREMENT]
            if parent_reqs:
                assertion_label = target.get_field("label", "")
                parent_reqs[0].link(
                    source,
                    edge_kind,
                    assertion_targets=[assertion_label] if assertion_label else None,
                )
                return
        target.link(source, edge_kind)

    # Implements: REQ-d00254-G, REQ-d00256
    def _step_scope_tests(self, result_node: GraphNode, source_file: str) -> list[GraphNode]:
        """Resolve a source-matched RESULT to its step's verifying TEST(s).

        A journey-step testcase name embeds the step id (``<journey>/N``,
        e.g. ``… › JNY-ENROLL-01/1: reach …``). When exactly one distinct
        step id is present and resolves to a STEP node, return that step's
        VERIFIES targets (TEST nodes) whose FILE matches the result's
        ``source_file`` — the precise binding that makes each step show only
        its own result. Returns [] when no unambiguous step binding exists
        (caller falls through to location/file scope).
        """
        from elspais.graph.parsers.patterns import JOURNEY_REF_PATTERN

        text = f"{result_node.get_field('classname') or ''} {result_node.get_field('name') or ''}"
        step_ids = {ref for ref in JOURNEY_REF_PATTERN.findall(text) if "/" in ref}
        if len(step_ids) != 1:
            return []
        step = self._nodes.get(next(iter(step_ids)))
        if step is None or step.kind is not NodeKind.STEP:
            return []
        tests: list[GraphNode] = []
        for edge in step.iter_edges_by_kind(EdgeKind.VERIFIES):
            test_node = edge.target  # target = the verifying test
            if test_node.kind is not NodeKind.TEST:
                continue
            file_node = test_node.file_node()
            rel = file_node.get_field("relative_path") if file_node else None
            if rel == source_file:
                tests.append(test_node)
        return tests

    # Implements: REQ-p00017-H
    def build(self) -> TraceGraph:
        """Build the final TraceGraph.

        Resolves all pending links and identifies root nodes.
        Also detects orphaned nodes and broken references.

        Returns:
            Complete TraceGraph with detection data populated.
        """
        # Template subtrees are formed by template-to-template REFINES edges,
        # and a Satisfies: declaration clones the subtree, so those edges
        # must exist before instantiation while every other link waits for
        # the INSTANCE nodes the validation matrix judges against.
        preresolved = self._preresolve_template_refines()
        self._instantiate_satisfies_templates()

        # Expand multi-assertion references before resolving. Salvage
        # reaches inside a multi-assertion item the same as anywhere else
        # (REQ-d00269-G): each label is resolved on its own, so A+Z binds A
        # and reports only Z. But a verdict keyed on the item's whole raw
        # text (REQ-d00269-G: only the raw item is ever a verdict key) is
        # not only present when nothing about it matched at all --
        # DUPLICATE_ITEM is a verdict on an item that matched perfectly
        # (REQ-d00272-K), and ``_resolver.parse()`` succeeds on it, same as
        # any other duplicate. Expanding a verdicted item would scatter that
        # verdict across labels the reader never computed one for and lose
        # it entirely -- the expanded labels don't match the raw-text
        # verdict key, so they would fall through to ordinary node lookup
        # and bind. A verdicted item is therefore kept whole, unexpanded, so
        # its one verdict resolves to one link that reports (or refuses to
        # bind) the item exactly as the reader classified it.
        expanded_links: list[
            tuple[str, str, EdgeKind, dict[tuple[str, str], tuple[FaultClass, tuple[str, ...]]]]
        ] = []
        # expanded_links places the references of each unbound citation after
        # every other reference. This pass judges them and links none of them.
        judge_only_from = 0
        for pending in (self._pending_links, self._unbound_refs):
            judge_only_from = len(expanded_links)
            for source_id, target_id, edge_kind, verdicts in pending:
                if (edge_kind.value, target_id) in verdicts:
                    expanded_links.append((source_id, target_id, edge_kind, verdicts))
                    continue
                for resolved_target in self._expand_multi_assertion(target_id):
                    expanded_links.append((source_id, resolved_target, edge_kind, verdicts))

        # Resolve pending links. Track which (source, target, kind) refs
        # actually became edges so the stored ref fields can be re-scoped to
        # unresolved leftovers afterwards (REQ-d00132-F, REQ-d00132-G).
        resolved_refs: set[tuple[str, str, str]] = set(preresolved)
        for index, (source_id, target_id, edge_kind, verdicts) in enumerate(expanded_links):
            if (source_id, target_id, edge_kind.value) in preresolved:
                # A template-to-template REFINES edge already landed before
                # instantiation; it is neither linked nor judged again.
                continue
            source = self._nodes.get(source_id)
            # A verdict Task 3's reader carried for this raw item (an
            # unmatched item's grammar-level class, or a repeated target's
            # DUPLICATE_ITEM) already answers whether it may bind -- and the
            # answer is always no. Node lookup must not override that: a
            # duplicate's raw text is a real reference's own spelling (that
            # is what makes it a duplicate rather than a typo), so
            # ``self._nodes.get(target_id)`` finds the real node and would
            # bind it were this check skipped (REQ-d00272-K).
            target = (
                None if (edge_kind.value, target_id) in verdicts else self._nodes.get(target_id)
            )
            # A retired *Assertion* does not exist for *Traceability*
            # purposes, so a reference naming it is treated exactly as a
            # reference to an *Assertion* that was never written: it binds
            # nothing and is reported. The node itself stays -- it renders,
            # it hashes, and its label stays allocated -- but it is not a
            # target. Dropping the target here rather than at lookup is what
            # keeps those three true.
            if target is not None and assertion_is_retired(target):
                target = None

            if source and target and index >= judge_only_from:
                # This reference resolves, but its citation binds to no test.
                # The reference is valid and credits nothing (REQ-d00274-H).
                continue
            if source and target:
                # Implements: REQ-p00014-G
                # The validation matrix is applied BEFORE the edge is created,
                # so the graph never holds an edge it also reports as a fault.
                matrix_fault = stereotype_matrix_fault(
                    source, target, source_id, target_id, edge_kind
                )
                if matrix_fault is not None:
                    self._unresolved_references.append(matrix_fault)
                    continue
                if edge_kind in (EdgeKind.IMPLEMENTS, EdgeKind.REFINES) and target.kind in (
                    NodeKind.USER_JOURNEY,
                    NodeKind.STEP,
                ):
                    # Journeys and steps are verification targets only; rejecting
                    # Implements/Refines here prevents invalid traceability edges.
                    self._unresolved_references.append(
                        ReferenceFault(
                            source_id=source_id,
                            target_id=target_id,
                            edge_kind=edge_kind.value,
                            fault_class=FaultClass.FORBIDDEN,
                            diagnostic=(
                                "Journeys and steps are only valid as "
                                "`Verifies:` targets, not Implements/Refines."
                            ),
                        )
                    )
                    continue

                self._link_resolved(source, target, edge_kind)
                resolved_refs.add((source_id, target_id, edge_kind.value))

            elif source and not target:
                # Broken reference: target doesn't exist. Consult the
                # verdict Task 3's reader carried for this item first; only
                # an item no grammar accounted for has one, so a target that
                # matched but names no node here falls back to the
                # resolution-stage decision (REQ-p00014-R).
                fault_class, codes = self._fault_verdict(target_id, edge_kind.value, verdicts)
                self._unresolved_references.append(
                    ReferenceFault(
                        source_id=source_id,
                        target_id=target_id,
                        edge_kind=edge_kind.value,
                        fault_class=fault_class,
                        codes=codes,
                        diagnostic=self._fault_diagnostic(target_id, codes),
                    )
                )

        # Implements: REQ-d00254-G
        # Resolve source RESULT->TEST links. These reporters (e.g. flutter-
        # machine) carry no test_id, so each result is wired by source path,
        # most-precise scope first:
        #   step-scope: the testcase name embeds a journey-step id
        #     (``<journey>/N``); bind to the TEST(s) that VERIFIES that STEP
        #     in the same source file, match_scope="step". Needs no line attr.
        #   test-scope: the single TEST at (source_file, line), with
        #     match_scope="test". Each test gets its own credit. Every TEST
        #     whose declaration holds that test also links (a group of tests).
        #     A result recording no line names its test by its full name
        #     instead, and binds only where exactly one TEST in the file has
        #     that name (REQ-d00284-B+E+F).
        #   file-scope: every TEST in the same file, with match_scope="file".
        #     This result names no test. Consequently, it credits nothing.
        # An unmatched file links nothing (no broken reference, unlike test_id
        # resolution). Done before orphan/root classification so RESULT nodes
        # count as YIELDS-parented, exactly like test_id-based YIELDS edges.
        if self._pending_source_result_links:
            tests_by_file: dict[str, list[GraphNode]] = {}
            tests_by_file_line: dict[tuple[str, int], GraphNode] = {}
            tests_by_file_name: dict[tuple[str, str], list[GraphNode]] = {}
            extents_by_file: dict[str, list[GraphNode]] = {}
            for candidate in self._nodes.values():
                if candidate.kind is not NodeKind.TEST:
                    continue
                file_node = candidate.file_node()
                rel = file_node.get_field("relative_path") if file_node else None
                if not rel:
                    continue
                tests_by_file.setdefault(rel, []).append(candidate)
                pl = candidate.get_field("parse_line")
                if pl:
                    tests_by_file_line[(rel, pl)] = candidate
                full_name = candidate.get_field("test_name")
                if full_name:
                    tests_by_file_name.setdefault((rel, full_name), []).append(candidate)
                if candidate.get_field("function_end_line"):
                    extents_by_file.setdefault(rel, []).append(candidate)
            for (
                result_id,
                source_file,
                line,
                root_file,
                root_line,
            ) in self._pending_source_result_links:
                result_node = self._nodes.get(result_id)
                if result_node is None:
                    continue
                # Attempt 0: step-scope match via the step id embedded in the
                # testcase name (REQ-d00254-G / REQ-d00256).
                step_tests = self._step_scope_tests(result_node, source_file)
                if step_tests:
                    for test_node in step_tests:
                        test_node.link(result_node, EdgeKind.YIELDS)
                    result_node.set_field("match_scope", "step")
                    continue
                # Attempt 1: primary (source_file, line) match
                target = tests_by_file_line.get((source_file, line)) if line is not None else None
                if target is None and root_line is not None:
                    # Attempt 2: root fallback for testWidgets() whose test.line
                    # is a framework wrapper line (REQ-d00254-G).
                    target = tests_by_file_line.get((root_file or source_file, root_line))
                if line is None and root_line is None:
                    # Implements: REQ-d00284-B+C+E+F
                    # Attempt 3: a result that records no line names its test
                    # by its full name. It binds at test scope only where
                    # exactly one TEST in its file carries that name.
                    # Otherwise it binds through its file alone and credits
                    # nothing. Where the scan reads the names of the file's
                    # tests, the result records what its name picked out, so
                    # the report can say whether it was no test or several,
                    # even where no test in the file has a full name.
                    named = tests_by_file_name.get(
                        (source_file, result_node.get_field("name") or ""), []
                    )
                    if len(named) == 1:
                        target = named[0]
                    elif tests_by_file.get(source_file) and reads_test_names(source_file):
                        result_node.set_field("name_match", "ambiguous" if named else "unmatched")
                        result_node.set_field("name_candidates", sorted(t.id for t in named))
                if target is not None:
                    target.link(result_node, EdgeKind.YIELDS)
                    result_node.set_field("match_scope", "test")
                    # Implements: REQ-d00332-H
                    # A runner reports the tests inside a group. It never
                    # reports the group itself. Consequently, a citation on
                    # the group takes its verdict from the results of its tests.
                    test_line = target.get_field("parse_line")
                    for holder in extents_by_file.get(source_file, ()):
                        if holder is not target and (
                            holder.get_field("parse_line")
                            < test_line
                            <= holder.get_field("function_end_line")
                        ):
                            holder.link(result_node, EdgeKind.YIELDS)
                else:
                    for test_node in tests_by_file.get(source_file, ()):
                        test_node.link(result_node, EdgeKind.YIELDS)
                    result_node.set_field("match_scope", "file")

        # Implements: REQ-d00329-G+H+J
        # A file-level result decides each test in its file that no per-test
        # result reaches, and each citation bound to the file itself. Every
        # per-test result is linked above, so a test holding one keeps its
        # own verdict, and a group holding such a test counts as reached.
        if self._pending_file_result_links:
            from elspais.graph.annotators import result_names_no_test

            tests_in_file: dict[str, list[GraphNode]] = {}
            for candidate in self._nodes.values():
                if candidate.kind is not NodeKind.TEST:
                    continue
                file_node = candidate.file_node()
                rel = file_node.get_field("relative_path") if file_node else None
                if rel:
                    tests_in_file.setdefault(rel, []).append(candidate)

            def _reached_per_test(test_node: GraphNode) -> bool:
                return any(
                    result.kind is NodeKind.RESULT
                    and result.get_field("match") != "file"
                    and not result_names_no_test(result)
                    for result in test_node.iter_children(edge_kinds={EdgeKind.YIELDS})
                )

            undecided = {
                rel: [t for t in tests if not _reached_per_test(t)]
                for rel, tests in tests_in_file.items()
            }
            for result_id, source_file in self._pending_file_result_links:
                result_node = self._nodes.get(result_id)
                if result_node is None:
                    continue
                for test_node in undecided.get(source_file, ()):
                    test_node.link(result_node, EdgeKind.YIELDS)

        # Implements: REQ-d00132-F, REQ-d00132-G
        # Re-scope the stored implements/refines fields to unresolved
        # leftovers only. Refs that became edges are stripped — the render
        # derives them from the live edges, so edge mutations (including
        # deleting the LAST edge of a kind) are reflected in the output.
        # Refs that never resolved stay stored so a rewrite cannot silently
        # delete an author's broken reference. Multi-assertion refs keep
        # only their unresolved expansions.
        for node in self._nodes.values():
            if node.kind != NodeKind.REQUIREMENT:
                continue
            for ref_kind, field_name in (
                (EdgeKind.IMPLEMENTS, "implements_refs"),
                (EdgeKind.REFINES, "refines_refs"),
            ):
                stored_refs = node.get_field(field_name)
                if not stored_refs:
                    continue
                leftovers = [
                    expanded
                    for ref in stored_refs
                    for expanded in self._expand_multi_assertion(ref)
                    if (node.id, expanded, ref_kind.value) not in resolved_refs
                ]
                node.set_field(field_name, leftovers)

        # Implements: REQ-d00071-A, REQ-d00071-B
        # Compute orphan candidates from graph structure instead of tracking
        # incrementally. A content node (not FILE, REMAINDER, ASSERTION) is an
        # orphan candidate if it has no content-level parent edges — i.e. no
        # incoming IMPLEMENTS, REFINES, VERIFIES, VALIDATES, or YIELDS edges.
        # CONTAINS edges (from FILE nodes) don't count as content-level links.
        # Roots: parentless REQUIREMENTs (always), or other parentless nodes
        #        with at least one meaningful (non-satellite) child.
        # Orphans: parentless non-REQUIREMENT nodes without meaningful children.
        # Implements: REQ-d00128-I
        roots = []
        orphaned_ids: set[str] = set()
        for node_id, node in self._nodes.items():
            standing = _parentless_standing(node, self.satellite_kinds)
            if standing == "root":
                roots.append(node)
            elif standing == "orphan":
                orphaned_ids.add(node_id)

        graph = TraceGraph(
            repo_root=self.repo_root,
            satellite_kinds=self.satellite_kinds,
            _resolver=self._resolver,
            _namespace=self._namespace,
        )
        graph._roots = roots
        graph._index = dict(self._nodes)
        graph._orphaned_ids = orphaned_ids
        graph._unresolved_references = list(self._unresolved_references)
        graph._style_findings = list(self._style_findings)
        graph._undeclared_relationships = list(self._undeclared_relationships)
        graph._identifier_form_findings = list(self._identifier_form_findings)
        graph._placeholder_findings = list(self._placeholder_findings)
        graph._unscanned_keyword_files = list(self._unscanned_keyword_files)
        graph._unbound_citations = list(self._unbound_citations)
        graph._duplicate_req_ids = {k: list(v) for k, v in self._duplicate_req_ids.items()}
        graph._ingestion_faults = list(self._ingestion_faults)
        graph._unread_artifacts = list(self._unread_artifacts)

        # Implements: REQ-d00222-A, REQ-d00222-B
        # Populate _terms from pending definition data, resolving defined_in
        for node_id, data in self._pending_terms:
            node = self._nodes.get(node_id)
            if not node:
                continue
            # Resolve defined_in: walk up to nearest REQUIREMENT or FILE ancestor
            defined_in = ""
            if node:
                for ancestor in node.ancestors():
                    if ancestor.kind == NodeKind.REQUIREMENT:
                        defined_in = ancestor.id
                        break
                    if ancestor.kind == NodeKind.FILE:
                        defined_in = ancestor.id
                        break
            ref_fields = data.get("reference_fields", {})
            entry = TermEntry(
                term=data.get("term", ""),
                definition=data.get("definition", ""),
                collection=data.get("collection", False),
                indexed=data.get("indexed", True),
                defined_in=defined_in,
                defined_at_line=data.get("line", 0),
                namespace=self._namespace,
                is_reference=data.get("is_reference", False),
                reference_fields=ref_fields,
                reference_term=data.get("reference_term", ""),
                reference_source=data.get("reference_source", ""),
                definition_hash=compute_definition_hash(
                    data.get("definition", ""),
                    reference_fields=ref_fields or None,
                ),
            )
            graph._terms.add(entry)

        return graph
