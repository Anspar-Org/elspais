# Graph Core Development Requirements

## REQ-d00050: Node Annotator Functions

**Level**: dev | **Status**: Active | **Implements**: REQ-o00051

The `core/annotators.py` module SHALL provide standalone annotator functions for enriching graph nodes.

### Assertions

A. Graph nodes SHALL carry git state annotations (is_uncommitted, is_moved, is_new) in node.metrics.

B. Graph nodes SHALL carry display metadata (is_roadmap, display_filename, repo_prefix) in node.metrics.

C. Graph nodes SHALL carry implementation file references in node.metrics.

D. Annotator functions SHALL only operate on REQUIREMENT nodes (skip other node kinds).

E. Annotator functions SHALL be idempotent - calling twice produces same result.

### Rationale

Per-node annotators enable fine-grained control over which annotations are applied and when.

### Changelog

- 2026-07-31 | c9217201 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-05-11 | 8ca0389e | - | Developer (<dev@example.com>) | Auto-fix: canonicalize section header depth
- 2026-04-23 | 8ca0389e | - | Developer (<dev@example.com>) | Auto-fix: add missing changelog section

*End* *Node Annotator Functions* | **Hash**: c9217201
---

## REQ-d00051: Graph Aggregate Functions

**Level**: dev | **Status**: Active | **Implements**: REQ-o00051, REQ-p00050

The `core/annotators.py` module SHALL provide aggregate functions that compute statistics from annotated graphs.

### Assertions

A. The system SHALL provide aggregate requirement counts by level (PRD/OPS/DEV) with active/all breakdown.

B. The system SHALL provide aggregate requirement counts by repository prefix.

C. The system SHALL provide total implementation file count.

D. The system SHALL provide a sorted list of unique topics derived from file names.

E. The system SHALL provide per-requirement coverage status (Full/Partial/Unimplemented) from node.metrics.

F. Aggregate functions SHALL NOT duplicate iteration - they SHALL use graph.all_nodes().

### Rationale

Aggregate functions provide reusable statistics computation that any output format can use.

### Changelog

- 2026-07-31 | ca876d95 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-05-11 | 97c0f6fc | - | Developer (<dev@example.com>) | Auto-fix: canonicalize section header depth
- 2026-04-23 | 97c0f6fc | - | Developer (<dev@example.com>) | Auto-fix: add missing changelog section

*End* *Graph Aggregate Functions* | **Hash**: ca876d95
---

## REQ-d00052: Output Generators Consume Graph Directly

**Level**: dev | **Status**: Active | **Implements**: REQ-p00050

All output generators SHALL consume TraceGraph directly without creating intermediate data structures.

### Assertions

A. HTMLGenerator SHALL accept TraceGraph in constructor, not Dict[str, Requirement].

B. Markdown generator SHALL use graph.roots and node.children for hierarchy traversal.

C. CSV generator SHALL iterate graph.all_nodes() for flat output.

D. Generators SHALL NOT create Dict[str, TraceViewRequirement] or similar intermediate structures.

E. Generators SHALL read node.metrics for display information, not recompute it.

F. Generators SHALL derive statistics from shared aggregate functions (the graph aggregation module and annotator count helpers), not recompute them.

G. All file write operations in output commands SHALL specify explicit `encoding="utf-8"` for cross-platform portability.

### Rationale

Direct graph consumption eliminates data structure conversion overhead and ensures consistency.

### Changelog

- 2026-07-31 | abb3f6b8 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-03 | c5dd0546 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-05-11 | a3575fcc | - | Developer (<dev@example.com>) | Auto-fix: canonicalize section header depth
- 2026-04-23 | a3575fcc | - | Developer (<dev@example.com>) | Auto-fix: add missing changelog section

*End* *Output Generators Consume Graph Directly* | **Hash**: abb3f6b8
---

## REQ-d00054: Annotation Pipeline Pattern

**Level**: dev | **Status**: Active | **Implements**: REQ-o00051

Output generators SHALL follow a standard annotation pipeline pattern.

### Assertions

A. The pipeline SHALL be: parse -> build graph -> annotate nodes -> generate output.

### Rationale

A standard pipeline ensures consistent annotation across all output formats and simplifies debugging.

### Changelog

- 2026-07-31 | 374f7365 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-05-11 | 0256df47 | - | Developer (<dev@example.com>) | Auto-fix: canonicalize section header depth
- 2026-04-23 | 0256df47 | - | Developer (<dev@example.com>) | Auto-fix: add missing changelog section

*End* *Annotation Pipeline Pattern* | **Hash**: 374f7365
---

## REQ-d00055: Node Metrics as Extension Point

**Level**: dev | **Status**: Active | **Implements**: REQ-o00051

TraceNode.metrics SHALL be the single extension point for adding data to nodes.

### Assertions

A. All annotation data SHALL be stored in node.metrics dict.

B. Annotators SHALL NOT modify node.children, node.parents, or other structural fields.

C. Metrics keys SHALL use consistent naming (snake_case, descriptive names).

D. Standard metrics keys SHALL include: is_uncommitted, is_moved, is_new, is_roadmap, display_filename, repo_prefix, implementation_files.

E. Custom metrics MAY be added by specific annotators without modifying TraceNode class.

### Rationale

Using metrics dict as the extension point enables adding new annotations without modifying the core TraceNode dataclass.

### Changelog

- 2026-08-19 | 83148e40 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-31 | 1c90d8fa | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-05-11 | 0073a9c3 | - | Developer (<dev@example.com>) | Auto-fix: canonicalize section header depth
- 2026-04-23 | 0073a9c3 | - | Developer (<dev@example.com>) | Auto-fix: add missing changelog section

*End* *Node Metrics as Extension Point* | **Hash**: 83148e40
---

## REQ-d00069: Indirect Coverage Source

**Level**: dev | **Status**: Active | **Implements**: REQ-o00051

The coverage annotation system SHALL support an INDIRECT coverage source for whole-requirement tests that do not target specific assertions.

### Assertions

A. `CoverageSource` enum SHALL include distinct test-evidence values -- `TEST_DIRECT` for an assertion-targeted `Verifies:` and `TEST_INDIRECT` for a whole-requirement `Verifies:` -- kept separate from implementation-evidence sources (`DIRECT`/`EXPLICIT`/`INFERRED`) so that a test that verifies an *Assertion* credits the Tested dimension only and never the Implemented dimension (REQ-d00084-D). (`INDIRECT` remains for the transitive CODE->TEST provenance path.)

B. A whole-requirement (assertion-less) reference SHALL credit every *Assertion* of the target requirement in its immediate indirect measure, at full value, and SHALL credit no immediate direct measure. This SHALL hold for `Verifies:` (Tested), `Implements:` on CODE (Implemented), `Implements:`/`Refines:` from a child requirement, and `Validates:` from a journey alike -- a reference that names no *Assertion* names them all equally, whatever keyword carried it. What such a reference conducts from a refining requirement is a separate question, answered by REQ-d00069-J.

C. `RollupMetrics` SHALL track `validated_with_indirect` count for assertions validated when including INDIRECT sources.

D. `RollupMetrics.finalize()` SHALL compute the Implemented dimension from implementation-evidence sources only (`DIRECT`/`EXPLICIT`/`INFERRED`); test-evidence sources (`TEST_DIRECT`/`TEST_INDIRECT`) SHALL populate the Tested dimension via `populate_test_dimensions()` and SHALL NOT be counted toward Implemented (REQ-d00084-D).

E. The coverage annotator SHALL emit `TEST_INDIRECT` contributions for all *Assertion* labels when a TEST (`Verifies:`) edge has empty `assertion_targets`, and `TEST_DIRECT` contributions for the named labels of an assertion-targeted TEST edge; both feed the Tested dimension, not Implemented (REQ-d00084-D).

F. When a whole-requirement test has passing results, the annotator SHALL count all assertions as validated for indirect mode.

G. A leaf *Assertion* SHALL be defined as any *Assertion* that has no `Refines:` child pointing at it. Leaf assertions can occur at any level or place in the hierarchy.

H. When a requirement declares `Satisfies: X`, the graph builder SHALL clone the template's REQ subtree with composite IDs (`declaring_id::original_id`), creating INSTANCE nodes linked to the declaring requirement via a SATISFIES edge. Coverage SHALL be computed through the standard coverage mechanism operating on the cloned nodes.

I. 100% coverage of a template instance SHALL be achieved when every leaf *Assertion* in the cloned template subtree (excluding N/A assertions) has at least one inbound coverage edge (`Implements:`, `Verifies:`, or `Validates:`) on its template original, consistent with the inherited-coverage rule (REQ-p00014-K).

J. A `Refines:` relationship SHALL NOT contribute coverage by itself; it SHALL conduct the coverage of the refining requirement to the assertions its own citation names -- the *Assertion* it names, or every *Assertion* of the requirement where it names only the requirement. Each measure SHALL conduct into the same measure, direct into direct and indirect into indirect, so that no measure is ever composed of another. The value conducted SHALL be the mean, in that measure, of the contributing requirements' own coverage, a requirement's coverage being the mean over its assertions, computed independently per dimension.

K. The system SHALL report coverage gaps on template instance nodes through the standard coverage mechanisms. Instance nodes are normal graph nodes and participate in existing health checks.

L. Coverage SHALL be measured on two independent axes per dimension. The first axis is what a citation named: *direct* where it named the *Assertion* it credits, *indirect* where it named only the requirement and is therefore attributed equally to every *Assertion* of it. The second axis is where the evidence sits: *immediate* where it is attached to what is being reported, and *rolled-up* where it is conducted from a refining requirement, in which case the first axis describes the refining requirement's own evidence. Each measure the axes yield SHALL be measured from the evidence itself and reported in its own right.

M. An *Assertion*'s immediate coverage SHALL record the strength of the evidence attached to it. That strength SHALL be whole wherever the evidence is whole, a citation either naming the *Assertion* or not; it MAY be partial where the evidence itself is partial, as a journey verified in part credits in proportion to its verification (REQ-d00255-C). Rolled-up coverage MAY likewise be fractional, being the mean of the coverage of the requirements refining it, so that a partially finished refinement reads as partially done.

N. Total coverage SHALL be reported as well, taken per *Assertion* as the greatest of that *Assertion*'s four measures, so that an *Assertion* covered more than one way is counted once and a requirement's total can never exceed its number of assertions.

### Rationale

Two questions are asked of coverage and they are not the same question. "What still needs doing here" is answered by what a citation names and where it is attached: an *Assertion* nobody has cited is work, however finished the requirements refining it may be. "How much of this is real" is answered by conduction: a requirement high in the tree is rarely cited by code at all, and what makes it true is the state of everything beneath it. One number cannot answer both, and a number that tries answers neither -- averaging an *Assertion*'s own citation together with the progress of a refinement made the figure move when nothing about that *Assertion* had changed, and let an *Assertion* nobody had cited read as fully covered because something below it was finished.

A measure conducts only into itself, because the two are not the same unit. Direct coverage counts assertions somebody wrote evidence against; indirect counts assertions reached by evidence written against their requirement. Adding one to the other, or letting a requirement covered only as a whole raise an *Assertion*'s direct figure one level up, would put a number under a description that is not true of it -- and would do so invisibly, since nothing downstream can tell which part of a summed figure came from where. What the refining citation names decides which assertions receive a conducted value; it does not decide which measure that value belongs to.

Separating the axes is what makes each measure sayable in a sentence. Direct and indirect say what a citation named; immediate and rolled-up say whether the evidence is attached here or conducted from below. Each of the four is reported in its own right, so no measure is defined as another's remainder, and each can independently be complete: a requirement whose assertions are each cited AND which is also cited as a whole is fully covered twice over, which the old nested pair could not express.

Total exists because a reader also wants one number, and taking it per *Assertion* as the greatest of that *Assertion*'s measures is what keeps it honest -- an *Assertion* covered three ways is still one covered *Assertion*, so a requirement's total can never exceed the number of assertions it has.

Whole-requirement tests (e.g., `test_implements_req_d00087` with no *Assertion* suffix) currently contribute zero *Assertion* coverage. Adding INDIRECT as a separate source allows a "progress indicator" view alongside strict *Traceability*, following the same pattern as INFERRED coverage for requirement-to-requirement relationships.

### Changelog

- 2026-08-19 | 665b798a | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-18 | a8b306bc | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: sync changelog hash
- 2026-08-18 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-58: superseded — four published measures answer what the toggle asked; A was the only assertion ever built, and it fed a list nothing renders
- 2026-08-18 | a8b306bc | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-18 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-58: scope the whole-requirement crediting rule to the immediate measures, leaving what it conducts to J (B)
- 2026-08-18 | bbad16d5 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-18 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-58: immediate coverage records the strength of the evidence attached, whole where the evidence is whole and partial where the evidence is (M)
- 2026-08-17 | 6de09e95 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-17 | 6ac9e8a6 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-17 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-58: measure coverage on two axes -- what a citation named, and whether the evidence is attached or conducted -- reporting each measure in its own right plus a per-assertion total (J, L, M, N)
- 2026-07-31 | 8c02235b | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-07 | 2d89da53 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-03 | ddbc50c8 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-02 | 738d94e4 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-06-20 | 2d05ad7b | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-06-19 | acbdf3da | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-05-11 | e9b5c3f1 | - | Developer (<dev@example.com>) | Auto-fix: canonicalize section header depth
- 2026-03-30 | e9b5c3f1 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: canonicalize term forms

*End* *Indirect Coverage Source* | **Hash**: 665b798a
---

## REQ-d00070: Indirect Coverage Toggle Display

**Level**: dev | **Status**: Superseded | **Implements**: REQ-p00006

This requirement offered a reader a choice between two coverage views because only one could be shown at a time. Coverage is no longer measured as a pair of nested footings to choose between: it is four independent measures, each reported in its own right, with a total taken per *Assertion* (REQ-d00069-L, REQ-d00069-N). A surface names the evidence each figure it shows counts (REQ-d00258-A), and a reader may ask for any measure in its own right (REQ-d00282-B), so the question the toggle asked is answered without asking the reader to pick a mode first.

The need its rationale named is met and not withdrawn: a strict *Traceability* view is the immediate direct measure, which is also what every work-listing surface answers on (REQ-d00258-M), and the progress-indicator view is the total.

### Assertions

A. <RETIRED> a per-row field derived from one of two nested footings. The measures a row reports are REQ-d00258-A, and what a work list answers on is REQ-d00258-M.

B. <RETIRED> an attribute carrying the toggle's second mode. There is no second mode.

C. <RETIRED> the toggle itself. With every measure published there is nothing to switch between.

D. <RETIRED> the toggle's default. There is no toggle.

E. <RETIRED> failures showing regardless of toggle state. That a failing *Assertion* reads failing whatever else credits it is REQ-d00292-D, which does not depend on a display mode.

### Rationale

The toggle was the shape a two-footing model forced: with one number on screen and a second hidden behind it, a control had to exist to swap them, and a reader had to know which mode they were in before they could read a figure. Publishing the measures removes both the swap and the question.

Retiring this cost no working behaviour. A alone was built -- a `TreeRow.coverage_indirect` field feeding a list no template iterates -- while B, C and D were never implemented at all, so the view has never had the toggle this requirement described.

- 2026-07-31 | a55fcb89 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-05-11 | 3e5b1766 | - | Developer (<dev@example.com>) | Auto-fix: canonicalize section header depth
- 2026-03-30 | 3e5b1766 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: canonicalize term forms

*End* *Indirect Coverage Toggle Display* | **Hash**: 85dafee0
---

## REQ-d00071: Unified Root vs Orphan Classification

**Level**: dev | **Status**: Active | **Implements**: REQ-o00050, REQ-p00002

The graph builder SHALL distinguish between root nodes and orphan nodes using a unified classification based on meaningful children.

### Assertions

A. The graph builder SHALL classify a parentless node as a root only when it has at least one child whose kind is not a satellite kind.

B. The graph builder SHALL classify a parentless node as an orphan when it has no children whose kind is not a satellite kind.

C. Satellite node kinds SHALL be configurable via `[graph].satellite_kinds` in `.elspais.toml`, defaulting to *Assertion* and TEST_RESULT.

D. USER_JOURNEY nodes SHALL follow the same root vs orphan classification rules as REQUIREMENT nodes.

### Rationale

Currently, all parentless REQUIREMENTs and all USER_JOURNEYs are unconditionally treated as roots, even when disconnected from the rest of the graph. A PRD with only assertions but no OPS/DEV implementations is effectively orphaned — it anchors no subgraph. Unifying the classification rule across all node kinds simplifies the logic and produces more accurate orphan detection.

### Changelog

- 2026-07-31 | f2cb5f45 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-05-11 | 4bd239f1 | - | Developer (<dev@example.com>) | Auto-fix: canonicalize section header depth
- 2026-03-30 | 4bd239f1 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: canonicalize term forms

*End* *Unified Root vs Orphan Classification* | **Hash**: f2cb5f45
---

## REQ-d00072: Link Suggestion Core Engine

**Level**: dev | **Status**: Active | **Implements**: REQ-o00065

The `graph/link_suggest.py` module SHALL implement the link suggestion scoring pipeline using existing graph analysis building blocks.

### Assertions

A. The suggestion engine SHALL orchestrate all heuristics and return deduplicated suggestions sorted by confidence descending, supporting optional file path and limit filters.

B. The suggestion engine SHALL extract meaningful keywords from test node metadata (function name, class name, file path, docstring), filter stopwords and short tokens, and produce a query string for *Assertion* matching.

C. Deduplication SHALL merge suggestions for the same (test, requirement) pair, keeping the highest confidence and combining reasons.

### Rationale

The core engine composes existing building blocks into a scoring pipeline. Each heuristic reuses proven code rather than reimplementing analysis logic.

### Changelog

- 2026-07-31 | 9d57c2ad | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-05-11 | 95f09aea | - | Developer (<dev@example.com>) | Auto-fix: canonicalize section header depth
- 2026-03-30 | 95f09aea | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: canonicalize term forms

*End* *Link Suggestion Core Engine* | **Hash**: 9d57c2ad
---

## REQ-d00215: Keyword Extraction Annotator

**Level**: dev | **Status**: Active | **Implements**: REQ-o00051

### Assertions

A. The keyword extractor SHALL tokenize text into lowercase words, filtering stopwords, short words (fewer than 3 characters), and punctuation, returning a deduplicated list.

B. The keyword annotator SHALL extract keywords from a node's title, body, and *Assertion* text, storing them in the node's keyword field.

C. The keyword annotator SHALL operate on all node kinds with textual content, not only requirements.

D. Keyword search SHALL return nodes matching given keywords with case-insensitive comparison.

