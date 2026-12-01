"""Test helpers for black-box graph testing.

This module provides factories and string conversion helpers for testing
the graph through observable output rather than internal state.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from elspais.graph import GraphNode
from elspais.graph.builder import GraphBuilder, TraceGraph
from elspais.graph.GraphNode import FileType, NodeKind, make_file_id
from elspais.graph.parsers import ParsedContent
from elspais.graph.relations import EdgeKind

# The namespace helper-built graphs declare. A structural id names the
# repository holding the node, so a helper that builds one has to say which
# repository it is standing in; tests that look an id up by hand build it
# with this same constant through ``make_file_id``.
HELPER_NAMESPACE = "REQ"

# === Constants ===


def make_node_with_file(
    node_id: str,
    kind: NodeKind,
    label: str = "",
    path: str = "spec/test.md",
    line: int = 1,
    end_line: int | None = None,
    repo: str | None = None,
    file_node: GraphNode | None = None,
) -> GraphNode:
    """Create a GraphNode with a FILE parent and parse_line fields.

    This replaces the old pattern of ``GraphNode(..., source=SourceLocation(...))``.
    Creates a FILE node and wires a CONTAINS edge from FILE to the content node.
    If ``file_node`` is provided, reuses it instead of creating a new one.

    Returns the content node (not the FILE node).
    """
    node = GraphNode(id=node_id, kind=kind, label=label)
    node.set_field("parse_line", line)
    node.set_field("parse_end_line", end_line)

    # Create or reuse FILE node for this path
    if file_node is None:
        file_id = make_file_id(HELPER_NAMESPACE, path)
        file_node = GraphNode(id=file_id, kind=NodeKind.FILE, label=Path(path).name)
        file_node.set_field("file_type", FileType.SPEC)
        file_node.set_field("relative_path", path)
        file_node.set_field("absolute_path", f"/repo/{path}")
        file_node.set_field("repo", repo)

    file_node.link(node, EdgeKind.CONTAINS)
    return node


def wire_file_parent(
    node: GraphNode,
    path: str = "spec/test.md",
    line: int = 1,
    end_line: int | None = None,
    repo: str | None = None,
    graph: TraceGraph | None = None,
) -> GraphNode:
    """Wire an existing node to a FILE parent (for test migration).

    Creates a FILE node, sets parse_line/parse_end_line on the content node,
    and wires a CONTAINS edge. Optionally registers the FILE node in a graph index.

    Returns the FILE node (not the content node).
    """
    node.set_field("parse_line", line)
    node.set_field("parse_end_line", end_line)

    file_id = make_file_id(HELPER_NAMESPACE, path)
    # Check if FILE already exists in graph index
    existing = graph._index.get(file_id) if graph else None
    if existing and existing.kind == NodeKind.FILE:
        file_node = existing
    else:
        file_node = GraphNode(id=file_id, kind=NodeKind.FILE, label=Path(path).name)
        file_node.set_field("file_type", FileType.SPEC)
        file_node.set_field("relative_path", path)
        file_node.set_field("absolute_path", f"/repo/{path}")
        file_node.set_field("repo", repo)
        if graph is not None:
            graph._index[file_id] = file_node

    file_node.link(node, EdgeKind.CONTAINS)
    return file_node


VALID_LEVELS = {"PRD", "OPS", "DEV"}


# === Mock Source Context ===


class MockSourceContext:
    """Mock source context for parsed content."""

    def __init__(self, source_id: str):
        self.source_id = source_id


# === ParsedContent Factory ===


def make_requirement(
    req_id: str,
    title: str = "",
    level: str = "PRD",
    status: str = "Active",
    implements: list[str] | None = None,
    refines: list[str] | None = None,
    satisfies: list[str] | None = None,
    assertions: list[dict] | None = None,
    source_path: str = "spec/test.md",
    start_line: int = 1,
    end_line: int = 10,
    hash_value: str | None = None,
    template: bool = False,
) -> ParsedContent:
    """Factory for creating test requirements.

    Args:
        req_id: Requirement ID (e.g., "REQ-p00001")
        title: Requirement title (defaults to req_id if empty)
        level: Requirement level (PRD, OPS, DEV)
        status: Requirement status (Active, Deprecated, etc.)
        implements: List of IDs this requirement implements
        refines: List of IDs this requirement refines
        satisfies: List of IDs this requirement satisfies (cross-cutting)
        assertions: List of assertion dicts with "label" and "text"
        source_path: Source file path
        start_line: Start line in source
        end_line: End line in source
        hash_value: Optional content hash
        template: Whether this requirement is marked as a template

    Returns:
        ParsedContent ready for GraphBuilder.add_parsed_content()

    Raises:
        ValueError: If level is not one of PRD, OPS, DEV.
    """
    if level not in VALID_LEVELS:
        raise ValueError(f"Invalid level '{level}'. Must be one of: {VALID_LEVELS}")

    content = ParsedContent(
        content_type="requirement",
        start_line=start_line,
        end_line=end_line,
        raw_text="",
        parsed_data={
            "id": req_id,
            "title": title or req_id,
            "level": level,
            "status": status,
            "implements": implements or [],
            "refines": refines or [],
            "satisfies": satisfies or [],
            "assertions": assertions or [],
            "hash": hash_value,
            "template": template,
        },
    )
    content.source_context = MockSourceContext(source_id=source_path)
    return content


def make_journey(
    journey_id: str,
    title: str = "",
    actor: str = "User",
    goal: str = "",
    context: str | None = None,
    validates: list[str] | None = None,
    body_lines: list[str] | None = None,
    sections: list[dict[str, str]] | None = None,
    source_path: str = "spec/journeys.md",
    start_line: int = 1,
    end_line: int = 10,
) -> ParsedContent:
    """Factory for creating test user journeys.

    Args:
        journey_id: Journey ID (e.g., "UJ-001")
        title: Journey title
        actor: Actor performing the journey
        goal: Journey goal
        context: Optional context field
        validates: List of requirement IDs this journey validates
        body_lines: Preamble text lines (before sections)
        sections: List of {name, content} section dicts
        source_path: Source file path
        start_line: Start line in source
        end_line: End line in source

    Returns:
        ParsedContent ready for GraphBuilder.add_parsed_content()
    """
    content = ParsedContent(
        content_type="journey",
        start_line=start_line,
        end_line=end_line,
        raw_text="",
        parsed_data={
            "id": journey_id,
            "title": title or journey_id,
            "actor": actor,
            "goal": goal,
            "context": context,
            "validates": validates or [],
            "body_lines": body_lines or [],
            "sections": sections or [],
        },
    )
    content.source_context = MockSourceContext(source_id=source_path)
    return content


def make_code_ref(
    implements: list[str],
    source_path: str = "src/module.py",
    start_line: int = 1,
    end_line: int = 10,
    function_name: str | None = None,
    class_name: str | None = None,
    function_line: int = 0,
    function_end_line: int = 0,
) -> ParsedContent:
    """Factory for creating test code references.

    ``start_line``/``end_line`` are the lines the CITATION's own comment
    occupies -- one line, or several where a reference list is continued
    (REQ-d00269-H). They say nothing about an enclosing function: that is
    ``function_line``/``function_end_line``, which the real pre-scan supplies
    and reports as ``0`` when the citation sits in no function at all. The
    default is that same ``0``, so a citation built here is module-level
    unless a caller says otherwise.

    Args:
        implements: List of requirement IDs this code implements
        source_path: Source file path
        start_line: First line of the citation's comment
        end_line: Last line of the citation's comment
        function_name: Optional enclosing function name
        class_name: Optional enclosing class name
        function_line: Line of the enclosing function's ``def`` (0 = none)
        function_end_line: Last line of the enclosing function (0 = none)

    Returns:
        ParsedContent ready for GraphBuilder.add_parsed_content()
    """
    content = ParsedContent(
        content_type="code_ref",
        start_line=start_line,
        end_line=end_line,
        raw_text="",
        parsed_data={
            "implements": implements,
            "function_name": function_name,
            "class_name": class_name,
            "function_line": function_line,
            "function_end_line": function_end_line,
        },
    )
    content.source_context = MockSourceContext(source_id=source_path)
    return content


def make_test_ref(
    verifies: list[str],
    source_path: str = "tests/test_module.py",
    start_line: int = 1,
    end_line: int = 10,
    function_name: str | None = None,
    class_name: str | None = None,
    function_line: int | None = None,
) -> ParsedContent:
    """Factory for creating test references.

    Args:
        verifies: List of requirement IDs this test verifies
        source_path: Source file path
        start_line: Start line in source
        end_line: End line in source
        function_name: Optional test function name for canonical IDs
        class_name: Optional test class name for canonical IDs
        function_line: Optional line of the function def

    Returns:
        ParsedContent ready for GraphBuilder.add_parsed_content()
    """
    parsed_data: dict = {
        "verifies": verifies,
    }
    if function_name is not None:
        parsed_data["function_name"] = function_name
    if class_name is not None:
        parsed_data["class_name"] = class_name
    if function_line is not None:
        parsed_data["function_line"] = function_line

    content = ParsedContent(
        content_type="test_ref",
        start_line=start_line,
        end_line=end_line,
        raw_text="",
        parsed_data=parsed_data,
    )
    content.source_context = MockSourceContext(source_id=source_path)
    return content


def make_test_result(
    result_id: str,
    status: str = "passed",
    test_id: str | None = None,
    duration: float = 0.0,
    source_path: str = "results/test_results.xml",
    start_line: int = 1,
    end_line: int = 1,
    verifies: list[str] | None = None,
    name: str = "",
    classname: str = "",
    source_file: str = "",
    match: str = "aggregate",
    line: int | None = None,
    root_line: int | None = None,
    root_file: str | None = None,
) -> ParsedContent:
    """Factory for creating test result content.

    Args:
        result_id: Unique result ID
        status: Test status ("passed", "failed", "skipped", "error")
        test_id: Optional ID of the test that produced this result
        duration: Test duration in seconds
        source_path: Path to results file
        start_line: Start line in results file
        end_line: End line in results file
        verifies: List of REQ IDs this test verifies (extracted from name)
        name: Test function name
        classname: Test class/module name
        source_file: Repo-relative path of the test source file that produced
            this result (empty → falls back to source_path in the builder).
        match: How the result is matched to test nodes ("aggregate" or "source").
        line: Source line number of the test() call that produced this result.
            When provided for a source result, links to ONLY the TEST node at
            (source_file, line) instead of every TEST in the file.
        root_line: Fallback line number (e.g. ``test.root_line`` from the
            flutter --machine protocol).  Used when ``line`` fails to match any
            TEST node but ``root_line`` points to the real call site.
        root_file: Repo-relative path for the ``root_line`` fallback.  When
            None and ``root_line`` is set, ``source_file`` is used instead.

    Returns:
        ParsedContent ready for GraphBuilder.add_parsed_content()
    """
    content = ParsedContent(
        content_type="test_result",
        start_line=start_line,
        end_line=end_line,
        raw_text="",
        parsed_data={
            "id": result_id,
            "status": status,
            "test_id": test_id,
            "duration": duration,
            "verifies": verifies or [],
            "name": name,
            "classname": classname,
            "source_file": source_file,
            "match": match,
            "line": line,
            "root_line": root_line,
            "root_file": root_file,
        },
    )
    content.source_context = MockSourceContext(source_id=source_path)
    return content


def make_remainder(
    remainder_id: str,
    text: str = "",
    source_path: str = "spec/file.md",
    start_line: int = 1,
    end_line: int = 1,
) -> ParsedContent:
    """Factory for creating remainder content.

    Remainder nodes represent unclaimed content - lines not matched by
    any other parser (requirements, journeys, code refs, etc).

    Args:
        remainder_id: Unique node ID
        text: The unclaimed text content
        source_path: Path to source file
        start_line: Start line in source
        end_line: End line in source

    Returns:
        ParsedContent ready for GraphBuilder.add_parsed_content()
    """
    content = ParsedContent(
        content_type="remainder",
        start_line=start_line,
        end_line=end_line,
        raw_text=text,
        parsed_data={
            "id": remainder_id,
            "text": text,
        },
    )
    content.source_context = MockSourceContext(source_id=source_path)
    return content


# === Graph Builder Convenience ===


def grammar_for(namespace: str = HELPER_NAMESPACE):
    """The default configuration's identifier grammar, in *namespace*.

    A builder will not compose an identifier without one, and there is no
    default it will supply for itself: the separators are configuration. A
    test that does not care which grammar it gets still has to name one,
    and this is that declaration — the shipped defaults, said out loud.
    """
    from elspais.config import config_defaults
    from elspais.utilities.patterns import build_resolver

    config = config_defaults()
    config["project"] = {**config.get("project", {}), "namespace": namespace}
    return build_resolver(config)


def build_graph(
    *contents: ParsedContent,
    repo_root: Path | None = None,
    namespace: str = HELPER_NAMESPACE,
) -> TraceGraph:
    """Build a TraceGraph from multiple ParsedContent items.

    Convenience wrapper around GraphBuilder that eliminates boilerplate.
    Automatically creates FILE nodes from source_context paths.

    Args:
        *contents: ParsedContent items to add to the graph
        repo_root: Optional repository root path
        namespace: The namespace the built graph's repository declares.
            Structural ids carry it, so two graphs built for one
            federation must be given different ones.

    Returns:
        Constructed TraceGraph
    """
    builder = GraphBuilder(
        repo_root=repo_root, namespace=namespace, resolver=grammar_for(namespace)
    )

    # Create FILE nodes from source contexts (like factory.py does)
    file_nodes: dict[str, GraphNode] = {}
    for content in contents:
        source_ctx = getattr(content, "source_context", None)
        source_path = source_ctx.source_id if source_ctx else None
        file_node = None
        if source_path and source_path not in file_nodes:
            file_id = make_file_id(namespace, source_path)
            file_node = GraphNode(id=file_id, kind=NodeKind.FILE, label=Path(source_path).name)
            # Infer FileType from content type
            ct = content.content_type
            if ct == "test_ref":
                ft = FileType.TEST
            elif ct == "code_ref":
                ft = FileType.CODE
            else:
                ft = FileType.SPEC
            file_node.set_field("file_type", ft)
            file_node.set_field("relative_path", source_path)
            file_node.set_field("absolute_path", str(Path(repo_root or ".") / source_path))
            file_node.set_field("repo", None)
            file_nodes[source_path] = file_node
            builder.register_file_node(file_node)
        elif source_path:
            file_node = file_nodes[source_path]
        builder.add_parsed_content(content, file_node=file_node)

    return builder.build()


# === String Conversion Helpers (use public methods only) ===


def children_string(node: GraphNode) -> str:
    """Return sorted comma-separated child IDs.

    Args:
        node: GraphNode to inspect

    Returns:
        Comma-separated string of child IDs, sorted alphabetically
    """
    return ",".join(sorted(c.id for c in node.iter_children()))


def parents_string(node: GraphNode) -> str:
    """Return sorted comma-separated parent IDs.

    Args:
        node: GraphNode to inspect

    Returns:
        Comma-separated string of parent IDs, sorted alphabetically
    """
    return ",".join(sorted(p.id for p in node.iter_parents()))


def walk_string(node: GraphNode, order: str = "pre") -> str:
    """Return comma-separated node IDs in traversal order.

    Traversal order is preserved (not sorted).

    Args:
        node: GraphNode to start traversal from
        order: Traversal order ("pre", "post", "level")

    Returns:
        Comma-separated string of node IDs in traversal order
    """
    return ",".join(n.id for n in node.walk(order))


def ancestors_string(node: GraphNode) -> str:
    """Return sorted comma-separated ancestor IDs.

    Args:
        node: GraphNode to inspect

    Returns:
        Comma-separated string of ancestor IDs, sorted alphabetically
    """
    return ",".join(sorted(a.id for a in node.ancestors()))


def outgoing_edges_string(node: GraphNode) -> str:
    """Return sorted semicolon-separated edge descriptions.

    Format: "source_id->target_id:edge_kind"

    Args:
        node: GraphNode to inspect

    Returns:
        Semicolon-separated string of edge descriptions
    """
    parts = []
    for e in node.iter_outgoing_edges():
        parts.append(f"{e.source.id}->{e.target.id}:{e.kind.value}")
    return ";".join(sorted(parts))


def incoming_edges_string(node: GraphNode) -> str:
    """Return sorted semicolon-separated incoming edge descriptions.

    Format: "source_id->target_id:edge_kind"

    Args:
        node: GraphNode to inspect

    Returns:
        Semicolon-separated string of edge descriptions
    """
    parts = []
    for e in node.iter_incoming_edges():
        parts.append(f"{e.source.id}->{e.target.id}:{e.kind.value}")
    return ";".join(sorted(parts))


def graph_roots_string(graph: TraceGraph) -> str:
    """Return sorted comma-separated root node IDs.

    Args:
        graph: TraceGraph to inspect

    Returns:
        Comma-separated string of root node IDs, sorted alphabetically
    """
    return ",".join(sorted(r.id for r in graph.iter_roots()))


def graph_node_ids_string(graph: TraceGraph) -> str:
    """Return sorted comma-separated all node IDs.

    Args:
        graph: TraceGraph to inspect

    Returns:
        Comma-separated string of all node IDs, sorted alphabetically
    """
    return ",".join(sorted(n.id for n in graph.all_nodes()))


def descendants_string(node: GraphNode) -> str:
    """Return sorted comma-separated descendant IDs, excluding self.

    Args:
        node: GraphNode to inspect

    Returns:
        Comma-separated string of descendant IDs, sorted alphabetically
    """
    return ",".join(sorted(d.id for d in node.walk("pre") if d.id != node.id))


def edges_by_kind_string(node: GraphNode, kind: EdgeKind) -> str:
    """Return sorted semicolon-separated edges of a specific kind.

    Format: "source_id->target_id"

    Args:
        node: GraphNode to inspect
        kind: EdgeKind to filter by

    Returns:
        Semicolon-separated string of edge descriptions
    """
    parts = []
    for e in node.iter_edges_by_kind(kind):
        parts.append(f"{e.source.id}->{e.target.id}")
    return ";".join(sorted(parts))


def metrics_string(node: GraphNode, *keys: str) -> str:
    """Return comma-separated key=value pairs for specified metrics.

    Args:
        node: GraphNode to inspect
        *keys: Metric keys to include

    Returns:
        Comma-separated string of key=value pairs
    """
    parts = []
    for key in keys:
        value = node.get_metric(key)
        if value is not None:
            parts.append(f"{key}={value}")
    return ",".join(parts)


# === A repository in canonical form, for what a save rewrites ===

# One defined term, so file-level prose has a term form to canonicalize.
CANONICAL_REPO_TOML = """version = 5