E. Keyword collection SHALL return a sorted, deduplicated list of all keywords across the graph.

### Changelog

- 2026-07-31 | db477d99 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-05-11 | ebe57660 | - | Developer (<dev@example.com>) | Auto-fix: canonicalize section header depth
- 2026-03-30 | ebe57660 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: canonicalize term forms

*End* *Keyword Extraction Annotator* | **Hash**: db477d99

## REQ-d00216: TraceGraph Deep Clone

**Level**: dev | **Status**: Active | **Implements**: REQ-p00050

### Assertions

A. The graph clone operation SHALL create a fully independent deep copy such that mutations to the clone do not affect the original.

B. The clone SHALL preserve all node data including IDs, content fields, and metrics.

C. The clone SHALL preserve all edges including parent-child relationships and edge kinds.

D. The clone SHALL preserve the root set, maintaining iteration equivalence with the original.

E. The clone SHALL preserve graph-level metadata such as repository root.

F. The clone SHALL handle DAG structures with multiple parents without infinite recursion.

### Changelog

- 2026-07-31 | 0caf26af | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-05-11 | a007d5ed | - | Developer (<dev@example.com>) | Auto-fix: canonicalize section header depth
- 2026-04-23 | a007d5ed | - | Developer (<dev@example.com>) | Auto-fix: add missing changelog section

*End* *TraceGraph Deep Clone* | **Hash**: 0caf26af

## REQ-d00250: Section Heading Depth

**Level**: dev | **Status**: Active | **Implements**: -

### Assertions

A. The tool SHALL read each heading inside a requirement at every heading depth from one to six.

B. The checks SHALL report each requirement that holds a section heading written at the depth of the requirement's heading or shallower, as a finding that a fix run resolves.

C. The checks SHALL report each requirement whose heading is at depth six and that holds a section, as a finding that a fix run cannot resolve.

D. When the tool writes a requirement, the tool SHALL write each section heading at the greater of its written depth and one more than the depth of the requirement's heading, and at depth six at most.

E. A fix run SHALL write each section heading of a requirement that B reports at the depth that D gives it.

F. <RETIRED> the checks reporting each condition is stated by B and C, which name the finding each condition produces.

G. If a fix run meets a requirement that C reports, then the fix run SHALL exit with a failure status.

H. If a file holds a requirement that C reports, then a fix run SHALL leave that file unchanged.

### Rationale

This requirement places each section of a requirement one heading level below the requirement's own heading. A section is a part of a requirement that opens with a heading: its Assertions, its Changelog, and each named section such as Rationale.

Authors write headings at the depth that suits the document holding the requirement, so the tool reads every depth (A). In the rendered document, a section heading at the requirement's own depth or shallower reads as a sibling or a parent of the requirement, not as a part of it. D places such a heading one level below the requirement. D keeps a deeper heading at the depth its author wrote, because a deeper heading is still inside the requirement.

The depth that D sets is part of canonical form, which REQ-d00132-O and REQ-d00132-P bound. A rewrite moves a heading to the depth that its place in the requirement gives it, and keeps the heading and its words.

A requirement at depth six has no deeper level for its sections, so the tool cannot correct it alone (C). A fix run writes the whole file that holds such a requirement, so H keeps the fix away from that file, and G tells a script or a hook that the run fell short. The author moves the requirement to a shallower depth, and the next fix run places its sections.

### Changelog

- 2026-10-07 | 654f055b | - | Michael Lewis (<michael@anspar.org>) | Rewrite the assertions as obligations without implementation surface; retire F into B and C; add G and H for a requirement a fix cannot correct
- 2026-07-31 | 48fc2f11 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-05-11 | 903349d2 | - | Developer (<dev@example.com>) | Auto-fix: canonicalize section header depth
- 2026-05-11 | 903349d2 | - | Developer (<dev@example.com>) | Auto-fix: update hash, add missing changelog section

*End* *Section Heading Depth* | **Hash**: 654f055b

## REQ-d00268: Report Malformed Assertion Labels

**Level**: dev | **Status**: Active | **Implements**: REQ-p00002

Spec files are ordinary markdown that any editor can produce, so the labelling a requirement arrives with cannot be assumed well-formed. A label the parser cannot place is reported against its source rather than passed over.

### Assertions

A. An *Assertion* label outside the configured label series SHALL be reported, naming the file, the requirement and the label, and SHALL NOT be read as an assertion, skipped, or absorbed into surrounding prose.

B. An *Assertion* label that repeats one already used in the same requirement SHALL be reported, naming both occurrences.

C. An *Assertion* label that is not the successor of the label before it SHALL be reported, naming the label found and the label expected, so that a series with a label missing from the middle is reported rather than read as complete.

D. A requirement whose assertions do not form a single run SHALL be reported, naming the requirement and the number of runs found; no run SHALL displace another.

E. A requirement carrying any condition in assertions A through D SHALL NOT be reported as parsed successfully, and the conditions found SHALL be reported together rather than only the first.

### Rationale

A label is a permanent name: references point at it, coverage accrues to it, and a reader relies on the sequence to tell whether they have seen everything. Each condition here is a label the parser cannot honour, and the failure being prevented is the same in all of them — reading a requirement as complete when part of it was not understood, which leaves the omission to be discovered as a coverage gap that was never real. Assertion C is what makes a series legible: a removed *Assertion* keeps its label and is marked retired rather than vanishing, so a label missing from the middle is evidence of loss rather than of removal. Assertion E prevents the diagnosis arriving one item at a time, which for a file being repaired by hand is the difference between one pass and four.

### Changelog

- 2026-08-10 | cb7e96dd | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-10 | - | - | Michael Lewis (<michael@anspar.org>) | Initial authoring: report malformed assertion labelling instead of discarding it

*End* *Report Malformed Assertion Labels* | **Hash**: cb7e96dd

## REQ-d00272: Reference Fault Diagnosis

**Level**: dev | **Status**: Active | **Implements**: REQ-p00014-R
**Satisfies**: REQ-p00019

What a reference is composed of and what it produces are REQ-d00287's subject. This governs what the tool says about a reference afterwards: which class an item carries, which repository a name is attributed to, and how much of a defect may be named without guessing.

### Assertions

A. An item SHALL be reported under the class of the furthest stage of reading it reached.

B. <RETIRED> tested an item for a space. What an identifier is composed of is REQ-d00287-A, and what a name that no grammar accepts is attributed to is C.

C. An item no grammar of the federation accepts SHALL be attributed to the repository that declares the namespace it opens with, and to no repository where none declares it. That declaration SHALL decide the attribution, rather than the item's resemblance to any identifier pattern.

D. Where relaxations of the grammar make an item acceptable, the report SHALL name the smallest set of relaxations that does so.

E. <RETIRED> reported a reference followed by content the grammar did not account for. An identifier that declares no relationship is one condition wherever it sits, and O reports it.

F. <RETIRED> held that reading within an item never contributes a relationship. What produces one is REQ-d00287-E.

G. A *Traceability* keyword written in other than its canonical case SHALL be reported.

H. A *Traceability* keyword introducing no content SHALL be reported as having introduced none.

J. A *Traceability* keyword its file's kind does not admit SHALL be read and reported as a declaration that file may not make.

K. Where a reference list names the same target more than once, every instance SHALL be reported.

L. An item that both opens with an acceptable reference and reads as one differing by a relaxation SHALL be reported under the relaxation. Trailing content SHALL be reported only where no relaxation accounts for the item.

M. <RETIRED> named the characters an identifier cannot hold. What an identifier is composed of is REQ-d00287-A.

N. A reference written in an admitted spelling other than its canonical one SHALL be reported.

O. An identifier that declares no relationship SHALL be reported as undeclared, whether it opens a comment no *Traceability* keyword introduces or follows a reference list that has ended.

P. The report SHALL name a reference that did not read as an identifier malformed, and one that read as an identifier and named nothing the federation holds unresolved.

Q. <RETIRED> admitted trailing content that opened a comment. A reference list is composed of identifiers, separators and whitespace (REQ-d00287-B), so what follows one needs no admitting.

R. <RETIRED> reported trailing content that opened neither a reference nor a comment. Content that is not part of the list is reported under E.

S. An item SHALL be reported under the same class whichever *Traceability* keyword introduced it.

T. If an item is the identifier of a copy that a `Satisfies:` declaration made, then the report SHALL name the original that the copy was made from.

### Rationale

Classes are only as useful as the rule that assigns them. Reading either reaches a stage or it does not, so a class is a fact about the item rather than a judgement of it, and the report says what was reached and stops there.

Attribution decided by a declared namespace separates three populations a project acts on differently: text that was never a reference, an estate identifier spelled wrongly, and a name belonging to a repository nobody configured. Resemblance cannot separate them, because a shape can always be argued with, while a declaration is a fact the federation holds. Collapsing any two sends an author to work that will not fix anything.

Minimality bounds diagnosis without a list of defects worth naming. The smallest set of relaxations is the one the input determines; a larger set that also succeeds contains a relaxation the input never asked for, and naming it describes a defect the author does not have.

Trailing content ranks beneath every named relaxation because an item opening with a valid reference can always be read as that reference plus whatever follows. Unranked, that reading accounts for every malformed item and leaves every diagnosis generic. The ranking governs what is reported and settles nothing about what binds.

The identifier of a copy made by `Satisfies:` is the graph's own name for that copy, not an identifier an author writes, so a reference spelled that way reads as no identifier at all. The author who wrote one meant the original, and naming it turns the report into its remedy without naming a cause beyond the one the report already states.

A non-canonical form is a fact about the file rather than a defect in the reference. One canonical spelling exists for a keyword and for an identifier alike, and admitting more than one form is not writing more than one, so the report names the form that was written.

A keyword its file may not use is unmistakably a declaration, and reading it as prose leaves its author never told why the annotation did nothing. An identifier that declares nothing is the opposite case: nothing about it is malformed, and the message worth giving is that spelling it with a keyword would make it count.

Where such an identifier sits does not change what it is. One opening a comment and one left after a reference list has ended are the same fact -- a requirement named where naming it does nothing -- and they carry the same remedy. Reported apart they would need two severities for one decision, and a project that had reviewed its estate would have to silence both.

No test distinguishes a mention worth reporting from one worth ignoring. Any rule narrow enough to catch a missing separator also catches every deliberate mention of a requirement in prose, and a tool cannot read intent. So every instance is reported and the severity is the project's: listed while an estate is being reviewed, and withheld once it has been. A list naming a target twice is a list its author has lost track of, and reporting every instance rather than the first is what makes that visible.

This requirement concretizes the REQ-p00019 anti-pattern template for reference reading. Misattribution and double-counting are the classes this subsystem is most exposed to, and they are answered by one class per item, by attribution that follows what a repository declares, and by reporting every instance of a repeated target. A defect the tool could not determine is carried as the generic code rather than passed off as no defect at all.

### Changelog

- 2026-10-02 | 84d91fef | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-10-02 | - | - | Michael Lewis (<michael@anspar.org>) | T added: a reference spelled as the identifier of a copy is reported naming the original
- 2026-10-01 | 58971daa | - | Michael Lewis (<michael@anspar.org>) | S added: the class an item reaches does not depend on the keyword that introduced it
- 2026-08-25 | 9f1a7a6a | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-25 | e46b563e | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-25 | 27a0182e | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-24 | 3a1ca059 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-24 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-66: malformed and unresolved named against the failure classes; a comment ends a reference, and content that opens neither a reference nor a comment is reported
- 2026-08-16 | d01290ac | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-16 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-58: an identifier opening a comment with no keyword is reported as an undeclared relationship and produces none (O)
- 2026-08-16 | fadb924e | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: sync changelog hash
- 2026-08-16 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-58: Active — the five classes now reach `elspais checks` as `references.*`, each with its own severity, and G/N's keyword/identifier-form reporting is `references.keyword_form`
- 2026-08-15 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-58: generalise the space test to any character no configuration can admit (M); one canonical spelling per identifier, reported not withheld (N)
- 2026-08-15 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-58: a keyword its file may not use is read and refused rather than passed over (J); every instance of a repeated target is reported and none resolves (K); trailing content ranks beneath every named relaxation (L); any space character reaches the space test (M)
- 2026-08-15 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-58: record how each REQ-p00019 class is answered for this subsystem — concretized, bound through the instance, or left visibly uncovered with its reason
- 2026-08-15 | - | - | Michael Lewis (<michael@anspar.org>) | Initial authoring: the rule assigning reference failure classes — the space and namespace tests, minimal relaxation, and reading within an item without binding from it

*End* *Reference Fault Diagnosis* | **Hash**: 84d91fef
---

## REQ-d00287: Reading a Reference

**Level**: dev | **Status**: Draft | **Implements**: REQ-p00014-R

A *Traceability* reference is read from the characters its author wrote, and the reading produces the relationship those characters name. This states what an identifier and a reference list are composed of, and which readings produce a relationship.

### Assertions

A. An identifier SHALL be composed of characters drawn from a set its grammar defines.

B. A reference list SHALL be composed of identifiers, placeholders, separators, and whitespace.

C. A reference the grammar admits SHALL produce the relationship it names, in the canonical spelling and in every other spelling the configuration admits.

D. A *Traceability* keyword SHALL produce the relationships it introduces, in whatever case it is written.

E. A relationship SHALL exist only where its author spelled it. What is read to describe an item SHALL describe it and nothing more.

F. A reference list SHALL produce a relationship only for a target it names exactly once.

G. A *Traceability* keyword SHALL produce relationships only in a file whose kind admits it.

H. A placeholder SHALL be written in a form no identifier can take.

I. A declared placeholder SHALL be reported wherever it is written.

### Rationale

Reading a reference asks two questions: where the writing ends, and what the reading produces. Each is settled by stating what something is composed of, rather than by listing the cases that end it.

The character set and the list composition answer the first question completely. An identifier is made of the characters its set allows, so it ends at the first character that is not one of them; a list is made of identifiers, placeholders, separators and whitespace, so it ends at the first content that is none of those. Every question about what may follow a reference is answered at once, for a space, a bracket, a word, and a character nobody has thought of yet. Enumerating terminators would state one property once per case and leave the estate a single unlisted character away from a reference with no end.

The remaining assertions answer the second question, and answer it narrowly. A file is read for two reasons -- to build the graph, and to describe what was found -- and the moment those readings share a result, a requirement is credited by evidence its author never cited. Description is therefore given no power to produce: an item examined closely enough to say what is wrong with it produces nothing by having been examined. Getting this backwards costs nothing visible, because a relationship that exists reads in every report exactly like one somebody wrote.

A placeholder is how an author says a target is not yet chosen. Without one there are two spellings available and neither is honest: a real identifier credits a requirement nobody has written, and nothing at all is indistinguishable from an omission. H keeps the two apart by spelling alone, so a placeholder is never mistaken for an identifier and a mistyped identifier is never excused as a placeholder. I keeps it visible, because a target deliberately unfilled is still a target unfilled.

Case and padding are admitted rather than tolerated. A configuration that accepts an unpadded number or a lower-case keyword has said those forms are the same reference, and honouring one while dropping the other makes coverage depend on typing rather than on meaning. The two remaining assertions cover readings that look successful and are not: a list naming one target twice has lost track of itself, and choosing an instance resolves its author's confusion invisibly; a keyword outside its file's kind is unmistakably a declaration, and unmistakably one that file may not make.

### Changelog

- 2026-09-09 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-91: a reference list admits a placeholder, which binds nothing
- 2026-08-25 | - | - | Michael Lewis (<michael@anspar.org>) | Initial authoring: what a reference is composed of, and what a reading produces

*End* *Reading a Reference* | **Hash**: 02eb02ff

---

## REQ-d00328: Satisfying Named Assertions

**Level**: dev | **Status**: Active | **Implements**: REQ-p00014-A

A `Satisfies:` declaration may name *Assertions* of a template requirement rather than the whole requirement. This states what such a declaration copies.

### Assertions

A. When a `Satisfies:` declaration names an *Assertion* of a template requirement, the declaring requirement SHALL hold a copy of that requirement that holds the named *Assertion*.

B. When a `Satisfies:` declaration names an *Assertion* of a template requirement, the declaring requirement SHALL hold, beneath the copy of that requirement, a copy of the template subtree, as REQ-p00014-B defines it, of each template requirement that refines that *Assertion* or refines its requirement without naming an *Assertion*.

C. A declaring requirement SHALL hold at most one copy of each original, however many of its `Satisfies:` declarations produce a copy of that original.

D. A copied requirement SHALL hold only those *Assertions* of its original that a `Satisfies:` declaration of the declaring requirement names, or that a copied template subtree including the original holds.

E. A copied refinement SHALL name only *Assertions* that the copy of its target holds.

F. The system SHALL make the same copy whichever repositories of the federation own the template requirement and the template requirements that refine it.

G. The system SHALL report each `Satisfies:` declaration whose target has no copy in the declaring requirement.

H. After a mutation or its undo, each copy SHALL equal the copy that a build makes from the text a save would write.

### Rationale

The requirement is the unit every report shows, so a declaration naming an *Assertion* copies the requirement that holds it, restricted to what was named. REQ-p00014-K then makes the copy a requirement like any other, and it appears wherever requirements appear.

A template requirement that refines a named *Assertion* carries part of that obligation, so it is copied with it. A refinement naming the whole requirement refines each of its *Assertions*, as conduction reads it (REQ-d00069-J), so it is copied too. A refinement naming only *Assertions* that were not named is not copied.

A copy is named by its declaring requirement and its original, so one declaring requirement can hold only one copy of an original. A, D and REQ-p00014-B together fix what that one copy holds when several declarations reach the original: each named *Assertion*, and every *Assertion* where a whole template subtree containing the original is copied. The result does not depend on the order the declarations were read in. E keeps a copied refinement from conducting coverage into an *Assertion* the copy does not hold.

A declaration that produces no copy is otherwise invisible: no requirement holds the missing obligation and no report has a row for it. G makes the absence a finding, whatever the reason, including the faults REQ-p00014-G and REQ-p00014-J already classify.

H holds for every copy a `Satisfies:` declaration makes, whether the declaration names *Assertions* or the whole requirement. A mutation can change what a copy holds or whether it exists, so the graph after the mutation must hold the copies a build of the saved text holds, and the graph after its undo must hold the copies held before the mutation.

### Changelog

- 2026-10-06 | 6e65b3ba | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: sync changelog hash
- 2026-10-06 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-142: H holds for whole-requirement copies too
- 2026-10-06 | 6e65b3ba | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-10-06 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-142: initial authoring: what a Satisfies naming Assertions copies

*End* *Satisfying Named Assertions* | **Hash**: 6e65b3ba

## REQ-d00254: Test Evidence: Ingestion and Coverage Crediting