[project]
name = "canonical"
namespace = "REQ"

[terms]
markup_styles = ["*", "**"]
"""

CANONICAL_GLOSSARY = """# Glossary

Widget
: A thing the tool makes.
"""

# The file a save edits: a heading and a section of file-level prose naming
# the term (marked), then two requirements. ``REQ-d00002`` is the neighbour
# no edit touches.
CANONICAL_DEV = """# Dev

## Widget notes

Every *Widget* is counted.

## REQ-d00001: Beta

**Level**: dev | **Status**: Active

Beta body.

### Assertions

A. The tool SHALL beta.

*End* *Beta* | **Hash**: 00000000

## REQ-d00002: Delta

**Level**: dev | **Status**: Active

Delta body.

### Assertions

A. The tool SHALL delta.

*End* *Delta* | **Hash**: 00000000
"""

# The neighbour's body and assertions as the save writes them, and the same
# text with the blank lines a canonical requirement carries taken out.
TIDY_NEIGHBOUR = "Delta body.\n\n### Assertions\n\nA. The tool SHALL delta."
UNTIDY_NEIGHBOUR = "Delta body.\n### Assertions\nA. The tool SHALL delta."

MARKED_PROSE = "Every *Widget* is counted."
UNMARKED_PROSE = "Every Widget is counted."


def write_canonical_repo(root: Path) -> Path:
    """Write a repository whose spec files are exactly what a save writes.

    Every requirement is put through a save once, so its hash, metadata and
    spacing are the renderer's own; the repository is then rebuilt and
    checked to need no rewriting. Returns the ``spec`` directory.
    """
    from elspais.graph.factory import build_graph as build_repo_graph
    from elspais.graph.render import _find_dirty_files, render_save

    (root / ".elspais.toml").write_text(CANONICAL_REPO_TOML, encoding="utf-8")
    spec = root / "spec"
    spec.mkdir()
    (spec / "glossary.md").write_text(CANONICAL_GLOSSARY, encoding="utf-8")
    (spec / "dev.md").write_text(CANONICAL_DEV, encoding="utf-8")

    graph = build_repo_graph(repo_root=root)
    for node in list(graph.nodes_by_kind(NodeKind.REQUIREMENT)):
        graph.update_title(node.id, node.get_label())
    result = render_save(graph, repo_root=root)
    assert result["success"] is True, result["errors"]

    rebuilt = build_repo_graph(repo_root=root)
    assert _find_dirty_files(rebuilt, tidy=True) == [], "the canonical repository needs a rewrite"
    text = (spec / "dev.md").read_text(encoding="utf-8")
    assert TIDY_NEIGHBOUR in text and MARKED_PROSE in text, text
    return spec


def replace_in_file(path: Path, old: str, new: str) -> None:
    """Replace the one occurrence of ``old`` in ``path``, failing if it is not there once."""
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, f"{old!r} occurs {text.count(old)} times in {path}"
    path.write_text(text.replace(old, new), encoding="utf-8")


# === A repository whose assertions name a defined term without markup ===

# Marking a term in an *Assertion* moves the requirement's hash, so a build
# leaves that text as written. Every End-marker hash below is the hash of the
# text as written, so a save that keeps a hash shows it unchanged on disk.
EDITED_ASSERTION = "The tool SHALL make a Widget."
NEIGHBOUR_ASSERTION = "The tool SHALL count every Widget."
PLAIN_ASSERTION = "The tool SHALL beta."
NEIGHBOUR_BODY = "Delta body."


def unmarked_term_requirement(
    req_id: str,
    level: str,
    title: str,
    assertion: str,
    *,
    body: str = "",
    implements: str = "-",
) -> str:
    """One requirement in the renderer's layout, hashed over its text as written."""
    from elspais.utilities.hasher import compute_normalized_hash

    digest = compute_normalized_hash([("A", assertion)])
    return (
        f"## {req_id}: {title}\n\n"
        f"**Level**: {level} | **Status**: Active | **Implements**: {implements}\n\n"
        f"{body or title + ' body.'}\n\n"
        f"### Assertions\n\nA. {assertion}\n\n"
        f"*End* *{title}* | **Hash**: {digest}\n"
    )