**Level**: dev | **Status**: Active | **Implements**: REQ-o00051

Test verification evidence SHALL be attributed per test as it is scanned and ingested from configured test targets. Line coverage of implementation code is measured alongside it as its own dimension, answering a different question from *Traceability* and never standing in for it.

### Assertions

A. Where no *Result Record* binds to a test, that test SHALL contribute no verdict, and the assertions it declares SHALL be reported as awaiting a result. No verdict SHALL be inferred for a test from the results of other tests -- neither from the file it is written in nor from the application it belongs to.

B. The annotator SHALL compute a separate `lcov_tested` dimension by measuring the fraction of implementation lines (from `Implements:` edges) covered by execution data. When the fraction meets or exceeds the configured minimum, the relevant assertions SHALL be credited in `lcov_tested`. That dimension SHALL be reported in its own right and SHALL NOT credit any *Traceability* coverage dimension.

C. The configuration surface SHALL express test result and coverage ingestion via `[[scanning.test.targets]]` entries, each declaring how a target's results and coverage are produced (`command`, `groups`) and ingested (`reporter`, `results`, `coverage`, `match`, `classname`, `credit_coverage`, `min_coverage_fraction`). User documentation SHALL include a `test-targets` topic describing the target model, the available reporters, and a worked Flutter recipe.

D. A run of citations with no executable line between them SHALL attribute the lines of the function it is written above, or else the executable lines following it up to the next citation, the end of its enclosing function or -- where no function encloses it -- the start of the next function declaration (its first decorator line, where it has decorators), or the end of the file, whichever comes first.

E. A reporter registry SHALL map each `reporter` format name to a parser. The registry SHALL include a native reporter for the JSON event stream that `flutter test` writes, which parses it into *Result Records* carrying the file and line at which each test is declared, the file that executed it, and its pass/fail/skip status -- without an external JUnit converter.

F. For each configured target, the system SHALL read the reporter's input from the files its `results` glob names, build RESULT nodes carrying the real test-file path (`source_file`, repo-relative) and the target's `match` mode, and ingest the target's `coverage` file. Coverage crediting SHALL be derived from the targets' `credit_coverage`/`min_coverage_fraction`. Each result SHALL additionally record where it was recorded — the results artifact's repo-relative path and, when derivable from the artifact (e.g. one JUnit `<testcase>` per line), the per-result line — as provenance distinct from the test's source path, and result links in reporting surfaces SHALL point at that artifact location.

G. Each target SHALL select its result-to-test matching via `match`: `source` SHALL bind each result at the most precise scope available — first step scope, when the result's recorded test name embeds exactly one journey-step reference (in the configured reference form) that resolves to a step whose verifying test(s) live in the result's source file; then test scope, resolving the file and line at which the result's test is declared to the specific test node at that `(path, line)`, or, where the result records no usable line, resolving its recorded name as REQ-d00284 states. A result that binds at neither scope SHALL credit nothing. `aggregate` SHALL derive a green/red signal per target working directory, which informs the line-coverage dimension only.

H. `elspais checks --run-tests` SHALL accept a `--targets` selector naming a subset of `[[scanning.test.targets]]` to execute; an unknown target name SHALL be an error, and an absent selector SHALL execute the targets a run executes when no selection is made (REQ-d00283). The same `--targets` flag on `summary`/`trace` SHALL mark provenance without executing anything.

I. A configured target a run did not execute, whose results are ingested from disk, SHALL be tagged *carried*; its verdict SHALL be honored faithfully (a carried failing result still flags the requirement as failing), and the `verified` dimension SHALL carry a `carried` flag orthogonal to its pass/fail tier so the matrix can render it as `(baseline)`.

J. In a selective run (a run that did not execute every configured target), a requirement with test references but zero *Result Records* SHALL render as not-run (`—`), distinct from a run-but-uncovered `0%`; in a full run zero results SHALL keep the existing rendering. Which of the two a run is SHALL follow from the targets it executed and not from how its selection was expressed.

K. <RETIRED> Superseded by REQ-d00332-A.

L. <RETIRED> Superseded by REQ-d00332-B.

M. <RETIRED> Superseded by REQ-d00332-C.

N. <RETIRED> Superseded by REQ-d00332-D.

O. A line number a reporter records SHALL be read in the origin that reporter counts from. That origin SHALL be declared with the reporter and SHALL be overridable per target, and a recorded line SHALL be normalised to the numbering the tool uses for source lines before it is matched against a test or shown to a reader.

P. A file the tool cannot read in full SHALL still yield the results it could read.

Q. A result derived from a partial read SHALL be distinguishable from one derived from a complete read.

R. <RETIRED> Superseded by REQ-d00332-E.

S. <RETIRED> Superseded by REQ-d00332-F.

T. <RETIRED> Superseded by REQ-d00332-G.

U. <RETIRED> Superseded by REQ-d00332-H.

V. <RETIRED> Superseded by REQ-d00332-I.

W. An estate-wide figure of executed implementation lines that belong to a requirement SHALL count each line once, however many requirements that line serves.

X. Line figures that a surface states beside each other SHALL each be taken over the same set of files.

Y. <RETIRED> Superseded by REQ-d00327-C.

Z. <RETIRED> Superseded by REQ-d00254-G.

### Rationale

A line number means nothing without its origin, and producers disagree: the `line` attribute pytest writes into JUnit XML counts from zero, while the tool numbers source lines from one. Read as though they agreed, every such result missed the test it named by exactly one line and bound at file granularity instead -- which the file-granular inference then papered over, so the disagreement never surfaced as an error. Declaring the origin with the reporter puts the knowledge where the format is known rather than in each project's config, and the per-target override is for a producer that departs from its format's convention. Normalising once, at ingestion, is what keeps the rest of the system able to treat a line as a line -- to match on it, and to point a reader at it.

A test that returned no result is awaiting one, and nothing else is known about it. The inference this replaces -- reading a verdict for one test off the results of its neighbours, in the same file or the same application -- was built to work around test files that supposedly could not carry their own `Verifies:` annotation. They can, in every language the tool reads tests in, so the workaround bought nothing and cost the distinction: a deselected tier, an unbuilt target and a crashed runner all left their assertions reported as passing on the strength of tests that say nothing about them. Its failing half was worse, blaming an *Assertion* for a sibling test's failure, which REQ-d00292-D forbids one level down. Aggregate results still say something real about an application, and that is where they are read: the line-coverage dimension, which measures the code rather than the *Traceability*.

I weighs a carried result as it weighs a fresh one, because a reporting command executes nothing and reads whatever is on disk: a carried result is still its target's latest artifact, and its verdict stands until a run replaces it. Both stand as results of the test they name, and both are weighed alike. Whether the current tree produced a result is stated beside its verdict (REQ-d00323-F) and never changes it.

P and Q are about what a partial read produces, not about how it is announced. A file that will not parse in full is common and usually benign -- a coverage tool that cannot re-analyse a template still knows which of its lines ran -- and discarding what was read would lose evidence over a defect in a part of it.

Q is the half that bites. Evidence read in part yields a figure whose basis is not the one a reader assumes: lines that never ran are absent from the denominator, so a file reads as fully covered on the strength of a failure. Stating the distinction against a COMPLETE read rather than against no read at all is deliberate -- nobody acts differently on "could not read" versus "read in part", but a reader comparing a partial figure with a whole one acts on it constantly.

W and X keep the difference between two line figures a count of lines. A line that two requirements implement is one line that ran, so a figure counting it once per requirement is in a different unit from a figure counting lines in files, and subtracting one from the other gives a number that looks like a count and is not one. The same holds for figures taken over different files: a file left out of one figure and kept in another moves the difference by exactly the lines nobody could measure.

G places a result where its citations are: at the file and line where its test is declared. A project that runs one scenario against several backends declares the test once, in a shared file, and executes it through a small runner file for each backend. The test's `Verifies:` citations live at the declaration, so a result bound to the runner file reaches no test, and a result bound to the runner file at the declared line reaches the wrong one. Where the producer records the declaring location, that location is the test's identity.

### Changelog

- 2026-10-14 | 14881316 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-10-14 | - | - | Michael Lewis (<michael@anspar.org>) | E and F: every reporter reads its input from the files the target's `results` glob names, and the Flutter reporter reads the event stream `flutter test` writes to a file
- 2026-10-12 | 812dcbf7 | - | Michael Lewis (<michael@anspar.org>) | TOOL-157: per-test attribution (K-N, R-V) moves to REQ-d00332; a coverage artifact's relative path is read as REQ-d00327-C states (Y); a result binds where its test is declared under G (Z)
- 2026-10-05 | 06c0380b | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-10-05 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-141: the aggregate signal is named per target working directory (G)
- 2026-10-05 | 3c5b3090 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-10-05 | - | - | Michael Lewis (<michael@anspar.org>) | a relative source path in a coverage artifact resolves from the origin that applies to that artifact, which REQ-d00327 defines (Y)
- 2026-10-03 | 6efe844f | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-10-03 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-123: a result that records no usable line binds at test scope by its recorded name (G)
- 2026-10-02 | ec793007 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-10-02 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-123: name the result record and the attribution record with Defined Terms (A, E, J, M, N)
- 2026-10-02 | b9bda3b5 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-10-02 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-125: a result binds to the test at the file and line where the test is declared, and records the file that executed it (E, G, Z)
- 2026-10-01 | 192b9bb4 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-10-01 | 04c09b44 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-10-01 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-98: an estate-wide figure of executed implementation lines counts each line once, and line figures stated together are taken over one set of files (W, X)
- 2026-10-01 | a33f61f1 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-10-01 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-48: a relative source path in a coverage artifact resolves against the working directory of its test target (Y)
- 2026-09-30 | 824c778f | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-09-30 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-80: a citation in a test file binds to the test it is written above or to no test, a citation on a group takes the verdicts of the tests it holds, and a test's extent stops before the comments above the next test (R-V)
- 2026-09-12 | 2de47895 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-09-11 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-82: a citation no function encloses stops at the next function declaration, its first decorator line where decorated (D)
- 2026-09-06 | 4ec40251 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-09-06 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-80: one rule for what a citation attributes, bounded by the run, the next citation and the enclosing function (D)
- 2026-09-04 | 4374955e | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-09-04 | 6ca69e33 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-09-04 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-80: block attribution follows from an unknown function extent, not from a one-line comment (D)
- 2026-08-25 | 8264ac9a | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-24 | e16eaff7 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-24 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-66: an artifact ingestion could not read is reported, and a partial read is told apart from a total one
- 2026-08-22 | 00518ba3 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-22 | cbc2e2cd | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-22 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-74: a run with no selection executes a named set a project can narrow rather than every configured target; whether a run counts as selective follows from the targets it executed rather than from how it was asked; the target model carries the two settings that make that set and a recorded identity's form declarable (C, H, I, J)
- 2026-08-17 | b7f71d81 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-17 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-58: a reporter's line numbers are read in the origin it counts from, declared with the reporter and normalised at ingestion (O)
- 2026-08-17 | 11ca8985 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: canonicalize term forms, update hash
- 2026-08-17 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-58: a test with no result of its own contributes no verdict; no verdict is inferred from other tests in the file or the application (A, G)
- 2026-08-17 | 87077749 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: canonicalize term forms, update hash
- 2026-08-03 | 22faeb40 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-02 | cbd59482 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-31 | ea4e01b1 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-31 | fb1ca602 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-08 | 0f7323ff | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-01 | 4975d47a | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: sync changelog hash
- 2026-06-26 | 0b87cbd4 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-06-26 | abc6e487 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-06-21 | 6962b5a4 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-06-20 | 81f6cdcd | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-06-20 | 98120740 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-06-20 | 00000000 | - | Michael Lewis (<michael@anspar.org>) | CUR-1533: initial

*End* *Test Evidence: Ingestion and Coverage Crediting* | **Hash**: 14881316

---

## REQ-d00255: Test-to-Journey UAT Verification

**Level**: dev | **Status**: Draft | **Implements**: REQ-o00051

### Assertions

A. elspais SHALL accept a `USER_JOURNEY` id as a `Verifies:` target in code and test files, recording that the referencing test (or code) verifies the journey via a VERIFIES edge carried on the journey node (mirroring how an assertion-scoped `Verifies:` attaches to its parent requirement).

B. The annotation pipeline SHALL roll up verifying test results to the journey via the standard coverage convention, computing a per-journey verification metric from the pass/fail status of all tests that `Verifies:` the journey.

C. A journey SHALL feed `uat_verified` credit on each requirement its `Validates:` edges name in proportion to its verification, using the same `uat_verified` dimension populated by the existing UAT annotation pass: a fully-verified journey SHALL credit full; a partially-verified journey with no failing step SHALL credit partial (its verified-step ratio); a journey with any failing step SHALL contribute a failure signal (`has_failures`) to the named assertions rather than positive credit; an unverified journey SHALL credit none. This aligns with the partial verification tier of REQ-d00256-C.

D. The test-to-journey-to-requirement *Traceability* chain SHALL be visible in `elspais trace` output and the viewer, showing which journeys verify which requirements and their verification status.

*End* *Test-to-Journey UAT Verification* | **Hash**: ab5cb648

---

## REQ-d00256: Step-Level UAT Verification

**Level**: dev | **Status**: Draft | **Implements**: REQ-o00051

### Assertions

A. A journey's `## Steps` numbered list SHALL be parsed into addressable `STEP` nodes whose ids suffix the step number to the journey id using the configured *Assertion*-reference separator (mirroring assertion addressing), linked under the journey via `STRUCTURES` edges.

B. A STEP node id SHALL be a legal `Verifies:` target in test and code files, creating a VERIFIES edge scoped to that step on the parent journey node.

C. Steps SHALL roll up to the journey's verification metric: a step SHALL be considered verified if it has at least one passing and zero failing verifying tests; an untested step SHALL leave the journey in a partial verification tier rather than fully verified.

D. When a journey's verification tier is failing, the system SHALL identify the specific failing step(s) by step number in the journey's verification output and API payload.

E. Test results SHALL be attributed per step: a step's verification status and its surfaced result entries SHALL reflect only results bound to that step's own verifying tests (plus whole-journey verifying tests), never results belonging to a sibling step.

*End* *Step-Level UAT Verification* | **Hash**: 8bf40a7c

---

## REQ-d00257: UAT-Scoped Traceability Report

**Level**: dev | **Status**: Draft | **Implements**: REQ-o00051

### Assertions

A. The *Traceability* report SHALL offer a named default set of values stating what user-acceptance evidence a requirement carries.

B. That set SHALL state, for each requirement, the journeys validating it with their verification verdicts, and the requirement's UAT coverage figures.

C. That set SHALL state no figure for implementation, for test verification, or for line coverage.

### Rationale

A reader asking what a journey has established is asking about a different kind of evidence from a reader asking what a test has, and a named set of values is how a report answers one question rather than both at once.

The set states no implementation or test figure because those answer the other question. It is a set of values and nothing more: it does not decide which requirements the report is about. A report of user-acceptance evidence over every requirement tells a reader which ones have none, which is usually what they came to find out; and selecting requirements by whether a journey validates them is a question about requirements, which REQ-d00282-H keeps out of a set of values and REQ-d00278 is where it would belong.

*End* *UAT-Scoped Traceability Report* | **Hash**: 1ea68210

---

## REQ-d00258: Reporting Surface Consistency

**Level**: dev | **Status**: Active | **Implements**: REQ-d00069

Reporting surfaces (trace, summary, MCP project summary, HTML viewer) SHALL present coverage using a single consistent vocabulary and aggregation so that identical underlying data yields identical answers across surfaces. How the viewer presents a coverage state is REQ-d00292; which requirements a coverage figure is taken over is REQ-d00291.

### Assertions

A. A surface reporting a coverage figure SHALL name the evidence the figure counts, so that a reader is never shown a figure without being told what produced it.

B. <RETIRED> a fixed set of display words, which REQ-d00258-K had already made configurable per project. Each dimension is now stated on its own in REQ-d00277, so one can be added, redefined or withdrawn without rewriting a list.

C. A surface reporting a coverage figure or reaching a coverage verdict SHALL derive it from the one shared aggregation, so that two surfaces asked the same question give the same answer.

D. <RETIRED> set the viewer's coverage badge colors from the standing and kept a dimension's severity out of them. What decides a standing's presentation is REQ-d00292-F, what a missing standing is presented as is G, what severity governs instead is H, and where a standing's meaning is given is I.

E. <RETIRED> bucketed the viewer's coverage filters by state name, and withheld a direct-attribution count from a line coverage cell where the tooling provided none. The one set of state names is REQ-d00292-A, and the withheld count is REQ-d00258-W.

F. <RETIRED> declared per level whether requirements there were expected to be validated, and what followed either way. Coverage inclusion is now REQ-d00291: the declaration is A, the gap it creates is B, the severity that gap resolves at H, and what a level expecting nothing costs is C.

G. <RETIRED> assigned each *Assertion* a coverage standing, said how one composed and how a failure attributed, and made the association between a standing and its presentation configurable. The standing is REQ-d00292-B, the composition C, the failure attribution D, the measures behind a standing E, and the configurable presentation J. That a failure carries the dimension as a whole is REQ-d00258-T.

H. <RETIRED> drew the requirement tier, the *Assertion* standing and the viewer filter from one set of coverage state names. That set is REQ-d00292-A.

I. <RETIRED> measured a chained dimension within one measure and said how an empty denominator and a failure read. R, S and T each state one of those.

J. A surface SHALL NOT annotate a coverage figure with a caveat standing in for a measure it did not show. Where the difference between measures matters, the measures themselves SHALL be reported (REQ-d00069-L).

K. The coverage dimension labels and the labels of the measures behind them SHALL each be derived from a single configurable mapping — from each coverage-conferring relationship to its display word, and from each measure to its display word — and every surface SHALL render those labels through those mappings.

L. <RETIRED> declared per status whether requirements there were expected to carry implementation, and what followed. The declaration is REQ-d00291-D, its default from the status's role E, what a status expecting nothing is held out of F, and how what is held out is disclosed I.

M. A surface reporting which assertions need work SHALL read the immediate direct measure, so that an *Assertion* no citation names is reported however much whole-requirement evidence its requirement carries and however finished the requirements refining it are.

N. <RETIRED> moved to REQ-d00277-C, where every coverage dimension is defined. Two authorities for what Passing counts is the duplication that split exists to remove.

O. <RETIRED> reported Tested with a breakdown into passed, failed and awaiting a result. U states the breakdown, and V that it is not a coverage dimension of its own.

P. A coverage figure a surface states for a group of requirements SHALL be the credit and the assertions of that group each summed, so that a group is measured over the same assertions its members are.

Q. <RETIRED> let a caller name statuses to be weighed as active ones for the duration of a run. It is REQ-d00291-G.

R. A chained coverage dimension (REQ-d00277) SHALL take its figure and its denominator from one measure.

S. A chained dimension whose denominator is empty SHALL read missing at neutral severity, and neither be reported as a gap nor drag the requirement's combined coverage bucket.

T. A failing result on an *Assertion* a coverage dimension counts SHALL make that dimension read failing, whatever fraction of the dimension is covered.

U. Tested SHALL be reported with a breakdown into the assertions that passed, those that failed and those awaiting a result, the three together accounting for every tested *Assertion*.

V. The breakdown of Tested SHALL qualify that figure rather than stand as a coverage dimension of its own.

W. A surface SHALL state no direct-attribution figure for a target whose tooling provides only aggregate coverage.

### Rationale

P settles what a figure over many requirements means, because there is more than one defensible answer and they disagree. Summing the credit and the assertions weights each requirement by how much it obliges; averaging the members' own proportions weights each requirement equally, and answers how far along the typical requirement is rather than how far along the work is. Both are worth knowing and only one can be the figure a surface states unasked, or two surfaces answer the same question differently -- which is the divergence this requirement exists to prevent. Summing is the one chosen because it is what a per-*Assertion* credit already is: REQ-d00069-M makes coverage a real number so that partial evidence counts in proportion, and summing those proportions keeps a group's figure made of the same evidence as its members'. A surface that later offers the other has to name which it states, since the two share a shape and not a meaning.

The measures answer different questions, so the surfaces divide along the same line: what still needs doing is read from the immediate direct measure, because an *Assertion* no citation names is work whatever is happening below it, while a summary headlines total, because a reader asking how far along something is wants one number that counts each *Assertion* once.

A caveat marker was how a single figure used to admit it was standing in for two. With the measures published there is nothing for it to admit, and a marker that means "this number is partly something else" is worse than the something else being shown.

N draws the line between measuring a requirement's tests and measuring its code. A test that names an *Assertion* and passes is the only thing that says that *Assertion* passes; that a line of implementing code ran during some test run says the code was reached, which is a different fact about a different subject. Crediting the second as the first was a workaround for an inability that does not exist: a test can carry its `Verifies:` in every language the tool reads tests in, so an *Assertion* reported as passing without one is reporting an annotation nobody wrote. It also broke the chain -- Passing could credit an *Assertion* Tested did not, leaving the two figures incomparable and the excess unexplainable to a reader.

Line coverage is kept and reported in its own right, because how much of the implementation a run exercised is worth knowing. It answers about lines, not about assertions, and REQ-d00254-B keeps it there: a dimension beside the *Traceability* ones, never folded into them. Correlating executable lines with the assertions they implement is a coherent thing to want, and would remain a separate dimension if it were ever built.

R, S and T are three ways a chained dimension can be misread. R keeps a figure and its denominator made of the same kind of evidence, because a numerator counted one way against a denominator counted another is a ratio of two different questions and reads as coverage nobody has. S answers the case where the denominator is empty: a dimension that counts nothing has fallen short of nothing, and reporting that as a gap invents work out of a question that was never asked. T is the other polarity -- a failure inside a dimension is decisive for it however much of the dimension is covered, because a figure that stayed green while a test it counts was failing would be withholding the one thing a reader most needs to be told. REQ-d00277-C makes a single failure decisive for the *Assertion* it lands on and leaves this, the reporting half, here. W is the same discipline at the other end of a figure. How many covered lines a named test can be credited for is something some tooling does not record at all, and a zero in its place tells a reader the attribution was measured and came out empty -- so the figure is withheld rather than stated, and what the tooling did measure is stated beside it.

U says a tested *Assertion* is always in exactly one of three states, and that a reader is told all three. Passing alone leaves the remainder ambiguous: an *Assertion* absent from it either failed or never returned a verdict, and those call for opposite actions -- one is a defect to fix, the other a run to complete or ingest. An estate can be entirely green on Passing while most of its tests never ran, and until the three are counted together nothing says so. V keeps them a breakdown of Tested rather than something standing beside it, because each one is a tested *Assertion* seen from closer up, not a further dimension of coverage.

A reports how the estate is doing and M reports what is left to do; the two questions want different measures. Crediting whole-requirement evidence to every *Assertion* is defensible when summarising, because the evidence plausibly reaches them and the indirect measures are published beside the total, so a reader can see how much of it there is. It is not defensible when listing work, because an *Assertion* nobody has written evidence for is precisely what the list exists to surface — and on a measure that credits whole-requirement evidence it is the one thing the list can never show.

### Changelog

- 2026-09-15 | a14e1373 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-09-15 | ba3e3b0b | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-09-15 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-82: move the coverage-inclusion and viewer-presentation assertions to REQ-d00291 and REQ-d00292, and decompose the chained-dimension and Tested-breakdown assertions in place as R to V, with the line-coverage attribution figure no tooling measured stated surface-generally as W (from E)
- 2026-09-13 | a12fe185 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-24 | 15129897 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-21 | 6c978321 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-21 | 24015cbc | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-19 | 879012b7 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-18 | e6e17ee9 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-18 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-58: a per-assertion pill shows the measures behind its standing rather than a caveat standing in for one (G)
- 2026-08-17 | cc6480b3 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-17 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-58: headline total and publish the measures behind it (A); read work-lists from immediate direct evidence (M); retire the caveat marker that stood in for an unshown measure (J); chain each dimension within one measure (I)
- 2026-08-17 | c0428191 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: canonicalize term forms, update hash
- 2026-08-17 | 0f7c5cf2 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-17 | 2371dd44 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-11 | e0925092 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-17 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-58: state the display terms as the permitted set rather than a count (B); give Passing its own assertion, requiring one kind of evidence to indicate passing and neither to indicate failing (N); partition Tested into passed, failed and awaiting a result as a breakdown of it (O)
- 2026-08-17 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-58: Passing counts only a declared test's own passing result; line coverage credits no traceability dimension (N)
- 2026-08-11 | 5270fa45 | - | Michael Lewis (<michael@anspar.org>) | TOOL-58: gap surfaces answer on the strict footing (M)
- 2026-07-31 | 5270fa45 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-07 | 90053f29 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-07 | 4767b41c | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-07 | 172301f4 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-06 | 06550baf | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-06 | dd54712c | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-06 | 489752cd | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-03 | c843c727 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-07-02 | be97c170 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: add missing changelog section

*End* *Reporting Surface Consistency* | **Hash**: a14e1373

---

## REQ-d00291: Coverage Inclusion

**Level**: dev | **Status**: Active | **Implements**: REQ-d00069

Not every requirement is owed implementation, and not every level is owed a journey. What a project expects is what decides which requirements a coverage figure is taken over and which absences are work. The rules are stated one at a time, so that what a project may declare, what follows from declaring it, and what follows from declaring nothing stay separable.

### Assertions

A. A project SHALL be able to declare, per level, that requirements at that level are expected to be validated by a journey, and no level expects that until the project declares it.

B. Where a level expects validation, the tool SHALL report as a gap a requirement of that level that no journey validates.

C. Where a level does not expect validation, the tool SHALL neither report a requirement of that level as an unvalidated gap nor count it toward the user-acceptance coverage verdict, which passes where no level expects validation.

D. A status's own declaration SHALL decide whether requirements in that status are expected to carry implementation, whatever role the project assigned the status.

E. A status that declares nothing SHALL expect implementation where its role is active, and SHALL NOT where its role is anything else.

F. Where a status does not expect implementation, the tool SHALL hold requirements in that status out of the population every coverage figure is taken over, and report no gap for their absent implementation.

G. A caller SHALL be able to name statuses to be weighed as active ones for the duration of a run, and every status so named SHALL be weighed.

H. Where a level expects validation, a missing standing on a user-acceptance dimension of a requirement at that level SHALL resolve at error severity.

I. Where requirements are held out of a coverage figure by status, the tool SHALL state each status so held and how many requirements it held.

### Rationale

An expectation is a declaration rather than an inference. Whether a requirement in review is owed implementation, or a requirement at some level owed a journey, is a judgement about how a project works, and nothing in the graph carries it. So the project says it — per status for implementation, per level for validation — and the tool honours what it said. The two defaults differ because the questions do: a status already carries a role saying whether its obligation is live, so implementation can be expected from that role without anyone declaring anything, while no level says anything at all about journeys, and a level that expected them undeclared would report every estate without user-acceptance testing as failing.

F is stated over the population a figure is taken over rather than over one dimension, which corrects what REQ-d00258-L used to say. L named aggregate implemented coverage alone; the gate it described has always held a requirement out of every dimension and out of the requirements count as well, and it has to — a requirement not expected to be implemented is not expected to be tested either, and admitting it to the denominator of a dimension it cannot reach reports a shortfall nobody owes.

C is what a level expecting nothing costs, and it is narrower than F. Its requirements are withheld from the gap -- from the naming of the requirements a reader must go and write a journey for, and from the population that verdict is taken over -- and not from the figures a reporting surface states: a reader asking how much of the estate a journey validates is asking about the whole estate, and the answer is lower where no journey validates anything. Where no level expects validation at all the verdict is taken over no requirements and so has nothing to fail. What C no longer says is how the absence looks or what it costs a requirement's combined standing. A dimension's severity governs the drag (REQ-d00292-H) and a missing standing's presentation follows from the severity it resolves at (REQ-d00292-G), so saying either here would be a second authority for a question already answered -- and saying that such an absence never drags would contradict a project's freedom to configure that severity at all.

G is what D and E leave a project no way to say. They fix whether a status expects implementation from the role the project assigned it, which is right as a standing answer and wrong as the only one: a project mid-migration, or a reader asking what the estate would look like if the work now in review were counted, needs a status weighed as active for one run without changing what the project says that status means. It is stated as an obligation on the naming rather than on any way of naming, because the same question reaches a serving process as a parameter and a program as an argument. Every status named is weighed: weighing some of them would answer a question the caller did not ask, under the figures they asked for, and a coverage figure carries nothing that would let a reader see which statuses had reached it.

H is what makes B's gap read as one. A missing user-acceptance standing is soft where nothing was declared, because most estates owe no journeys and a red badge on every requirement would report work nobody asked for. A level that declared the expectation has asked for it, so the absence there is a shortfall and resolves at the severity a shortfall carries; REQ-d00292-G is then what presents it as one, and REQ-d00258-S is the same move for a dimension that counts nothing.

I is the disclosure F owes. A count taken over some of the requirements and reported as though it were taken over all of them is a true figure and a misleading answer, because nothing in it lets a reader see that anything was withheld, let alone why. Naming each withheld status with how many requirements it withheld is what lets them put the population back together. This is the shape REQ-p00019-A asks of a report that omits something, and it is stated here rather than by declaring `Satisfies: REQ-p00019`: declaring the template would oblige this requirement to answer all eleven of its classes, most of which it never reaches, and would clone a template subtree carrying coverage of its own -- an addition of obligation inside a change whose contract is to conserve.

### Changelog

- 2026-09-15 | 13bc6949 | - | Michael Lewis (<michael@anspar.org>) | TOOL-82: author the coverage inclusion rules moved out of REQ-d00258-F, L and Q, correcting L's scope from aggregate implemented coverage alone to the population every coverage figure is taken over, and stating the severity an expected absence resolves at (H, from F) and the disclosure of what a status withholds (I, from F's own population rule)

*End* *Coverage Inclusion* | **Hash**: 13bc6949

---

## REQ-d00292: Viewer Coverage Presentation

**Level**: dev | **Status**: Active | **Implements**: REQ-d00069

Most readers meet a coverage figure on a screen before they meet it in a report, so what the screen shows has to mean what the figure means. This requirement covers what the viewer presents a coverage state as, and how a state reached for one *Assertion* composes into the state shown for its requirement. The obligations are stated one at a time, so that a reader citing one of them can say which.

### Assertions

A. The requirement's coverage tier, the per-*Assertion* standing and the viewer's coverage filter SHALL name a given coverage condition with the same state word, drawn from one set holding full, partial, failing and missing alone.

B. The viewer SHALL give every *Assertion* a coverage standing for each coverage dimension.

C. The viewer SHALL read a requirement's standing for a dimension as full where every *Assertion* that dimension counts is full.

D. A failing test or journey SHALL make failing the standing, for the dimension it counts toward, of exactly the assertions it covers, whether it named them or named the requirement as a whole.

E. The viewer SHALL make the measures behind an *Assertion*'s standing available to a reader of that *Assertion*.

F. The viewer SHALL present a coverage standing of full, partial or failing the same way on a requirement's dimension badge and on an *Assertion*'s badge, whatever severity the dimension carries.

G. The viewer SHALL present a missing standing as an error where the dimension's resolved severity is error, and as neutral otherwise.

H. A coverage dimension's configured severity SHALL govern whether a missing or partial dimension drags a requirement's combined coverage bucket.

I. The viewer SHALL make the meaning of each coverage standing available to a reader.

### Rationale

A is the obligation the others are read through. Three surfaces ask the same question — what state is this in — and a state name is the answer all three give, so a condition cannot read partial in a filter and full on a badge. The set is closed for the same reason: the measures of REQ-d00069-L answer a different question, and a fifth state derived from them would put that question into a vocabulary that cannot hold it. The split of full into a direct and an indirect state, which this closure forbids, is what that fifth state looked like the last time it was tried.

What the viewer shows is decided by the coverage and by nothing else. A state that presented differently depending on how severely a project treats the dimension would let two projects look at the same estate and read different answers off it — the divergence REQ-d00258 exists to prevent, arriving through the display rather than through the arithmetic. Severity has a job, and it is the one H names: how much a shortfall costs, not what it looks like. H reaches only the two standings severity can speak for -- a failing dimension drags whatever severity it carries, because REQ-d00258-T makes a failure decisive for the dimension it lands in.

A missing state is the exception, and it is barely one. Nothing at all is a different fact depending on whether anything was owed, and a project that expects no user-acceptance testing is not looking at a gap when it sees no journeys. Presenting the absence as neutral says that; presenting it as an error says the opposite. G reads which of the two it is off the severity the dimension resolves at, because that is where the estate already keeps how much a condition costs: REQ-d00291-H raises it to error for a level that declared the expectation, REQ-d00258-S holds it neutral where the dimension counts nothing, and the project's own configuration answers the rest. It is deliberately not read off whether the condition is reported as a gap somewhere, because the two are set separately: a requirement awaiting a journey is reported at its own configurable severity, and a badge keyed to that would go red for a project that wanted only the finding raised. Presenting an unowed absence as neutral is also what licenses showing nothing for it at all, since nothing is what a reader is owed about an absence nobody expected.

C and D divide a requirement's standing between them. C composes upward, and D settles where a failure lands. They are separate because the failure rule is the one that is easy to get wrong: a failing test says something about the assertions it covers and nothing about their siblings, and a requirement whose every *Assertion* reads failing because one test failed has reported four defects where there is one. REQ-d00277-C makes a single failure decisive for the *Assertion* it lands on; D is what keeps it from being decisive for the others. C states the full half of the composition and no more, because the other half is not about composition at all: REQ-d00258-T carries a failure to the dimension as a whole wherever that dimension is shown, in a figure and on a badge alike, so restating it here would be the second authority this split exists to remove.

E is what replaced a caveat. A standing is a word, and a word cannot say how much of itself came from evidence naming this *Assertion* and how much from evidence naming its requirement. The measures can, and REQ-d00258-J bars annotating the word instead of publishing them, so a reader who wants the difference has to be able to reach it from the *Assertion* in front of them.

I is about a reader who has only the screen. A state name is a term of art, and someone who has not read this document has to be able to find out what it means; where that is given is the viewer's business and a legend is only the obvious place. The other thing a screen owes such a reader -- that the presentation itself is the project's to choose -- holds over every presented state at once rather than over the standings this requirement forms, so it is stated on its own in REQ-d00293.

REQ-p00019 is not declared here either. Nothing this requirement obliges is a report that omits or substitutes something -- what a standing cannot say for itself is answered by E and by REQ-d00258-J -- so declaring the template would oblige an answer to all eleven of its classes for the sake of none.

### Changelog

- 2026-09-15 | db9415cd | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-09-15 | affdd930 | - | Michael Lewis (<michael@anspar.org>) | TOOL-82: author the viewer coverage presentation obligations moved out of REQ-d00258-D, E, G and H; key a missing standing's presentation on the severity it resolves at (G, from D), bound severity's drag to the missing and partial standings (H, from D), and state where a standing's meaning is given rather than naming the legend (I, from D and G); the configurability of presentation itself is REQ-d00293

*End* *Viewer Coverage Presentation* | **Hash**: db9415cd

---

## REQ-d00293: Configurable Viewer Presentation

**Level**: dev | **Status**: Active | **Implements**: REQ-d00069

How a coverage standing or a severity looks on a screen is a project's choice rather than the tool's. The obligation is stated on its own because it holds over every state the viewer presents at once, whatever states there turn out to be.

### Assertions

A. A project SHALL be able to configure how the viewer presents each coverage standing and each severity.

### Rationale

A project reads its own estate, often through colors chosen to match something outside this tool, and a presentation fixed in the program would leave it nothing to say. This is the same settlement REQ-d00258-K reaches for the words a dimension is reported under, reached here for how a state looks; the two are separate because a project may want one without the other.

It is one assertion and its own requirement rather than an assertion inside the requirement that forms the standings (REQ-d00292) or the one that fixes the vocabulary (REQ-d00258), because it is a property of the whole presented surface and not of any one set of states. Stating it where the standings are formed would tie it to those standings, and a severity is not one of them. A citation naming this requirement is then saying that presentation is configurable at that point, which is what the sites resolving a state to its presentation are doing, and nothing more.

### Changelog

- 2026-09-15 | 31848b5c | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-09-15 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-82: state the configurability of viewer presentation as a requirement of its own, holding over coverage standings and severities alike, moved out of the draft REQ-d00292-J

*End* *Configurable Viewer Presentation* | **Hash**: 31848b5c

---

## REQ-d00274: Uncredited Coverage Evidence

**Level**: dev | **Status**: Active | **Implements**: REQ-p00015

Coverage dimensions are chained: one dimension counts only the assertions another dimension already covers. Evidence can therefore name an *Assertion* its dimension does not count, and so contribute to no answer the tool gives. This requirement obliges the tool to say that the evidence exists and reaches nothing, rather than let it disappear into a denominator it was never in.

### Assertions

A. Where evidence for a coverage dimension names an *Assertion* that the dimension does not count, the tool SHALL report the evidence, the *Assertion* it names, and the dimension the evidence does not reach.