def write_unmarked_term_repo(
    root: Path,
    *,
    edited_assertion: str = EDITED_ASSERTION,
    neighbour_body: str = NEIGHBOUR_BODY,
    extra_toml: str = "",
) -> Path:
    """Write a repository whose assertions name the term ``Widget`` unmarked.

    ``spec/dev.md`` holds ``REQ-d00001`` (the requirement a test edits) and
    ``REQ-d00002`` (its neighbour, whose assertion names the term unmarked and
    which implements ``REQ-p00001-A`` in ``spec/prd.md``). Returns the
    ``spec`` directory. ``extra_toml`` is appended to the configuration.
    """
    (root / ".elspais.toml").write_text(CANONICAL_REPO_TOML + extra_toml, encoding="utf-8")
    spec = root / "spec"
    spec.mkdir()
    (spec / "glossary.md").write_text(CANONICAL_GLOSSARY, encoding="utf-8")
    (spec / "prd.md").write_text(
        "# Prd\n\n"
        + unmarked_term_requirement("REQ-p00001", "prd", "Alpha", "The product SHALL alpha."),
        encoding="utf-8",
    )
    (spec / "dev.md").write_text(
        "# Dev\n\n"
        + unmarked_term_requirement("REQ-d00001", "dev", "Beta", edited_assertion)
        + "\n"
        + unmarked_term_requirement(
            "REQ-d00002",
            "dev",
            "Delta",
            NEIGHBOUR_ASSERTION,
            body=neighbour_body,
            implements="REQ-p00001-A",
        ),
        encoding="utf-8",
    )
    return spec