B. Whether a dimension counts an *Assertion* SHALL be decided by the same rule that produces that dimension's figures under the project's own configuration, so that what is reported as uncredited is exactly what the project's coverage answers leave out.

C. The severity of the report SHALL be what the project configures for it, and SHALL be an error where the project configures nothing.

D. The report SHALL name the file and the line the evidence was written on, and SHALL distinguish evidence that only names the *Assertion* from evidence that also carries a result.

E. Reporting SHALL NOT alter what the evidence credits: the *Assertion* SHALL remain uncounted by that dimension, and the reported evidence SHALL NOT enter any coverage figure on any measure.

F. Where a dimension counts no *Assertion* of a requirement at all, the tool SHALL report that once for the requirement rather than once for each *Assertion* the evidence names.

G. A citation in a scanned test file that binds to neither a test nor its file SHALL be reported.

H. A citation that binds to neither a test nor its file SHALL contribute no coverage to the assertions it names.

I. If a result other than a file-level *Result Record* binds to tests only through the file that holds them, then the tool SHALL report that result, naming the artifact that holds it and the tests it could have bound to.

J. The severity of the report of results that bind only through a file SHALL be what the project configures for it, or a warning where the project configures nothing.

K. A report that itemises the evidence behind its coverage figures SHALL state the number of results that bind only through a file apart from those figures, exactly where any exist, whatever severity the project gives their finding.

### Rationale

An error default is the honest reading of what the condition means. A test that names an *Assertion* nothing implements is one of two defects: the implementation exists and its `Implements:` reference was never written, or the test is aimed at an *Assertion* it does not exercise. Neither is a matter of style, and both cost the estate the same thing — a requirement that reads as untested when it is tested, or as tested when it is not. A warning would leave the author to decide which of those two they are looking at without telling them there is a decision to make.

B ties the report to the project's own arithmetic rather than to a measure named once here, because the two must not be able to drift apart: a finding that an *Assertion* went uncounted is only true if that same *Assertion* is uncounted in the figures the project reads. Satisfying B is therefore a matter of reading one definition rather than restating it — a second statement of what a dimension counts is a second thing to keep in step, and the report would eventually contradict the numbers beside it. A dimension counting whole-requirement evidence is the ordinary case: an *Assertion* credited only that way is inside the dimension and a test naming it credits normally, so an estate that annotates implementation per requirement and tests per *Assertion* is not reported wholesale for a pattern the tool encourages elsewhere.

A and B divide the question between them. B settles what the dimension counts, which is the figures' business; A settles what the evidence names, which is not a matter of measure at all. Whole-requirement evidence names the requirement, and crediting it to every *Assertion* is the indirect measures' doing rather than the author's, so an *Assertion* reached only that way was named by nobody and cannot be reported as though evidence were aimed at it. F is where such evidence is answered, against the requirement it did name.

This is not the question REQ-d00258-M answers. That assertion governs surfaces listing what remains to be done, which read the immediate direct measure so an *Assertion* with no evidence naming it cannot hide behind its requirement's. Here the *Assertion* is not missing evidence; it has evidence that credits nothing.

I, J and K answer for a result the tool read and then declined to count. A result that says which file it came from and not which test produced it binds to every test in that file, and REQ-d00254-G withholds its credit, because crediting it would credit assertions of tests that possibly did not run. Without a report, a suite whose results all bind that way reads as a suite with no evidence, and a reader looks for a test nobody wrote. The default is a warning because the cause is usually the producer of the results rather than the project, and a project cannot always change its producer. K keeps the count in the report whatever the finding's severity: a severity governs whether a finding is raised, and a reader who turns the finding off has not asked the tool to hide what it read.

### Changelog

- 2026-10-06 | 56658f72 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-10-06 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-143: a citation bound to its file is neither reported nor withheld, and a file-level result is not reported as binding only through its file (G-I)
- 2026-10-01 | bf276438 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-10-01 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-96: a result that binds only through the file holding its tests is reported, at a warning by default, and a report itemising its evidence states their number whatever that finding's severity (I-K)
- 2026-08-25 | 01a8f7d7 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-24 | b29be09f | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-24 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-66: a citation binding to no test is reported and credits nothing
- 2026-08-18 | 2f1e6599 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-08-17 | b7624174 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: add missing changelog section

*End* *Uncredited Coverage Evidence* | **Hash**: 56658f72

## REQ-d00276: Tests Outside the Requirement Estate

**Level**: dev | **Status**: Draft | **Implements**: REQ-p00015

A test that no requirement claims still runs, and still passes or fails. Nothing about it reaches a coverage figure, because coverage answers for requirements and this test belongs to none. This requirement obliges the tool to report those tests as a set of their own, so that work happening outside the estate reads as work rather than as silence.

### Assertions

A. Tests that reach no requirement SHALL be reported together as their own set, and reporting them SHALL NOT credit or discredit any coverage figure.

B. The report SHALL say what each such test returned, distinguishing one that passed, one that failed, and one awaiting a result.

C. A failing test that reaches no requirement SHALL be reported, and SHALL be a warning where the project configures nothing.

D. The report SHALL name the file and the line each reported test was written at.

E. A scanned test file that no configured target can execute SHALL be reported.

### Rationale

The two states this set holds are different problems wearing one shape. A test that fails and belongs to nothing is most often a defect in the test itself -- aimed at something that no longer exists, or never named what it was for -- and it cannot be found through any requirement, because it hangs off none. A test that passes and belongs to nothing is work the estate cannot see: either its `Verifies:` was never written, or it exercises something no requirement claims, and which of those it is only the author can say.

Neither belongs in a coverage figure, and putting them there is what the figures exist to avoid: a set of tests that reaches no requirement is exactly the population coverage is not measuring. Reporting them separately is the only way both facts stay true at once -- the figures stay about requirements, and the tests stop being invisible.

C defaults to warning rather than error because the condition is not always a defect. A repository legitimately carries tests for things it has not written requirements for. What is not legitimate is not knowing.

### Changelog

- 2026-08-24 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-66: a scanned test file nothing configured can run is reported

*End* *Tests Outside the Requirement Estate* | **Hash**: ca4cd1fc

---

## REQ-d00288: Journeys That Validate Nothing

**Level**: dev | **Status**: Draft | **Implements**: REQ-p00015

A journey earns its place by validating something. One that validates nothing still reads as a finished journey -- it has an actor, a goal and steps -- and reaches no requirement and no figure. This requirement obliges the tool to report those journeys, so that a reader learns of one from the report rather than from a *Traceability Matrix* that omits it without saying so.

### Assertions

A. A journey that produces no validating relationship SHALL be reported, and reporting it SHALL NOT credit or discredit any coverage figure.

B. The report SHALL name the file and the line each reported journey was written at.

C. A journey whose declaration yields no target SHALL be distinguished from one whose targets resolve but fall outside what the report counts.

D. A journey whose declared target is a placeholder SHALL be reported as awaiting the requirement it will validate.

E. Reporting a journey that validates nothing SHALL be informational where the project configures nothing.

F. A journey SHALL be judged on the requirements it validates that the report counts, and a report of it SHALL state what it was credited with and the levels it was judged over.

### Rationale

The unit of *Traceability* is the edge. A requirement carrying no assertion is a defect the report already names; a journey carrying no validating relationship is that same defect seen from the other end, and it is the harder of the two to see, because such a journey is complete in every other respect. Nothing about it is missing on the page.

C separates two conditions whose remedies differ. A journey whose declaration yields no target -- because none was written, or because what was written names nothing this estate holds -- is an authoring defect, and only its author can repair it. A journey whose declared targets resolve but fall outside what a report counts is a question about scope -- the journey may be right and the selection too narrow, or the requirement may sit at a level the reader did not ask for -- and it is answered by changing the question rather than the journey.

D exists because a journey written ahead of the requirement it will validate is a legitimate state and a common one. Left unmarked it is indistinguishable from an author who forgot, and the tool would have to report both the same way or neither. A target the author declared as not yet chosen says which of the two this is, in the place a reader is already looking.

F settles what a journey is judged against. Every journey declared is examined -- a journey is never dropped from the report for pointing outside the selection, because a defect in one is worth knowing about wherever it points. What the selection narrows is the list of requirements the journey is credited with. Being credited with one counted requirement is enough, so every journey reported is credited with nothing -- and saying so, together with the levels it was judged over, is what separates a journey that is wrong from a selection that is narrow. Without the levels a reader cannot tell which it is, and would have to go and read the configuration to find out.

E is informational because repositories carry journeys in this state today, and a rule that fails a run the first time it appears teaches projects to switch it off rather than to look at it. A project that wants the condition to bite says so.

### Changelog

- 2026-09-09 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-91: a journey is judged on the requirements the report counts
- 2026-09-09 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-91: a journey producing no validating relationship is reported

*End* *Journeys That Validate Nothing* | **Hash**: 184a67af

---

## REQ-d00277: Coverage Dimensions

**Level**: dev | **Status**: Active | **Implements**: REQ-d00069

Each coverage dimension answers a different question about a requirement, conferred by a different relationship and read for a different purpose. They are stated one at a time so that one can be added, redefined or withdrawn without disturbing the others.

### Assertions

A. Implemented SHALL count an *Assertion* credited by an `Implements:` citation, by coverage conducted to it, or inherited through an INSTANCE or INTEGRATES relationship, measured over every *Assertion* of the requirement.

B. Tested SHALL count an *Assertion* credited by a `Verifies:` citation, measured over the assertions Implemented counts.

C. Passing SHALL count only an *Assertion* where a test declared against that *Assertion* returned a passing result and no such test returned a failure, measured over the assertions Tested counts.

D. UAT Covered SHALL count an *Assertion* a journey `Validates:`, measured over every *Assertion* of the requirement.

E. UAT Passed SHALL count an *Assertion* whose validating journey returned a passing result, measured over the assertions UAT Covered counts.

### Rationale

A dimension is a question, not a label. Implemented asks whether anything was built; Tested whether what was built is exercised; Passing whether the exercise succeeded. UAT Covered and UAT Passed ask that same pair of a user journey. A reader choosing between them is choosing which question to ask, so each is stated on its own and none is defined as a variation of another.

The denominator is part of the definition. Tested measured over every *Assertion* would report an estate as untested when it is merely unbuilt, and those two call for different work.

A single failure is decisive for the *Assertion* it lands on: C requires that no declared test returned a failure, because a passing sibling test does not retract a failure a test reported. How a failure reaches the requirement as a whole is a reporting rule, not a definition, and stays with the surfaces (REQ-d00258-T).

The magnitude a dimension credits is governed by REQ-d00069-M, so a journey verified in part credits in proportion without any dimension restating the rule.

The word each dimension is reported under is configurable (REQ-d00258-K); the names used here are the defaults, not the definitions.

### Changelog

- 2026-08-19 | b097dcd7 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash, add missing changelog section

*End* *Coverage Dimensions* | **Hash**: b097dcd7

---

## REQ-d00283: Test Target Groups

**Level**: dev | **Status**: Draft | **Implements**: REQ-o00051

A project's test targets are not alike in what it costs to run them. Some are a
compilation away; others need a live backend, a device farm, or an account
somebody pays for. Groups are how a project says which of its targets a run is
about.

### Assertions

A. Every test target SHALL belong to one or more groups.

B. Every test target SHALL belong to the group `all`.

C. A test target that claims no other group SHALL belong to the group `default`.

D. A run that names nothing SHALL execute the targets of the group `default`.

E. A run SHALL name a group wherever it names a target, and a group so named SHALL stand for every target belonging to it.

F. A test target SHALL be able to claim any declared group, and SHALL NOT claim a name no declaration and no reservation defines.

G. A project SHALL be able to declare any number of groups, each declared with a keyword unique among every group name and every test target name, the reserved names included, and a description of what the group is for.

H. A run naming something that is neither a configured target nor a group the project admits SHALL be refused rather than resolved to no targets.

I. A run SHALL execute every target it names.

J. Where a run reads results without executing test targets, the system SHALL let the run state explicitly that it selects no test target.

K. If the project configures a test target, and the selection of a run reaches no test target, and the run does not state explicitly that it selects no test target, then the system SHALL refuse the run.

L. When the system refuses a run that reads results without executing test targets because its selection reaches no test target, the system SHALL tell in the refusal how the run states explicitly that it selects no test target.

M. If a run that executes test targets selects no test target, then the system SHALL refuse the run.

N. When the system refuses a run that executes test targets because its selection reaches no test target, the system SHALL list in the refusal the targets and groups the run can name.

O. When the system refuses a run that names no target and no group because its selection reaches no test target, the system SHALL tell in the refusal that the group `default` holds no test target.

P. A run SHALL be able to name the test targets whose results it expects, separately from the test targets it executes.

Q. A run SHALL expect the results of every test target it executes.

R. If a test target that a run executes or expects has no results, then the system SHALL report the results of that target as missing.

S. If a test target that a run neither executes nor expects has no results, then the system SHALL report that target as not run rather than as missing results.

T. The system SHALL judge whether the results of a test target are missing by the same rule whether the system reads them from a file or from the output of the runner.

U. A run SHALL expect no test target of another member of the federation unless the run names that target.

V. If a test target declares coverage and has none, and the run executes or expects that target or its results are present, then the system SHALL report the coverage of that target as missing.

W. Where a run names a test target or a group of another member of the federation, the system SHALL resolve that name by the test targets and groups that member declares.

X. The system SHALL reject at configuration-validation time a test target name or a group keyword that contains the character `:`.

Y. If a run that does not execute test targets is given a selection of targets to execute or a request to stop at the first failing target, then the system SHALL refuse the run.

### Rationale

The cost of a target is not something the tool can read off its configuration, and it is not the tool's judgement to make. What the tool can do is let the project say it once, in a place a reader of the configuration will find, and then honour it. A description is required with each declaration for that reason: a group called `slow` tells a newcomer nothing about whether their change should have run it, and the declaration is the only place that explanation has to live.

B makes `all` a membership rather than a selector, so E needs no exception for it: selecting `all` selects every target by the same rule that selects any other group, and nothing has to know that one name means something different from the rest.

C is what keeps this addition from changing what an existing project's run does. A project that declares no groups has every target in `default`, so the targets a bare run executes are the targets it executed before. The capability arrives inert and is switched on by declaring a group, which is the only way to introduce a selection mechanism into an estate where reports are already committed.

F and H are the same discipline reached from the two directions a name arrives from. A group that exists because a target claimed it can never be wrong, so a misspelling in configuration silently creates a group nobody selects and quietly removes that target from every run. A selection that resolves to nothing is indistinguishable, in the report it produces, from a selection whose targets all passed — and the second is the reading a reader will reach for. In both directions the undefined name is refused, because refusal is the only answer neither can be misread.

G requires uniqueness across every group name rather than across the declared ones, which is what bars a project from declaring `all`, `default` or `none`. Their meanings are fixed by B, C, D and J; a project able to attach its own description to any of them could describe something the tool does not do, and a reader would have no way to tell which was true.

E and I are one idea stated from both ends, and the idea is that a group is an ALIAS. A group is a name several targets claim so a run can refer to them at once — not a second dimension targets are classified on, and not a second way of selecting to be reconciled with the first. So a run has ONE thing it does: it names targets, some of them by a name standing for several, and it executes what it named. There is no rule about what two selectors mean together because there are not two selectors. The alternative, a separate group selector narrowing a target selector, has to answer a question this does not raise — what a run naming a target outside a group it also named should do — and every answer to it honours one name while disobeying the other. A reader wanting a narrower set has the exact instrument already: name the targets.

P is not a second selector of the kind E rules out. E concerns which targets a run executes; P concerns which results a run requires to be there, and the two are separate questions. A tier can produce its results in an earlier job and leave them for a later run to read, and that later run has to be able to say it requires them without executing them again. A name in P stands for targets exactly as a name in E does, and a name that stands for nothing is refused as H refuses it. Q is the link between the two: a run that executes a target requires what that execution produces.

R and S divide one fact, a target with no results, by the question the run asked. A target nobody executed or asked for has not run, which is information; a target the run executed or required that left nothing is a fault somebody must fix. Without the division the fault fires for every tier a run did not touch, so no project declaring tiers can treat it as a failure, and then it catches nothing. V applies the same division to coverage, and adds one case: a target whose results are present has run, so coverage it declares and did not leave is missing whatever the run expected. T keeps the division the same however a target delivers its results. U keeps a repository's run from failing on targets another repository declares for its own runs. W is how a run names one of those targets when it does require it: the member that declares a target is the only one that knows which targets a name of its stands for, so a group of that member expands by that member's declarations and never by the invoking repository's. X keeps such a name readable: `:` separates the parts of a node identifier and a namespace never holds one, so a run can write a member's namespace before the name it qualifies only while no target or group name can hold one either. A target whose run has not ended has no results a reader can rely on, so R reports an expected one as missing: a job that died leaves a *Result Fingerprint* with no end, and a gate that expects its target fails rather than passing over it.

Y is H's discipline applied to a run that executes nothing. A selection of targets to execute and a request to stop at the first failing one are read only by a run that executes, so a run that does not execute would accept them and read nothing; refusing them is the only answer the reader cannot mistake for a selection that took effect. A run of that kind that needs to say which results it requires says so with P.

G carries the cost of that aliasing, and it is the whole cost. One namespace means a name cannot be a target's and a group's at once, so a configuration holding both is refused when it is read rather than resolved by a precedence rule — a precedence rule being a thing every reader of that configuration would afterwards have to know. What makes the aliasing safe beyond that is that a run says which targets it executed, so what an invocation resolved to is answerable by looking at the run rather than by knowing any of this.

### Changelog

- 2026-10-02 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-123: a target whose run has not ended has no results, so an expected one reports them missing (R Rationale)

*End* *Test Target Groups* | **Hash**: 2e819a81

## REQ-d00284: How a Result Names Its Test

**Level**: dev | **Status**: Draft | **Implements**: REQ-o00051

A results file says which test produced each result. Some name the test's source
file; others give only a name whose meaning depends on the tool that wrote the
file. This says how that name is read.

### Assertions

A. Each test target SHALL declare how its results name the test that produced them.

B. A result SHALL be matched to a test only where its name picks out exactly one test scanned for that target.

C. A result matched to no test SHALL be reported, saying whether its name picked out no test or more than one.

D. A location that a reporter records SHALL be read as the place where a test is declared only where that location names a source file of a kind that the tool scans for tests.

E. Where a result records no usable line at which its test is declared, the system SHALL bind that result to the test in its source file whose full name is equal to the name that the result records.

F. Where a result records a usable line at which its test is declared, the system SHALL resolve that result at test scope by that line alone.

G. The full name of a test SHALL be the descriptions of the groups that enclose that test and the description of that test, in order, separated by single spaces.

H. Where the tool cannot read as literal text the description of a test or of any group that encloses that test, or cannot tell which groups enclose that test, that test SHALL have no full name.

### Rationale

When a results file names the test's source file there is nothing to work out. When it does not, all the tool has is a name -- `epistaxis-diary.spec.ts`, say, or `tests.test_login` -- and what that name refers to depends entirely on the tool that wrote it. The tool currently assumes a Python module path. That is right for one producer and wrong for every other, and it fails quietly: the name matches no test, the result is dropped, and the coverage figure that follows reads zero. Accurate about what the tool could read, and misleading about what was actually run.

A asks the project to say what the name is rather than leaving the tool to guess. Which form a producer writes is a fixed fact about that producer, so it only has to be said once. The reporter says what its format usually carries and a target may say otherwise, because several producers write the same format and disagree about what goes in that field. This is the same arrangement REQ-d00254-O makes for the line numbers a producer counts.

B keeps the match strict. The tests it looks among are the ones scanned for that target: a name matching a file some other target scans says nothing about where this result came from. Requiring a single match matters because a result attached to the wrong test looks exactly like one attached to the right test in every figure afterwards. It also rules out trying a second reading when the first finds nothing, which would rescue some results and misattach others with no way to tell the two apart later.

C makes the failure visible. A result matching nothing is not an error where it happens, so without C nothing mentions it and the only sign is a coverage figure lower than expected. Saying whether the name matched nothing or matched several tells an author which problem they have: a name pointing at a file that is not there, or two files sharing one name.

D, E and F cover a producer that records a location which is not a source line. A Dart test run in a browser executes a compiled script, and the runner records a line of that script, which is no line of the Dart file. Reading that line against the Dart file binds the result to whichever test happens to start there. D refuses such a location, so the result keeps only its source file and its name.

G defines the full name as the Dart runner records it, so the name a result carries and the name the scan reads can be compared. H follows from where a name is decided: the tool knows a description only where the source writes it as a literal, because an interpolated description is decided when the test runs. A test whose enclosing groups cannot be told is in the same position. A test with any part of its name unknown has no full name, so no result binds to it by name. A name that picks out no test or several leaves the result bound only through its file, so it credits nothing and is reported as a result naming no test (REQ-d00274-I); C has that report say which of the two happened. F keeps a name from overriding a line at test scope, because a line is the stronger identity and two tests can share a name. It leaves step scope alone: a result naming a journey step binds to that step's tests first (REQ-d00254-G).

### Changelog

- 2026-10-03 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-123: a recorded location is a declaration only where it names a scanned source file, and a result recording no usable line binds by its test's full name (D, E, F, G, H)

*End* *How a Result Names Its Test* | **Hash**: f814df89

## REQ-d00294: Each Result Record Is a Result of Its Own

**Level**: dev | **Status**: Draft | **Implements**: REQ-o00051

A test that runs in more than one environment produces more than one result. Each
of those results is a *Result Record* in its own right, and each one says something the
others do not. This says how one result is told from another.

### Assertions

A. Every *Result Record* a producer wrote SHALL be held as a result of its own, identified by the place it was recorded in and its position among the *Result Records* in that place.

B. <RETIRED> identified a result that reached the tool through a command's output. Every result is read from an artifact, and A identifies it.

C. Each test target SHALL declare where, if anywhere, the environment a result was recorded in is read from. A result SHALL carry an environment only where a source for one is declared.

D. Where a declared source cannot yield an environment, the tool SHALL report that it derived none.

E. A test SHALL read as failing where any of its own results failed.

F. An environment a result carries SHALL be presented beside that result, and a test SHALL be named the same way whether or not its results carry an environment.

G. Where a failing result was executed by a file other than the file that declares its test, the report of that failure SHALL name the file that executed it.

### Rationale

One test run across twenty devices writes twenty *Result Records*, and until each one is
held apart from the rest they are one result. Nineteen verdicts then go missing
with nothing said about them, and a test that failed on one device reads as
passing. An environment on the result and a discriminator in its identity are the
whole of the answer.

A puts identity in the *Result Record* rather than in what it met on arrival. The
place a *Result Record* was written is known for every result an artifact holds, and the position
within that place separates *Result Records* that agree about everything else. A scheme
that separated them only where two of them clashed would make identity depend
on the order they were read, which is not a fact about the result. The
rule speaks of *Result Records* because that is what a producer writes. Whether a producer
writes one *Result Record* for each try of a test is the producer's business, and A holds
either way.

C asks the project to say where the environment is written, because it is written
in a different place in each grid: a path an artifact sits under in one, a field
the *Result Record* carries in another. The reporter says what its format usually does and
a target may say otherwise, which is the arrangement REQ-d00284-A already makes
for the name a result gives its test. A source has to be declared before a result
carries an environment at all, because the same field means the machine that ran
the tests for one producer and the environment under test for another. A label
naming the wrong thing is worse than no label, since a reader has no way to know
which they are reading.

D is what happens when the declared source is there but says nothing definite --
a path pattern loose enough that more than one part of it could be the
environment. The tool says it derived none. A guess would be indistinguishable
from a reading, and the reader would carry it into every figure afterwards.

E is about one test's own results. A test run in twenty places has twenty
verdicts and the pessimistic one governs, because a test that fails anywhere has
found something. REQ-d00254-A answers a different question, barring a verdict
read off other tests' results; this one is about a test's own, so the two stand
together. It is stated because holding each *Result Record* apart makes it newly
visible: a test passing in nineteen places and failing in one now reads as
failing, and a reader should meet that rule here rather than discover it.

F is what makes the results worth telling apart. An environment recorded against
a result belongs to that result and is shown there. It is not attached to the
name of the test, because the test is one test wherever it ran, and a test whose
results record no environment is named exactly as it is named now.

G applies the same principle to one scenario that several runner files execute. Each run is a result of the one declared test, and E makes any failure govern. A reader who sees that the test failed cannot fix it without knowing which run failed. The file that executed the run is that fact, so the report names it.

### Changelog

- 2026-10-14 | - | - | Michael Lewis (<michael@anspar.org>) | B retired: no result reaches the tool through a command's output
- 2026-10-02 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-123: name the result record with the Defined Term Result Record, and retitle the requirement after it

*End* *Each Result Record Is a Result of Its Own* | **Hash**: d7316f92

## REQ-d00322: Evidence Snapshot

**Level**: dev | **Status**: Draft | **Implements**: REQ-o00051

A project stores the results of its test suites with each change, and a reader verifies that those results describe that change.

### Assertions

A. The system SHALL write an *Evidence Snapshot* from the results of a selection of test targets.

B. When a completed run of the current tree did not execute a selected target in full, the system SHALL refuse to write the *Evidence Snapshot* with a message that names that target.

C. An *Evidence Snapshot* SHALL hold, for each result, the target, the file and line that declare the test, the test name, the file that executed it where that file differs, the outcome, and the skip reason where one is given.

D. An *Evidence Snapshot* SHALL hold the digest of the tree its results describe, each selected target with the digest of its inputs, and the facts the project declared about the run.

E. Two *Evidence Snapshots* written from runs of the same tree with the same outcomes and the same declared facts SHALL be identical, byte for byte, apart from the file that holds durations and printed output.

F. An *Evidence Snapshot* SHALL hold the *Traceability* report, rendered from the *Evidence Snapshot* and the *Specification* alone.

G. For each assertion, the *Traceability* report SHALL name the code that implements it, the tests that verify it, and each test's outcome, by repository-relative file and line.

H. The system SHALL compare an *Evidence Snapshot* with one derived from the current results and SHALL report each test whose outcome differs, each result present on one side only, a tree digest that differs, a declared fact that differs, and a *Traceability* report that differs.

I. The comparison SHALL return a non-zero exit code when any difference exists, and 0 when none exists.

J. Where a target has no results of its own, the system SHALL read that target's results from the *Evidence Snapshot* the project names, and SHALL tag them carried.

K. Where an *Evidence Snapshot*'s tree digest differs from the digest of the current tree, the system SHALL report the *Evidence Snapshot* as stale.

L. Where a federation member names an *Evidence Snapshot* and holds no results of its own, the system SHALL read that member's results from that member's *Evidence Snapshot*, judged against that member's tree.

M. The system SHALL keep each result's duration and printed output beside the *Evidence Snapshot*, and SHALL exclude them from the comparison.

N. No name SHALL appear as a JSON key beside a digest in an *Evidence Snapshot*.

O. A target whose results are carried SHALL owe no coverage file in the build that carries them.

### Rationale

An *Evidence Snapshot* lets a reader cite a commit's test results without running the suites, and lets CI confirm that the results committed with a change describe that change. H is the primary use: a new run is compared with the committed snapshot, test by test.

B refuses evidence that does not describe the tree the snapshot is bound to. A *Retained Result* describes the tree of an earlier run, so a snapshot holding one would state an outcome that the tree it is bound to never produced.

C excludes durations, timestamps, absolute paths, invocation identifiers and failure messages because each varies between runs of an unchanged tree. E depends on that exclusion. M keeps the measurements a timing guard prints, so they are not lost, and keeps them out of the comparison, so a measurement never fails a verification.

D binds the results to a tree. The digest covers every file git tracks or has staged, apart from the snapshot itself, so a snapshot written over uncommitted work does not match the commit CI checks out. A target's digest covers the same files, because a file git ignores exists only where the run executed, and E would fail between a working tree and a clone.

J and L make the snapshot the source of a member's results in a federation, where a member checkout has run nothing. A target that ran in the tree, or that the current run executes, has results of its own even where it left none, so the snapshot never stands in for a run that produced nothing. K stops a snapshot of another tree from reading as current. O follows from J: a target whose results are carried did not run in the tree that carries them, and the snapshot holds no coverage, so a missing coverage file is not a fault there. A consumer that federates a member with a snapshot then passes its own coverage checks.

N follows the rule the *Result Fingerprint* follows: a secret scanner reads a secret-like key beside a long hexadecimal value as a leaked credential.

### Changelog

- 2026-10-02 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-123: an Evidence Snapshot records a tree's test results and is verified against a new run

*End* *Evidence Snapshot* | **Hash**: 71339a95

## REQ-d00281: Level Vocabulary of a Reported Graph

**Level**: dev | **Status**: Draft | **Implements**: REQ-p00015

A report that groups requirements by level draws those groups from somewhere, and the graph a report is computed over is not the same thing as the configuration it was invoked under. A federated graph holds every member's requirements, and the levels they carry are the union of the members' vocabularies. This requirement fixes which of the two the grouping follows.

### Assertions

A. Every level carried by a requirement a report includes SHALL form a group in that report.

B. Every requirement a report includes SHALL fall in exactly one of that report's groups.

C. Whether the configuration a report is produced under defines a requirement's level SHALL NOT decide whether that requirement is counted in a figure the report aggregates.

D. Where a requirement carries a level the configuration a report is produced under does not define, the tool SHALL report that requirement together with the level it carries.

E. A group formed from a level the configuration does not define SHALL be ordered after the groups formed from levels it does define.

F. Where a requirement names a parent with `Implements:` or `Refines:` and either of the two carries a level the configuration does not define, the tool SHALL report that relationship, naming the requirement, the undefined level and the configuration file that declares the levels.

G. The tool SHALL judge whether one level may implement another only where the configuration defines both levels.

### Rationale

The subject of a report is the graph, and in a federation that graph is an assembly: each member declares its own levels, and every requirement any member holds is part of what the report is about. Forming the groups from the invoking configuration instead makes the report's shape a fact about who asked rather than about what was asked, so a member whose vocabulary differs from the asker's contributes requirements the report has nowhere to put. Drawing the groups from the requirements themselves is what makes one graph yield one answer whoever runs the report, and it is the same settlement REQ-d00251-L reaches for identifiers, reached here for the vocabulary a report is organised by.

A and B are the two halves of accounting for every requirement, and neither is sufficient alone. A says no requirement's level is missing a group; B says each requirement lands in one group and is not divided between several or counted in two. Without B a report could satisfy A and still misstate its totals; without A a requirement can be complete inside a group that was never formed, which is a completeness nothing checks. Stating both is what lets a reader add the groups up and get the report back.

C is where the asymmetry between a requirement's level and its status is deliberate. A status carries a role the project assigns it, and that role is a statement about whether the obligation is live — a withdrawn requirement genuinely should not drag a coverage figure, so status decides membership in that figure. A level says who the requirement is for and at what altitude it sits; it makes no claim about whether the obligation is owed. A requirement at a level this configuration happens not to define is real work somebody owes, and dropping it flatters every figure it would have lowered. C bars the definedness of the level from deciding the question, which leaves a reader's own selection free to narrow a report deliberately — a narrowing REQ-p00084 governs, and which discloses itself.

D is REQ-p00015-A reached by a second route. Content excluded from an answer is reportable whether it was refused admission or admitted and then passed over, because the reader cannot tell the two apart from the answer they are holding. It also catches the case no comparison between configurations would: a single repository where a level was misspelled on a requirement, or removed from the configuration while requirements still carry it, has no second configuration to differ from, and the requirements simply stop being counted. Naming the requirement and the level it carries is what turns that into something an author can act on, rather than a figure that quietly moved.

E settles an ordering that would otherwise be decided independently by each surface, and decided differently. The levels a project defines are ordered by the ranks it gave them; a level it did not define has no rank to be ordered by, and inventing one would put it somewhere a reader has no way to predict. Placing such groups after the ranked ones keeps the familiar shape of a report intact and gathers what the configuration does not account for in one place, where D's report is about the same requirements.

F and G separate two conditions that a single judgment would merge. The levels a configuration defines each declare which levels they may implement, so a relationship between two defined levels is judged against a rule the project wrote. A relationship involving an undefined level has no such rule: nothing the project declared permits it or forbids it, and reporting it as a forbidden relationship would claim a decision the project never made. G keeps that judgment to the relationships a rule speaks to. F reports the rest as what it is, a relationship the configuration cannot speak to, and names where levels are declared because that is where an author resolves it, by declaring the level or correcting the one the requirement carries. The two are distinct conditions, so a project that accepts every deviation it declared rules about has not thereby accepted a level it never declared.

*End* *Level Vocabulary of a Reported Graph* | **Hash**: f1b33fc4

## REQ-d00311: Test Result Freshness

**Level**: dev | **Status**: Draft | **Implements**: REQ-p00015

Test results describe the files a run saw. This requirement states when results are still current, and what a report says when they are not.

### Assertions

A. The system SHALL judge the freshness of test results for each test target separately.

B. While no input of a test target has changed since the run that produced its results began, the system SHALL treat those results as fresh.

C. If an input of a test target has changed since the run that produced its results began, then the system SHALL treat those results as stale.

D. If the system has no *Result Fingerprint* of the run that produced test results, then the system SHALL treat those results as stale.

E. When the system reports test results as stale, the system SHALL state the reason.

F. When the system reports test results as stale because an input changed, the system SHALL name a changed input.

G. The system SHALL produce no freshness finding for fresh test results.

H. The system SHALL let a runner outside the system record a run of a test target.

I. The system SHALL reach the same freshness judgement for a run that a runner outside the system recorded as for a run that the system recorded.

J. The system SHALL use every file in the repository as an input of a test target that declares no include set.

K. Where a test target declares an include set, the system SHALL use as the files among its inputs only the files that the include set selects.

L. Where a test target declares an exclude set, the system SHALL exclude from its inputs every file that the exclude set selects.

M. The system SHALL exclude from the inputs of every test target the test output location, the directory that holds the *Evidence Snapshot*, and every path that the global skip list of the project names.

N. While a run of a test target has started and has not recorded its end, the system SHALL report the run of that target as in progress in place of any judgement of the freshness of its results or its coverage.

O. When the system reports a run of a test target as in progress, the system SHALL state when the run started.

P. A result SHALL keep binding to the test it names after the tree its run executed in moves to another directory.

Q. The system SHALL report as a finding each tracked file of the repository that no test target declares as an input or excludes.

R. The system SHALL treat the environment that a test target declares, and the configuration of that test target, as inputs of that test target.

S. The system SHALL exclude from the inputs of every test target each file that version control ignores.

### Rationale

The inputs of a test target are the files whose content can change what its run reports, so results stay current exactly as long as those files are unchanged, and reuse of results from an earlier run is legitimate. The default takes every file because a missed dependency makes old results look current, which is worse than a needless run. What a run writes, and what tools keep for themselves while it runs, changes during every run, so the project names those paths in its global skip list. An *Evidence Snapshot* is written from a run's results after the run ends, so it is never an input of that run.

A run empties its output area when it starts and writes its results while it runs, so an area whose run has not finished holds results that are partial or not yet written. Judging their freshness would report a run that is still going as one that produced nothing, or as one that is complete. N reports the fact instead, and O gives the time it started so a reader can decide for themselves whether the run is still going. Whether a run that expects the target is owed those results is a separate question, which REQ-d00283-R answers.

A tree that moves after its tests ran keeps its results. A reporter often records absolute paths, and reading such a path against the new root alone matches no test, so the results read as fresh while crediting nothing. P states that property. The *Result Fingerprint* records where its run executed, so a recorded path can be read against that place.

Q restores a safety that a declared include set gives up. Where every file is an input, a change anywhere stales every target; once targets declare their inputs, a tracked file that no target takes and none excludes is a change that executes nothing, so the project is told to place it. A file excluded from the inputs of every target, such as one the global skip list names, is placed already.

R reaches what no file of the repository shows. The environment of a test target is what the project declares can change its outcomes without changing a file of the repository, such as the versions of its toolchain and the packages installed for it. The configuration of a test target is what the project declares for it, such as its command and its reporter. A run recorded on another machine, such as the continuous integration run that a worktree adopts, may differ in either, and each can change every outcome, so a difference makes the results stale and names what differs.

### Changelog

- 2026-10-02 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-123: a run in progress replaces the freshness judgement of its results, and leaves to REQ-d00283-R whether an expected target is missing them (N)
- 2026-10-02 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-123: a result keeps binding to its test after the tree its run executed in moves (P)
- 2026-10-02 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-123: name the run fingerprint with the Defined Term Result Fingerprint (D)
- 2026-10-02 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-123: the Evidence Snapshot directory is never an input of a test target (M)
- 2026-10-14 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-157: a file that version control ignores is not an input of a test target (S)

*End* *Test Result Freshness* | **Hash**: d21ac480

## REQ-d00312: Test Target Output Areas

**Level**: dev | **Status**: Draft | **Implements**: REQ-p00015

Each test target writes its results and its coverage into an area that belongs to it alone.

### Assertions

A. The system SHALL give each test target an output area of its own.

B. The system SHALL put the output areas of all test targets in one location that the project configures.