def requirement_block(text: str, req_id: str) -> str:
    """The text of one requirement in a spec file, from its heading to its End marker."""
    start = text.index(f"## {req_id}:")
    end = text.find("\n", text.index("*End*", start))
    return text[start:] if end == -1 else text[start:end]


def end_marker_hash(text: str, req_id: str) -> str:
    """The hash recorded in the End marker of ``req_id`` in a spec file's text."""
    block = requirement_block(text, req_id)
    return block.rsplit("**Hash**: ", 1)[1].strip()


def comparable_mutation_result(body: dict) -> dict:
    """*body* as a client reads it, without the parts that differ between mutations.

    Both surfaces answer in JSON, so the body is compared after a JSON round
    trip: a tuple held in memory and the list a client receives are the same
    answer. A mutation entry carries its own id and timestamp, so two surfaces
    that apply the same change still differ there. Every other key is compared.
    """
    body = json.loads(json.dumps(body))
    if "mutation" in body:
        body["mutation"] = {
            key: value for key, value in body["mutation"].items() if key not in ("id", "timestamp")
        }
    return body


# === Results a run of the current tree produced ===

# Git as a test drives it: no hook's repository, no system configuration, a
# fixed identity, and no signing or hooks of the developer's own.
_HOOK_GIT_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")
_GIT_ENV = {
    **{k: v for k, v in os.environ.items() if k not in _HOOK_GIT_VARS},
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
}


def git(repo_root: Path, *args: str) -> str:
    """Run git in *repo_root* and return what it prints."""
    done = subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
        cwd=repo_root,
        check=True,
        capture_output=True,
        text=True,
        env=_GIT_ENV,
    )
    return done.stdout.strip()


def commit_tree(repo_root: Path) -> str:
    """Commit every file under *repo_root*, making it a checkout first; return HEAD.

    A run records the commit of its tree and a report reads the commit of the
    tree it describes, so a tree that names a commit is what lets a recorded
    run read as fresh.
    """
    git(repo_root, "init", "-q")
    git(repo_root, "add", "-A")
    git(repo_root, "commit", "-q", "--allow-empty", "-m", "tree")
    return git(repo_root, "rev-parse", "HEAD")


def advance_commit(repo_root: Path) -> str:
    """Make a new commit holding the same files; return the new HEAD.

    Results recorded before it were produced at another commit than the one
    the tree now describes.
    """
    git(repo_root, "commit", "-q", "--allow-empty", "-m", "next")
    return git(repo_root, "rev-parse", "HEAD")


def record_run(repo_root: Path, target: str, files: dict[str, str]) -> Path:
    """Write *files* into the output area of *target* as one recorded run of it.

    The run starts before the files are written and finishes after them, as
    the runner does. The results therefore carry a Result Fingerprint naming
    the commit of the tree. They read as fresh where the tree names a commit
    (see :func:`commit_tree`) and the report reads the tree at that same
    commit; in a tree naming no commit they are carried. Return the output
    area.
    """
    from elspais.config import load_config
    from elspais.utilities.fingerprint import finish_run, start_run

    config = load_config(Path(repo_root) / ".elspais.toml")
    folder = start_run(repo_root, config, target)
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    finish_run(repo_root, config, target)
    return folder