C. If a test target declares a location for its results or its coverage outside its own output area, then the system SHALL refuse the configuration with a message that names that output area.

D. When a run of a test target starts, the system SHALL provide that target with an empty output area.

### Rationale

Targets that share an output location can overwrite each other, and results that an earlier run left behind can pass for the results of a later run. An area for each target, empty whenever a run of that target starts, prevents both, and one location for every area gives the freshness judgement one place to exclude from its inputs.

*End* *Test Target Output Areas* | **Hash**: a0788b2a

## REQ-d00314: Concurrent Test Target Runs

**Level**: dev | **Status**: Draft | **Implements**: -

A run that executes several test targets can execute some of them at the same time. This requirement states which targets may overlap, which never do, and how a reader tells the output of one target from the output of another.

### Assertions

A. A project SHALL be able to set the maximum number of test targets that one run executes at the same time.

B. Where a project sets no maximum, the system SHALL use a maximum of one.

C. While the maximum is one, the system SHALL execute the selected test targets one at a time, in declaration order.

D. While the maximum is one, the system SHALL show the live output of each test target as that target produced it.

E. A project SHALL be able to declare shared resources, each with a name and a description of what the resource is.

F. A test target SHALL be able to name any declared shared resource as a resource that it uses.

G. The system SHALL reject at configuration-validation time a test target that names a shared resource that the project does not declare.

H. The system SHALL execute at different times any two test targets that name a common shared resource.

I. While fewer test targets run than the maximum, the system SHALL start each waiting test target that names no shared resource that a running test target names.

J. While the maximum is more than one, the system SHALL mark each line of live output with the name of the test target that produced the line.

K. The system SHALL report the outcome and the elapsed time of each test target together with the name of that target.

L. The system SHALL keep the output that it captures from a test target apart from the output of every other test target.

M. When a run that stops at the first failing test target meets a failure, the system SHALL start no further test target.

N. When a run that stops at the first failing test target meets a failure, the system SHALL let each test target that is already running finish.

O. A run SHALL be able to set, for that run alone, a maximum that replaces the maximum the project sets.

P. The system SHALL refuse a maximum below one, whether the project or the run sets it.

### Rationale

A project with many independent targets waits for the sum of their run times when they run one at a time, although most of them share nothing. Each target already writes into an output area of its own (REQ-d00312), so two targets never write the same file. What two targets can still share is outside the tool: a database, a network port, a device or emulator, a local service stack. Only the project knows which targets use which of these, so the project says so, and the tool never overlaps two targets that name a common one.

B keeps the capability inert until a project turns it on. A project whose targets share a database that no declaration names would otherwise see two targets corrupt each other's data on the day the tool is upgraded. C and D state what a run with a maximum of one does, which is what every run did before a maximum existed.

E, F and G follow the discipline of test target groups (REQ-d00283-F+G). A resource is declared with a description, because the declaration is the only place a reader learns what the name stands for. A target naming an undeclared resource is refused, because a misspelled resource name would otherwise silently let two conflicting targets overlap. That failure appears only as an intermittent fault in a test, far from its cause.

I makes the schedule use the room it has. A target waiting only for a free place starts as soon as one is free, and a target waiting for a resource does not hold back the targets behind it. A target's own runner owns the parallelism inside that target; this requirement schedules targets, not the tests within them.

J and K keep a concurrent run readable. Lines from targets that run at the same time arrive interleaved, so each line carries the name of the target that wrote it, and the outcome and time of each target are reported against its name. L keeps the output that a reporter reads as results apart for each target, because a reporter reading another target's lines would attribute their results to the wrong tests.

M and N define stopping at the first failure when several targets run. A target that has started is allowed to finish rather than being stopped, because a stopped target leaves a run that records a start and no end, and its results then read as in progress (REQ-d00311-N).

O lets one run depart from the project's setting without editing the configuration: a continuous-integration job on a larger machine, or a developer who needs the targets one at a time to read their output. P refuses a maximum that would execute nothing.

*End* *Concurrent Test Target Runs* | **Hash**: 228b3b98

## REQ-d00315: Stale-Only Test Target Runs

**Level**: dev | **Status**: Draft | **Implements**: -

A run can execute only the test targets whose results the current tree has made stale, and carry the results of every other target forward. This requirement states which targets such a run executes and what it does with the rest.

### Assertions

A. <RETIRED> Superseded by REQ-d00315-B.

B. A run that asks to execute only the targets whose results are not fresh SHALL execute exactly the selected test targets whose results are not fresh.

C. The system SHALL decide whether the results of a test target are fresh by the judgement that it reports under REQ-d00311.

D. The system SHALL treat a test target that has no results as a target whose results are not fresh.

E. The system SHALL treat a run of a test target that is in progress as a run whose results are not fresh.

F. A run that asks to execute only the targets whose results are not fresh SHALL treat the results of each selected test target that it does not execute as results carried from an earlier run.

G. If every selected test target of a run that asks to execute only the targets whose results are not fresh has fresh results, then the system SHALL complete the run without executing a test target.

H. A run that asks to execute only the targets whose results are not fresh SHALL state which selected test targets it executed and which it carried.

I. If a run that does not execute test targets asks to execute only the targets whose results are not fresh, then the system SHALL refuse the run.

### Rationale

The fingerprint of a target records the inputs its results were produced from, and the tool already judges from those inputs whether the results are stale. A project that wants to execute only what a change affects would otherwise write its own classifier of changes, which duplicates knowledge the tool holds and drifts from it. The project, or its continuous integration, decides when to ask for such a run; the tool supplies the decision.

B narrows the selection a run already makes rather than adding a second way to select targets. The selection still says which targets the run is about, and every target it reaches is expected (REQ-d00283-Q); freshness then decides only which of them need executing. A run that names its targets and does not ask for this executes every target it names (REQ-d00283-I).

C keeps one judgement. A target that a report calls stale is a target this run executes, and a target that a report calls fresh is one it carries. D and E answer the cases the judgement leaves open. A target with no results has nothing to carry, and a run that started and recorded no end left results that are partial or missing, so both are executed.

F makes the carried results read as they read after a selective run: they are honoured, a carried failure still fails (REQ-d00254-I), and they render as carried. G treats a run that has nothing to execute as a run that succeeded, because a tree that changed no input of any selected target is the case this run exists to make cheap. H tells the reader which targets ran fresh. REQ-d00316 records the same set for a report rendered afterwards.

I applies the discipline of REQ-d00283-Y: a request read only by a run that executes targets is refused by a run that executes none, rather than accepted and ignored.

*End* *Stale-Only Test Target Runs* | **Hash**: f5931d33

## REQ-d00316: Record of the Test Targets a Run Executed

**Level**: dev | **Status**: Draft | **Implements**: -

A run that executes test targets leaves a record of which targets it executed. A later run that reads results names that record to mark those results as fresh and every other result as carried.

### Assertions

A. A run that executes test targets SHALL record the names of the test targets that it executed.

B. The system SHALL keep the record in the test output location, outside the output area of every test target.

C. The system SHALL write the record in a machine-readable form that the test-target documentation describes.

D. A record SHALL replace the record of every earlier run.

E. A run that reads results without executing test targets SHALL be able to name the test targets of the last recorded run wherever it names a test target.

F. If a run names the test targets of the last recorded run and no readable record exists, then the system SHALL refuse the run and tell how to produce a record.

G. If a run names the test targets of the last recorded run and the record names a test target that the project does not configure, then the system SHALL refuse the run and name that target.

H. Where the last recorded run executed no test target, a run that names its test targets SHALL treat that name as an explicit statement that it selects no test target.

I. If a run that executes test targets, or a run that names the test targets whose results it expects, names the test targets of the last recorded run, then the system SHALL refuse the run.

### Rationale

A report that marks results as fresh or carried needs to know which targets ran fresh. Without a record, the reader passes those names by hand or reads them out of the output of an earlier command, and a name typed wrong marks the wrong results as fresh.

A, B and D keep one record, written by every run that executes targets, in the location that already holds each target's output area. The output area of a target is emptied whenever that target runs (REQ-d00312-D), so the record lives beside the areas and never inside one. C lets a program other than the tool read the record.

E puts the record's name in the vocabulary that already names targets and groups (REQ-d00283-E), so a reader learns no second way to select. F and G refuse rather than guess. A run with no record, or a record naming a target the configuration no longer holds, cannot say which results ran fresh, and a report that assumed an answer would mark results with a provenance nobody established. H covers a run that executed nothing, such as a stale-only run whose targets were all fresh (REQ-d00315-G): every result it left was carried, which is what an explicit selection of no target states (REQ-d00283-J).

I keeps the name to the one question it answers. A run that executes targets, and a run that states which results it expects, each ask about the run in progress, and a name standing for what an earlier run did would answer a different question.

*End* *Record of the Test Targets a Run Executed* | **Hash**: c5639977

## REQ-d00323: Carried Result Provenance

**Level**: dev | **Status**: Draft | **Implements**: -
**Refines**: REQ-d00254-I

A report that reads results from disk marks each verified figure that comes only from results of an earlier run, so a reader can tell fresh evidence from old evidence.

### Assertions

A. When every result that contributes to the verified figure of a requirement is carried from an earlier run, the system SHALL mark that figure as carried.

B. When a fresh result contributes to the verified figure of a requirement, the system SHALL show that figure without the carried mark.

C. A result whose credit a `Refines:` relationship conducts to a requirement SHALL count as a contribution to the verified figure of that requirement.

D. Where a run names the test targets that ran fresh, the system SHALL treat as carried every result of a test target of another federation member that the run does not name.

E. When the system states how many test targets with results were carried, the system SHALL count each test target of each federation member separately.

F. <RETIRED> Superseded by REQ-d00323-R+S.

G. <RETIRED> Superseded by REQ-d00323-T.

H. When an ingested result is carried, the system SHALL state how many test targets with results were carried.

I. <RETIRED> Superseded by REQ-d00323-U.

J. When every line coverage that contributes to a figure is carried, the system SHALL mark that figure as carried.

K. <RETIRED> Superseded by REQ-d00323-V.

L. The system SHALL treat every *Retained Result* as carried.

M. When the system reports a *Retained Result*, the system SHALL name the earlier run that executed its test.

N. The system SHALL treat as carried the line coverage that a run takes from an earlier run of its test target.

O. When a run holds *Retained Results*, the system SHALL state, for each test target, how many of its results the run executed and how many the run retained.

P. When the results of a test target include a *Retained Result*, the system SHALL report a finding that lists each *Retained Result* of that target.

Q. The system SHALL treat as carried the line coverage of a test target that a run did not execute.

R. The system SHALL treat as carried every result that a run produced at a commit other than the commit the report describes.

S. The system SHALL treat as carried every result whose producing commit, or the commit the report describes, is unknown.

T. When the system reports a failed result that is carried because of the commit it was produced at, the system SHALL state why that result is carried.

U. The system SHALL treat the line coverage that a run measured as carried by the same rule of commits that it applies to the results of that run.

V. When the system reports a figure that carried line coverage contributes to, the system SHALL state why that line coverage is carried.

W. The system SHALL reach the same carried judgement for a result whatever the files of the tree that the report reads hold, other than a file the project declares to name the commit of that tree.

X. The system SHALL judge the results of each federation member against the commit of the tree of that member.

### Rationale

The carried mark exists for the reader who must not mistake old evidence for new. A figure built from carried results and shown without the mark makes that mistake for them, so the mark follows the evidence wherever the evidence is counted. C names the conducted case because a requirement credited only through the requirements that refine it has no results of its own, and the mark must not depend on where the results are attached.

A run of the invoking repository's test targets executes no target of another member, so a selection of fresh targets cannot have made another member's results fresh. Two members can each declare a target with the same name, so E keeps two targets from being counted as one.

R and S decide carried by provenance. A report describes one commit, and a result is evidence about that commit exactly when its run executed in a tree made from it. Whether an input file changed since the run answers a different question, and a build changes files without changing the commit: dependency resolution rewrites a lock file during a run, a toolchain generates files inside the tree, a run downloads a tool into it, and a pipeline writes bookkeeping files beside the source. Judged by content, a result produced at the described commit reads as carried in every one of those trees, so the carried mark stops telling old evidence from new. W states that property. The content judgement keeps its own jobs: it decides what a stale-only run executes (REQ-d00315), and `tests.results_stale` reports it as a finding of its own. S counts a result as carried where provenance cannot be established, because a mark that is missing in error is the mistake the mark exists to prevent. How a run records its commit, and how a report learns the commit of the tree it reads, is REQ-d00335. Carried evidence keeps its verdict (REQ-d00254-I): a carried failing result is a failure that the described commit has not run again, and it is never read as a pass. T gives the reason beside the failure, naming the commits, so a reader can tell a result from another commit from one whose commit nobody recorded. H states the count on every run that holds carried results, because provenance reaches a run that selected nothing as well as a selective one. X applies the rule to every member of a federation, each against its own tree, so a report rooted in a consumer renders a library's results by the rule that library's own report applies.

A test target's line coverage is measured by the same run as its results, so it is carried exactly when they are. U, J and V apply the rule for results to the figures line coverage makes -- the executed lines, and the *Assertion* credit taken from them: a figure built only from line coverage measured at another commit, or at an unknown one, is marked, and a report of it says why the coverage is carried.

A *Retained Result* describes a tree other than the one being reported on, whatever reason the runner gives for keeping it, so L carries it. M lets a reader judge whether to trust it. It names the run that executed the test, by the tree that run executed in and the time it started, however many later runs retained the result in turn. O states both counts for each target, so a reader can tell a target that ran a few tests from one that ran them all, and a run that executed none of a target's tests from one that executed the target in full. N applies the same rule to line coverage, because the earlier run measured that coverage on another tree.

P lets a project decide how much a *Retained Result* matters to it. Retaining is legitimate in a quick local run, while a release may require evidence from the current tree alone, and the severity of the finding is the project's to set.

Q gives line coverage the meaning REQ-d00254-I gives results: what a run did not execute is carried, whatever the reason it was not executed. An unchanged input does not make it fresh, because the parts of one repository can affect each other in ways no input records.

### Changelog

- 2026-10-14 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-157: line coverage of a test target that a run did not execute is carried (Q)

*End* *Carried Result Provenance* | **Hash**: 9a028d3d

## REQ-d00335: Commit of a Tree

**Level**: dev | **Status**: Draft | **Implements**: -
**Refines**: REQ-d00323

A run of a test target and a report that reads its results each need the commit their tree was made from. A tree that version control checked out names that commit. A tree whose history was made for another purpose, or a tree copied out of an artifact with no history at all, names it in a file.

### Assertions

A. The system SHALL record, with each run of a test target, the commit of the tree that the run executed in.

B. A project SHALL be able to declare a file, relative to the root of its tree, that names the commit the tree was made from.

C. Where a project declares that file and the tree holds it, the system SHALL take the commit of the tree from that file.

D. If the declared file holds anything other than one full commit name, then the system SHALL treat the commit of the tree as unknown.

E. Where the tree holds no declared file, the system SHALL take the commit of the tree from version control, only when that commit holds the root directory of the tree.

F. Where neither a declared file nor version control names the commit of a tree, the system SHALL treat the commit of the tree as unknown.

G. The system SHALL take the commit a report describes by the rule that it takes the commit a run executed in, over the tree that the report reads.

### Rationale

Whether a result is carried turns on two commits: the one its run executed at, and the one the report describes (REQ-d00323-R+S). Both are taken by one rule, G, so a run and a report over the same tree always agree.

Three kinds of tree occur. A plain checkout has a version-control history, and its HEAD is the commit. A pipeline that builds an image of a project can give the image a history of its own making, so its HEAD names a commit that no source history holds; the pipeline writes the real commit into a file at the root of the tree instead. A tree extracted from such an artifact has no history at all, and carries the same file. B and C let the project say where that file is, and C prefers it to version control where both exist, because a tree that holds the file is one whose history cannot be trusted to name its commit. A tree without the file falls back to version control, so a project declares the file once and every plain checkout of it still works.

The file is declared in the project's own configuration rather than named by the tool, because its name belongs to the pipeline that writes it. A variable of the process environment cannot serve: one report reads several federation members, each a tree with its own commit, and one process environment names one value for all of them.

D treats a file that holds no commit name as naming no commit, rather than falling back to version control: the file's presence says the history is not the source, so a history read in its place would name the wrong commit with confidence.

E reads version control only where the commit it names holds the root of the tree. A tree extracted into a directory inside another repository's checkout has no history of its own, and version control asked from inside it answers with the enclosing repository's commit, which says nothing about the extracted tree.

F leaves the commit unknown rather than guessing, and a result whose commit is unknown is carried (REQ-d00323-S).

*End* *Commit of a Tree* | **Hash**: 637a00f9

## REQ-d00327: Origin of a Recorded Source Path

**Level**: dev | **Status**: Draft | **Implements**: -
**Refines**: REQ-d00254-F, REQ-d00284-C

A relative source path in a result or in coverage data is read from an origin that is declared, so a result binds to the test it names whichever convention its producer follows.

### Assertions

A. Each reporter SHALL declare the origin from which the relative source paths it records are read, as either the repository root or the working directory of the test target.

B. Where a test target declares an origin for its results or for its coverage data, the system SHALL read that data from the origin the test target declares in place of the origin of the reporter.

C. The system SHALL read each relative source path that a result or coverage data records from the origin declared for that data.

D. Each results reporter that the tool provides SHALL declare the repository root as its origin.

E. Each coverage reporter that the tool provides SHALL declare the working directory of the test target as its origin.

F. The system SHALL read a relative source path that an *Evidence Snapshot* holds from the repository root, whatever origin the test target declares.

G. When a result binds to no test and a relative source path that the result records names no file scanned for its test target, the report of that result SHALL name that path as recorded and the origin from which the system read it.

H. The system SHALL read the relative source path in the name of a test that coverage data records for a line from the origin that applies to the results of its test target.

I. When the coverage data of a test target measures at least one file and no measured file, read from the origin that applies to that data, is a file scanned for the project, the system SHALL report that coverage data with the origin from which the system read it and one source path as recorded.

### Rationale

Producers disagree about where a relative path starts. One runner writes a path relative to the directory it ran in, and another, run from the same subdirectory, writes one relative to the repository root on purpose. Neither convention can be assumed for every producer, and a path read from the wrong origin names no file, so the result binds to no test and its evidence is lost. This is the same arrangement REQ-d00254-O makes for the line numbers a producer counts: the reporter states what its format usually carries, and a target states otherwise for a producer that departs from it.

D and E fix the built-in declarations to the origins the tool has always read from, so a project that declares nothing binds as before. B speaks of results and coverage data apart because a target's results and its coverage are usually written by different tools, each with its own convention. In a federation, the repository root is the root of the member that owns the test target.

C reaches every path a result records: the file that declares its test, the file that executed it, and a path that the name of its test carries, as the name form declared under REQ-d00284 reads it. It reaches each source file that coverage data measures as well. For coverage the origin is normally the place the measuring tool ran: Flutter writes a path relative to its package, and coverage.py writes one relative to its working directory when it records relative files. Where an artifact is stored says nothing about where it was measured. A target that declares no working directory runs in the repository root, and a member of a federation resolves the working directory of its own targets against its own root. A path that names no scanned file under its origin credits nothing. F holds because an *Evidence Snapshot* stores paths already made relative to the repository root, so a target's own declaration would read them a second time.

G extends the report REQ-d00284-C makes of a result matched to no test. A path read from the wrong origin is the commonest cause of such a result, and naming the path and its origin tells an author which declaration to change.

H holds because coverage data names the test that executed a line as the test runner wrote that name, not as the coverage tool writes its own paths. The name is matched against the same tests a result is, so it is read from the same origin, and a test whose results bind keeps the lines its coverage attributes to it.

I is the counterpart of G for coverage data. Coverage read from the wrong origin attaches to no file, and the target is credited no lines, which reads exactly as a run that exercised nothing. Naming the origin and a path as recorded tells an author which declaration to change.

### Changelog

- 2026-10-05 | 00000000 | - | Michael Lewis (<michael@anspar.org>) | Initial authoring: a relative source path in results and coverage data is read from an origin declared per reporter and replaceable per test target

*End* *Origin of a Recorded Source Path* | **Hash**: 35dcf9d4

## REQ-d00329: Test File Results From a Command's Exit Status

**Level**: dev | **Status**: Draft | **Implements**: -
**Refines**: REQ-d00254-A+E, REQ-d00274-G+H+I, REQ-d00277-C, REQ-d00332-G

Some test files report only through the exit status of the command that runs them. This requirement credits such a file at the granularity it can honestly offer: the file.

### Assertions

A. Each test target SHALL be able to declare that the exit status of its command is the result of each test file that the target scans.

B. The system SHALL record the exit status of the command of a test target that declares file-level results in the output area of that target.

C. When the recorded exit status of a test target that declares file-level results is success, the system SHALL hold a passing file-level *Result Record* for each test file that the target scans.

D. When the recorded exit status of a test target that declares file-level results is failure, the system SHALL hold a failing file-level *Result Record* for each test file that the target scans.

E. A file-level *Result Record* SHALL be identified by the test target it was read from and the test file that it stands for.

F. In a test file that a test target that declares file-level results scans, a citation that is neither inside a test nor written directly above a test or a group that holds a test SHALL bind to the file.

G. A file-level *Result Record* SHALL bind to each citation bound to its file and to each test in its file that no *Result Record* naming that test binds to.

H. Where a *Result Record* naming a test binds to that test in a file that has a file-level *Result Record*, the *Result Record* naming that test SHALL decide the verdict of the citations bound to that test.

I. Where a test target that declares file-level results has no recorded exit status, each citation bound to a file that the target scans SHALL be reported as awaiting a result.

J. A citation bound to a file SHALL be credited as a citation bound to a test whose results are the file-level *Result Records* of that file.

K. When a test target that declares file-level results scans no test file, the system SHALL report that test target and its working directory.

### Rationale

Some tests are module-level assertions run in a bare interpreter. The interpreter exits non-zero at the first failure and writes no per-test record, so a reporter that expects one per test never sees a verdict, and the file's citations stay awaiting a result however often it passes. The exit status is the only verdict such a file gives, and it is a true statement about the file.

A puts the file-level reading under the project's declaration because only the project knows that the command's exit stands for the file. REQ-d00254-A forbids reading a verdict for a test off its neighbours' results. A file-level *Result Record* is a different thing: the result the file itself produced, declared as such, and a target that declares nothing still gets no verdict from its file. The exit status says nothing about which file failed, so C and D give each file the target scans the same verdict. A failing command therefore fails every citation it decides, and a target that runs one file per command is what keeps that verdict precise.

B records the exit status where the target's results already live, so a run that executes no target reads the same verdict as the run that produced it, and the status is carried or fresh exactly as the target's other results are. I keeps a target whose command never reported an exit status from being read as passing or failing; with no exit status no file-level *Result Record* exists, so a test in such a file that no *Result Record* naming it binds to is awaiting a result under REQ-d00254-A.

E identifies a file-level result by its target, with the file standing in for a position, because there is exactly one such result for each file.

F gives a citation in such a file a place to bind. A module-level assertion is inside no test and above none, so under REQ-d00332-G it binds to no test; F binds it to its file instead, and REQ-d00274-G and H report and withhold only a citation that binds to neither. G and H let one target mix both kinds of evidence: where a runner wrote a result naming a test, that result is the more precise one and decides its test; the file-level result binds only to what no such result reaches. Because a file-level result binds to the tests it decides, REQ-d00254-A's condition of a test with no *Result Record* does not hold for them. A test file that a file-level target scans is a file a configured target can execute, so REQ-d00276-E does not report it.

J makes a citation bound to a file count wherever a citation bound to a test counts: the file stands as the test REQ-d00277-C asks for, so Passing follows the file's verdict. REQ-d00274-I reports a result that should have named a test and fell back to its file; a file-level *Result Record* is the file's own declared result, so that report does not include it.

K covers a declaration that can credit nothing, whether or not its command has run: with no test file there is no file for a file-level result to stand for. It is a fault of the configuration, and it is reported as one. Naming the working directory tells an author which setting to correct.

### Changelog

- 2026-10-06 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-143: a test target declaring file-level results that scans no test file is reported (K)
- 2026-10-06 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-143: a test file that reports only through its command's exit status is credited at file granularity (A-J)

*End* *Test File Results From a Command's Exit Status* | **Hash**: 113d1a8d

## REQ-d00331: Reuse of File Readings Between Builds

**Level**: dev | **Status**: Active | **Implements**: REQ-o00075

A build reads every scanned file, and most of what a build costs is that reading. A process that builds again -- a serving process after each edit, a command run twice, a test suite over copies of one project -- reads the same text under the same grammar again. This requirement lets a reading be reused, and bounds what reuse may change: nothing.

### Assertions

A. The system SHALL build the same graph from a set of files whether or not a reading of any file was reused.

B. The system SHALL reuse a reading only when the text read, the reading asked for, every argument that reading consults, including the path where it consults one, and the identifier configuration of every federation member the reading's grammar reads are each the same as when the reading was made.

C. Each reuse SHALL hand its caller a reading that no change made by any other caller reaches.

D. The readings held for reuse SHALL be bounded in number and in size.

E. The tool SHALL offer a mode in which every file is read afresh and a held reading that differs from the fresh one is reported, naming the file and the reading.

F. The tool SHALL offer a mode in which no reading is reused.

G. A run recording per-test line coverage for test impact analysis SHALL run with no reading reused.

### Rationale

REQ-o00075 names rebuilding as the cost a serving process amortises, and its rationale admits sharing derived read-only state; a reading of a file is exactly that. A is what makes reuse an optimisation rather than a behaviour: it may change how long a build takes and nothing a build produces. B is what A rests on. A reading is a function of its text, its arguments and the grammar it was read under, and the grammar is a function of the identifier configuration of every member whose identifiers it recognises (REQ-d00269-C); a key holding all of them cannot answer one reading with another. A reading that consults no path is keyed without one, so a copy of a file read elsewhere is the same reading.

C exists because a build changes what it is handed: a reading reused by reference would carry one build's changes into the next. D keeps a long-lived serving process from growing without limit as files change under it.

E is how A is checked rather than assumed: a whole test suite run in that mode reads every file afresh and compares, so a key missing something the reading depends on is reported where it happens rather than surfacing as a wrong graph. F keeps reuse a choice, for diagnosing a build and for G.

G protects test impact analysis. A reused reading runs none of the reader's code, so per-test coverage would credit those lines only to the first test that read each file, and a change to the reader would select only that test. The tool's own per-test line attribution meets the same effect in an ordinary run, as it does for any first-use cache.

### Changelog

- 2026-10-12 | 53734f81 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-10-12 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-000: reuse a file's reading between builds when nothing it depends on changed

*End* *Reuse of File Readings Between Builds* | **Hash**: 53734f81

## REQ-d00332: Per-Test Attribution

**Level**: dev | **Status**: Active | **Implements**: -
**Refines**: REQ-d00254

A result reaches a requirement through the test it binds to and the citations bound to that test. This requirement states how each scanned test gets its identity and line extent within its file, and where a citation in a test file binds.

### Assertions

A. For every configured test framework, the system SHALL bind each scanned test to its own identity within its source file and to that test's line extent, regardless of the framework's implementation language.

B. Where an external test-prescan command is configured, the system SHALL obtain per-test attribution for the candidate test files from that command.

C. The system SHALL exchange prescan data with a configured external test-prescan command by writing the candidate test file paths to the command's standard input and reading *Attribution Records* from its standard output, each binding one test to its source file, its identity within that file, and its starting line.

D. Where an external test-prescan command returns *Attribution Records* for a scanned test file, the system SHALL bind that file's tests from those *Attribution Records* in preference to the system's built-in attribution.

E. When a citation in a test file is inside a test, the system SHALL bind the citation to that test.

F. When a citation in a test file is written directly above a test or a group that holds a test, with only comment lines, blank lines, declaration header lines and loop header lines between them, the system SHALL bind the citation to that test or group.

G. If a citation in a test file is neither inside a test nor written directly above a test or a group that holds a test, then the system SHALL bind the citation to no test.

H. When a citation is bound to a group of tests, the system SHALL credit the citation with the results of the tests that the group holds.

I. The system SHALL end the extent of each test before the comment lines written directly above the next test.

### Rationale

A states the outcome the scanning side owes the crediting side: without per-test identity and extent, the line-level dimensions of REQ-d00254 have nothing to intersect implementation ranges against, and a framework's tests can only ever be credited at file granularity. The obligation is deliberately language-neutral — it fixes what attribution must yield, not whether a given language earns built-in support or is served through an external command.

B, C and D cut the external route into a capability, a mechanism, and a precedence rule so each can change independently. B and C differ in kind: B survives a reimplementation that swaps the transport, while C memorializes the transport itself — file paths on standard input, *Attribution Records* on standard output. C is frozen not because it is an invariant but because it is a published integration point that third-party prescan scripts already implement, so breaking it breaks consumers outside this repository. Recording it as its own letter keeps that compatibility obligation targeted: a future transport change, or an added record field, edits C and leaves the capability and precedence untouched, and C can be retired without withdrawing either.

C binds each *Attribution Record* to a starting line. An *Attribution Record* may also carry the test's end line, and that line then ends the test's extent; otherwise the extent is derived from the surrounding *Attribution Records*, I bounds the derivation, and A's extent obligation holds for tests attributed either way.

D resolves per file, not per configuration, because both routes are routinely live in a single run: a project may configure a command that returns *Attribution Records* for one file type while every other scanned test file falls to built-in attribution.

E, F and G give a citation in a test file one place to bind. A test's extent is where a runner's verdict lands, so a citation that reaches no test binds to none: it is not a default for every test in its file, and the reading of the lines that follow a citation under REQ-d00254-D does not reach a test. H exists because a runner reports results for the tests in a group and never for the group itself, and I keeps a comment written above one test out of the extent derived for the test before it.

F lets a citation pass over a loop header, the line that opens a loop, because a test declared in a loop body is one test that the runner reports once for each pass of the loop. All those results come from one source line, so the citation above the loop names the same test as a citation written inside the loop above the test.

### Changelog

- 2026-12-03 | fa2db583 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-10-12 | a5224a66 | - | Michael Lewis (<michael@anspar.org>) | Auto-fix: update hash
- 2026-10-12 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-157: how a scanned test gets its identity and extent, and where a citation in a test file binds, stated apart from ingestion and crediting

*End* *Per-Test Attribution* | **Hash**: fa2db583

## REQ-d00333: Per-Test Result Retention

**Level**: dev | **Status**: Draft | **Implements**: -
**Refines**: REQ-d00311-B+C, REQ-d00315-B

A run need not execute every test of its test target. This requirement states when a run may take the result of a test from an earlier run instead of executing that test, and what every run owes for the tests it does not retain.

### Assertions

A. The system SHALL read the *Retained Results* of a recorded run as results of its test target.

B. A run SHALL take a *Retained Result* for a test only where no input in the *Dependency Evidence* of that test has changed since the run that last executed that test began.

C. A test target SHALL be able to declare the source of the *Dependency Evidence* of its tests.

D. If the *Dependency Evidence* of a test holds a file of the repository that is not an input of its test target, then the system SHALL report that file as a finding.

E. A run SHALL take a *Retained Result* only from a run that recorded its end.

F. A run SHALL take as a *Baseline Run* only a recorded run of a tree identical to a commit.

G. A run SHALL take a *Retained Result* only for a test whose last execution passed or was skipped.

H. A run of a test target that declares the source of the *Dependency Evidence* of its tests SHALL fail when a test of the current tree has neither a result from that run nor a *Retained Result*.

I. When a run asks to execute every test of its test targets, that run SHALL take no *Retained Result*.

J. The system SHALL use a line-coverage measurement of a source file only while that file holds the content it held when it was measured.

K. Where a test target declares that a part of its environment leaves retention unaffected, the system SHALL leave that part out of the *Dependency Evidence* of the tests of that target.

L. When the system reports a figure that line coverage taken from an earlier run contributes to, the system SHALL name the earlier run that measured that line coverage.

M. If a test target declares the source of the *Dependency Evidence* of its tests and holds no scanned test, then the system SHALL refuse to run that target.

### Rationale

A runner that can tell which tests a change can affect executes those and keeps the earlier run's results for the others. A reads those *Retained Results* with the run's own results, so the target holds a result for every test. The run's own *Result Fingerprint* decides whether the target is fresh or stale (REQ-d00311-B and C).

B decides which results a run may retain. A *Retained Result* is honest only while nothing that test depends on differs from what it was when the test last executed, and the *Dependency Evidence* errs toward holding too much: what its source cannot see counts as a dependency, so an unobserved change makes the test execute rather than vanish. B compares content rather than times, because a *Baseline Run* was made on another tree, and it compares against the last execution of the test, so a chain of partial runs never judges a test against an intermediate run that only retained it.

C lets a project name where its evidence comes from: imports, per-test coverage, or tooling of its own. A source the project declares serves tests in every language alike.

D reports a dependency that the declared inputs of its target miss. Such a file would leave the target fresh after it changed, so the declaration needs correcting, and naming the file says where. A file that the project excluded is reported too, because the exclusion claims that the file cannot change the results and the evidence shows that it can. Files outside the repository, such as an interpreter or an installed package, belong to the environment of the target.

E covers what the evidence cannot see. A run that recorded no end may hold results that are partial or that describe a run that crashed. The environment and the configuration of the test target are inputs of it (REQ-d00311-R), so B already compares them.

F keeps a *Baseline Run* trustworthy for every tree that adopts it, whatever carried it there. A tree identical to a commit is one that a later tree can descend from, and B then compares that later tree with it input by input.

G leaves only passes and skips to be retained. A test whose last result was a failure, an error or nothing, and a test that has never executed, is executed on every run until it passes or is skipped, so every result a run retains is a pass or a skip and the exit status of the run is the verdict of the whole target.

H closes the run. A test that the run neither retained nor got a result for might have crashed the runner, never started, or been missed by the runner's selection, and an earlier result does not stand in for it. H speaks of tests of the current tree, because a test that the tree no longer holds has no result by being gone. H applies to a target that declares where its evidence comes from, because only such a target retains results. A target that declares no source executes every test on every run, and a scanned test that its command does not execute reads as awaiting a result.

I is the run for a project that wants evidence from the current tree alone, such as a release. It composes with a stale-only run (REQ-d00315-B): a run that asks for both executes every test of each target whose results are not fresh.

J keeps line coverage attached to the lines that ran, in every figure, report and later run. It compares against the content the measurement was taken on, so a chain of runs that each carried it forward never hides a change. Once a source file changes, the lines an earlier run covered no longer correspond to the lines of the file, and every test that reaches the file executes again, so only the current run's measurement describes it.

K lets a project choose how much a change of environment executes. By default every part of the environment is in the *Dependency Evidence* of every test, so a new version of a tool executes every test of the target. A project that judges a tool's version unlikely to change its outcomes, such as a formatter or a minor compiler release, declares that part, and its change then executes only the tests that the rest of the evidence selects. The results stay truthful either way: the target is still stale and the report names the part of the environment that changed (REQ-d00311-E+F), and each *Retained Result* names the run that executed its test (REQ-d00323-M).

L gives line coverage taken from an earlier run the provenance that REQ-d00323-M gives a *Retained Result*. Such coverage describes the lines that the earlier run executed, and a chain of partial runs can carry it through many runs, so the report names the run that measured it rather than the run that last carried it.

M keeps the units of a target and the tests that its command executes the same set. A target that holds no scanned test has nothing to retain or to select, so its command would execute tests that no result of the run can be recorded against, or would never run while the run reports success. The refusal names the working directory of the target and the scan settings, so the project can correct either one.

### Changelog

- 2026-10-14 | - | - | Michael Lewis (<michael@anspar.org>) | TOOL-157: a line-coverage measurement of a source file is used only while that file holds the content that was measured (J)

*End* *Per-Test Result Retention* | **Hash**: dfdc1b1e

## REQ-d00334: Line Coverage Reports

**Level**: dev | **Status**: Draft | **Implements**: -
**Refines**: REQ-d00254-F, REQ-d00333-J

Other tools read the line coverage that the system judges. This requirement states which *Line Coverage Reports* the system keeps, so that such a tool reads coverage that a partial run kept from earlier runs as well as the coverage that run measured.

### Assertions

A. The system SHALL keep a *Line Coverage Report* of the line coverage that it uses for each test target.

B. The system SHALL keep a *Line Coverage Report* of the line coverage that it uses for the repository.

### Rationale

A run that retains results measures only the tests it executes, so the coverage file its test tool writes describes part of the target. A *Line Coverage Report* holds the line coverage the system uses: what the run measured and what it kept from earlier runs, under the rule of REQ-d00333-J. Without one, every consumer has to combine the parts itself, by rules it cannot see.

B serves a consumer that reads one report for the repository, such as a coverage service. Where two targets measure one source file, the report holds both measurements of it.

### Changelog

- 2026-10-14 | 00000000 | - | Michael Lewis (<michael@anspar.org>) | TOOL-157: initial authoring: a Line Coverage Report for each test target and for the repository

*End* *Line Coverage Reports* | **Hash**: 621cf1f8
