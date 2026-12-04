"""Prescan utilities for code and test file parsing.

Standalone module containing language detection and pre-scan functions
extracted from CodeParser and TestParser. These are pure utility functions
with no dependency on ReferenceConfig.

Used by the Lark FileDispatcher for building line context maps and
detecting test function structure before grammar-based parsing.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

# A comment carrying a citation sits above the declaration it describes, and the
# length of that comment block says nothing about what it describes.  The scan
# therefore has no line limit: it walks down from a comment while it meets only
# further comments and blank lines, and binds at the first declaration it
# reaches.  Anything else ends the search, so a file header does not attach
# itself to the first declaration in the file.
#
# These prefixes are DELIBERATELY not the named set of comment patterns, and
# deliberately wider than it.  They answer a different question: "does this
# line keep the downward walk alive?", which is about the layout of a file,
# not about whether a *Traceability* keyword written here would count.  A
# block comment carries no citation (REQ-d00082-H), but a citation may sit
# below one, and narrowing this set to the file's own single pattern would
# stop the walk at the block and cost that citation its declaration.  Which
# marker may introduce a keyword is decided once, elsewhere, by
# ``graph/parsers/patterns.comment_pattern_for_path``; nothing recognised
# here is thereby admitted as a reference.
_COMMENT_PREFIXES: tuple[str, ...] = ("#", "//", "--", "/*", "<!--")


# Implements: REQ-d00254-D
def is_comment_line(text: str) -> bool:
    """Whether a source line's first content looks like a comment opener.

    Eligibility for the downward walk only -- see ``_COMMENT_PREFIXES``.
    """
    stripped = text.strip()
    return any(stripped.startswith(prefix) for prefix in _COMMENT_PREFIXES)


# A decorator, an annotation, an attribute -- whatever the language calls the
# line, it is part of the declaration written below it and not code that does
# work.  Matched by its opener alone: what a decorator NAMES is irrelevant here,
# only that the line cannot itself be the declaration the walk is looking for.
_DECORATOR = re.compile(r"^\s*@")


# Implements: REQ-d00254-D
def opens_a_declaration(text: str, class_patterns) -> bool:
    """Whether a line is a declaration's header rather than work of its own.

    REQ-d00254-D attributes a citation the lines of "the function it is written
    above".  Between a citation and that function the author may write a
    decorator, or a class the function is a method of -- neither of which is
    the function, and neither of which stops the citation being written above
    it.  Reading such a line as the end of the search answers a question the
    author did not ask: the citation then falls to D's second branch and takes
    the lines FOLLOWING it, unbounded by the function it was written for, up to
    the next citation or the end of the file.

    A class is skipped rather than bound to.  D speaks of functions and never
    of classes, so a class is not an extent here; it is passed through, and a
    citation above one binds to the first function inside it, or to nothing
    when the class opens with anything else.
    """
    return bool(_DECORATOR.match(text)) or any(p.match(text) for p in class_patterns)


_LOOP_HEADER = re.compile(
    r"^\s*(?:for|while)\b.*[{:]\s*$"  # for (...) {, while (...) {, for x in xs:
    r"|^.*\.forEach\(.*(?:\{|=>\s*\{)\s*$"  # xs.forEach((x) {, xs.forEach((x) => {
)


# Implements: REQ-d00332-F
def opens_a_loop(text: str) -> bool:
    """Whether a line opens a loop whose body follows it.

    A test declared in a loop body is one test that the runner reports once
    per pass, so a citation written above the loop is written above that test.
    """
    return bool(_LOOP_HEADER.match(text))


# Implements: REQ-d00254-D
def bind_unowned_comments(
    lines, is_owned, target_at, assign, skippable=None, skips_line=None
) -> None:
    """Bind each unowned comment line to the next declaration below it.

    ``is_owned(line_number)`` says whether a line already has an owner,
    ``target_at(index, line_number, text)`` returns the binding target for a
    line or None if it is not a declaration, ``assign(line_number, target)``
    records the binding, and ``skippable(text)`` -- when given -- says a line
    stands between the citation and its declaration without ending the search.
    ``skips_line(line_number)`` says the same of a line by its number, for a
    reading that knows a header's lines rather than how one looks.

    The walk stops at the first line that is none of these, because a citation
    is written above a declaration only when nothing that does work separates
    them.
    """
    for idx, (ln, text) in enumerate(lines):
        if is_owned(ln) or not is_comment_line(text):
            continue
        for ahead in range(idx + 1, len(lines)):
            ahead_ln, ahead_text = lines[ahead]
            target = target_at(ahead, ahead_ln, ahead_text)
            if target is not None:
                assign(ln, target)
                break
            if skippable is not None and skippable(ahead_text):
                continue
            if skips_line is not None and skips_line(ahead_ln):
                continue
            if ahead_text.strip() and not is_comment_line(ahead_text):
                break


# Implements: REQ-d00254-D
def the_walk_decides(_line_number: int) -> bool:
    """No comment line's binding is settled by the range that encloses it.

    Passed as ``bind_unowned_comments``' ``is_owned`` where a CODE context is
    being built, so every comment line is offered to the downward walk.

    Under D a citation attributes "the function it is written above", and only
    the walk knows what it is written above.  A comment sitting INSIDE a
    function is enclosed by it, but where the walk reaches a declaration --
    nothing between them but blank lines, comments, decorators or a class
    header -- the citation is written above THAT declaration, which begins
    below the comment and so is the narrower of the two.  Preferring the
    narrower one is what stops a citation written above one nested function
    attributing every nested function of its enclosing one.  Where the walk
    reaches work instead, it binds nothing and the enclosing function stands:
    a citation in the middle of a body still speaks for the body, bounded by
    the function that holds it.

    The three TEST pre-scans deliberately keep the enclosing-range predicate.
    A citation above a test class or inside a test must not reach the first
    method below it: a test's extent is where a runner's verdict is attributed,
    and moving that attribution moves a pass or a failure onto a test that did
    not produce it.
    """
    return False


@dataclass(frozen=True)
class PythonSyntax:
    """Everything the Python pre-scans read from a source's syntax tree.

    A file dispatch asks the parser several questions about one source --
    which declaration encloses each line, where each declaration begins, which
    tests it holds, which lines are interior to a string literal -- and each
    answer is read off the same tree.  ``read_python`` is the ONE place that
    tree is made: it parses the source once and walks it once, collecting all
    of them, and every pre-scan below takes its answer from the result instead
    of parsing again.

    ``error`` is the exception the parser raised, ``None`` where the source
    parsed; every collection is empty where it did not.
    """

    error: SyntaxError | ValueError | None
    # (lineno, end_lineno, name) for every class, in pre-order.
    class_ranges: tuple[tuple[int, int, str], ...] = ()
    # (lineno, end_lineno, name, enclosing class) for every function, in pre-order.
    func_ranges: tuple[tuple[int, int, str, str | None], ...] = ()
    # The first line of every function declaration, its first decorator's
    # where it has decorators; ascending, without repeats.
    declaration_starts: tuple[int, ...] = ()
    # (start, end_lineno, name, Test* class) for every ``test_*`` function
    # inside a ``Test*`` class -- once per such class enclosing it, outermost
    # first -- and for every ``test_*`` function declared at module level
    # (class None).  Unsorted.
    test_funcs: tuple[tuple[int, int, str, str | None], ...] = ()
    # Every line interior to a string literal (see ``ast_string_literal_lines``).
    string_literal_lines: frozenset[int] = frozenset()

    @property
    def parsed(self) -> bool:
        return self.error is None


# Implements: REQ-d00254-D, REQ-d00332-A, REQ-d00269-E
def read_python(source: str) -> PythonSyntax:
    """Parse *source* once and walk its tree once, for every Python pre-scan.

    The walk is a pre-order traversal in the order ``ast.iter_child_nodes``
    yields children, which is the order the per-line context resolves
    overlapping extents by (the innermost declaration is met last).  It is
    iterative, so a deeply nested expression costs no recursion depth.
    """
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as exc:
        return PythonSyntax(error=exc)

    class_ranges: list[tuple[int, int, str]] = []
    func_ranges: list[tuple[int, int, str, str | None]] = []
    starts: set[int] = set()
    test_funcs: list[tuple[int, int, str, str | None]] = []
    literal_lines: set[int] = set()

    # (node, enclosing class name, enclosing Test* class names outermost first,
    #  whether the node is a direct child of the module)
    stack: list[tuple[ast.AST, str | None, tuple[str, ...], bool]] = [
        (child, None, (), True) for child in reversed(list(ast.iter_child_nodes(tree)))
    ]
    while stack:
        node, class_name, test_classes, top_level = stack.pop()
        if isinstance(node, ast.ClassDef):
            class_ranges.append((node.lineno, node.end_lineno or node.lineno, node.name))
            class_name = node.name
            if node.name.startswith("Test"):
                test_classes = (*test_classes, node.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = node.end_lineno or node.lineno
            func_ranges.append((node.lineno, end, node.name, class_name))
            starts.add(min([d.lineno for d in node.decorator_list] + [node.lineno]))
            if node.name.startswith("test_"):
                # Implements: REQ-d00254-O
                # pytest reports a decorated test at its first decorator.
                start = node.decorator_list[0].lineno if node.decorator_list else node.lineno
                for test_class in test_classes:
                    test_funcs.append((start, end, node.name, test_class))
                if top_level:
                    test_funcs.append((start, end, node.name, None))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            literal_lines.update(range(node.lineno + 1, (node.end_lineno or node.lineno) + 1))
        # Every node is descended into, a declaration's body and a compound
        # statement alike: a declaration written under an ``if``, a ``try``,
        # a ``with`` or a loop is a declaration like any other, and a walk
        # that stopped at anything not itself a class or a function would
        # leave it with no extent, so a citation written above it would bind
        # to whatever merely encloses both -- ``_run_server``'s two hundred
        # lines for a six-line signal handler.  The class name threads through
        # unchanged, so a function declared under an ``if`` inside a class
        # still reports that class, and a nested declaration -- met after the
        # one enclosing it -- is the narrower answer for its own lines.
        stack.extend(
            (child, class_name, test_classes, False)
            for child in reversed(list(ast.iter_child_nodes(node)))
        )

    return PythonSyntax(
        error=None,
        class_ranges=tuple(class_ranges),
        func_ranges=tuple(func_ranges),
        declaration_starts=tuple(sorted(starts)),
        test_funcs=tuple(test_funcs),
        string_literal_lines=frozenset(literal_lines),
    )


def _python_syntax(syntax: PythonSyntax | None, lines: list[tuple[int, str]]) -> PythonSyntax:
    """The caller's reading of the source, or one made from *lines*."""
    return syntax if syntax is not None else read_python("\n".join(text for _, text in lines))


# Implements: REQ-d00254-D
def python_line_context(
    lines: list[tuple[int, str]],
    syntax: PythonSyntax | None = None,
) -> dict[int, tuple[str | None, str | None, int, int]] | None:
    """Per-line function/class context for a Python file, read from the AST.

    Indentation tracking answers two questions wrongly, and both cost a
    citation the code it speaks for. It cannot see the end of a function, so a
    citation inside one is bounded only by the next citation and claims the
    bodies of functions it says nothing about; and it keeps a function current
    across a comment written after that function ended, so a module-level
    citation is read as belonging to the function above it. The AST knows every
    declaration's real extent and is not fooled by a dedented line inside a
    multi-line string.

    Every declaration is read, wherever it is written: the walk descends
    through compound statements, so a function declared under a module-level
    ``if`` or a ``try`` has an extent of its own and is the narrower answer
    for its own lines.  ``declaration_starts`` reads the same set from the
    same tree, and the two are the two halves of one rule.

    Returns None when the source does not parse, so the caller keeps the
    indentation reading rather than losing context altogether.
    """
    syntax = _python_syntax(syntax, lines)
    if not syntax.parsed:
        return None
    class_ranges = syntax.class_ranges
    func_ranges = syntax.func_ranges

    context: dict[int, tuple[str | None, str | None, int, int]] = {}
    for ln, _text in lines:
        name: str | None = None
        class_name: str | None = None
        start = end = 0
        for c_start, c_end, c_name in class_ranges:
            if c_start <= ln <= c_end:
                class_name = c_name
        for f_start, f_end, f_name, f_class in func_ranges:
            if f_start <= ln <= f_end:
                name, class_name, start, end = f_name, f_class or class_name, f_start, f_end
        context[ln] = (name, class_name, start, end)
    return context


# Implements: REQ-d00254-D
def _bind_comments_to_declarations(
    lines: list[tuple[int, str]],
    context: dict[int, tuple[str | None, str | None, int, int]],
    func_patterns: list,
    class_patterns: list,
) -> dict[int, tuple[str | None, str | None, int, int]]:
    """Bind a comment above a declaration to it, carrying that declaration's extent.

    A citation is written above the thing it describes at least as often as
    inside it, and a comment sits outside every declaration's own line range.
    Binding is therefore what gives the canonical placement its function -- and
    with it the bound that stops the citation claiming the code of the next one.

    A comment ALREADY inside a function is offered to the walk too
    (``the_walk_decides``): a nested declaration written directly below it
    begins after it, so the citation is written above that one, and it is the
    narrower answer for the lines it attributes.
    """

    def _declaration_at(_idx, ahead_ln, ahead_text):
        for pattern in func_patterns:
            if pattern.match(ahead_text):
                name, class_name, start, end = context.get(ahead_ln, (None, None, 0, 0))
                if name is not None:
                    return (name, class_name, start, end)
        return None

    def _assign(ln, target):
        name, class_name, start, end = target
        _, own_class, _, _ = context[ln]
        context[ln] = (name, class_name or own_class, start, end)

    bind_unowned_comments(
        lines,
        the_walk_decides,
        _declaration_at,
        _assign,
        skippable=lambda text: opens_a_declaration(text, class_patterns),
    )
    return context


# Implements: REQ-d00254-D
def _tree_line_context(
    lines: list[tuple[int, str]],
    reading,
    class_patterns: list,
) -> dict[int, tuple[str | None, str | None, int, int]]:
    """Per-line function/class context from a ``syntax_tree`` reading.

    The same rule ``python_line_context`` and ``_bind_comments_to_declarations``
    apply to Python: the innermost declaration enclosing a line owns it, and
    every comment is offered to the downward walk, which binds it to the
    declaration it is written above.  A class header -- its attributes, its
    annotations and the line its body opens on -- stands between a citation
    and the first method inside it without ending the walk.
    """
    context: dict[int, tuple[str | None, str | None, int, int]] = {}
    for ln, _text in lines:
        name: str | None = None
        class_name: str | None = None
        start = end = 0
        for c_start, c_end, c_name in reading.classes:
            if c_start <= ln <= c_end:
                class_name = c_name
        for f_start, f_end, f_name, f_class in reading.functions:
            if f_start <= ln <= f_end:
                name, class_name, start, end = f_name, f_class or class_name, f_start, f_end
        context[ln] = (name, class_name, start, end)

    by_start: dict[int, tuple[str | None, str | None, int, int]] = {}
    for f_start, f_end, f_name, f_class in reading.functions:
        by_start.setdefault(f_start, (f_name, f_class, f_start, f_end))

    def _assign(ln, target):
        name, class_name, start, end = target
        _, own_class, _, _ = context[ln]
        context[ln] = (name, class_name or own_class, start, end)

    bind_unowned_comments(
        lines,
        the_walk_decides,
        lambda _idx, ahead_ln, _text: by_start.get(ahead_ln),
        _assign,
        skippable=lambda text: opens_a_declaration(text, class_patterns),
        skips_line=lambda ln: ln in reading.class_header_lines,
    )
    return context


# Language-aware function/class patterns for context tracking
# Python: def name(
_PYTHON_FUNC = re.compile(r"^(\s*)(?:async\s+)?def\s+(\w+)\s*\(")
_PYTHON_CLASS = re.compile(r"^(\s*)class\s+(\w+)\s*[:(]")

# A brace-language STATEMENT has the shape of a declaration.  ``if (x) {``,
# ``for (;;) {`` and ``catch (e) {`` read as "name(args) {", and
# ``return build(x);`` reads as "type name(" -- so a citation written directly
# above one would bind to a block that is not a declaration at all and attribute
# the handful of lines that block holds instead of the function it was written
# in.  Every word that can open a statement is therefore refused, at the type
# position and at the name position alike, the same way ``_DART_NOT_KEYWORD``
# refuses them in Dart.  A declaration these patterns decline to see falls to
# REQ-d00254-D's second branch, which is where it fell before they existed.
_BRACE_STATEMENT_WORDS = (
    r"if|else|for|while|do|switch|case|default|try|catch|finally|return|throw|"
    r"new|delete|typeof|instanceof|await|yield|goto|sizeof|using|break|continue"
)
_NOT_STATEMENT_WORD = rf"(?!(?:{_BRACE_STATEMENT_WORDS})\b)"

# JS/TS: function name(, async function name(, name(, name = function(
_JS_FUNC = re.compile(r"^(\s*)(?:export\s+)?(?:async\s+)?function\s+(\w+)\s*\(")
_JS_METHOD = re.compile(rf"^(\s*)(?:async\s+)?{_NOT_STATEMENT_WORD}(\w+)\s*\([^)]*\)\s*\{{")
_JS_CLASS = re.compile(r"^(\s*)class\s+(\w+)")

# Go: func name(, func (receiver) name(, func name[type params](
#
# A type-parameter list sits between the name and the parameter list, exactly
# where a receiver sits between ``func`` and the name -- neither is work of the
# citation's own, so neither may hide the declaration the citation is written
# above.  The list nests (``func F[T ~[]E, E any](``), which a regular
# expression can only follow to a fixed depth: ``_GO_TYPE_PARAMS`` follows
# THREE levels of ``[`` and refuses deeper: that is the bound, chosen because a
# declaration this declines to see falls to REQ-d00254-D's second branch rather
# than binding wrongly.  The list is recognised only after ``func`` and a name,
# so ``mapKeys[int, string](m)`` stays a call site and
# ``type Set[T any] struct`` stays a type.
_GO_BRACKET_FREE = r"[^\[\]]"
_GO_TYPE_PARAMS = (
    rf"\[(?:{_GO_BRACKET_FREE}|"
    rf"\[(?:{_GO_BRACKET_FREE}|\[{_GO_BRACKET_FREE}*\])*\])*\]"
)
_GO_FUNC = re.compile(rf"^(\s*)func\s+(?:\([^)]+\)\s+)?(\w+)\s*(?:{_GO_TYPE_PARAMS}\s*)?\(")
_GO_STRUCT = re.compile(r"^(\s*)type\s+(\w+)\s+struct\s*\{")

# Rust: pub? fn name(, pub? async fn name(
_RUST_FUNC = re.compile(r"^(\s*)(?:pub\s+)?(?:async\s+)?fn\s+(\w+)\s*[(<]")
_RUST_IMPL = re.compile(r"^(\s*)impl\s+(?:<[^>]+>\s+)?(\w+)")

# C/Java/C#: return_type name(
_C_FUNC = re.compile(
    rf"^(\s*)(?:(?:static|public|private|protected|virtual|inline)\s+)*"
    rf"{_NOT_STATEMENT_WORD}\w[\w:*&<>, ]*\s+{_NOT_STATEMENT_WORD}(\w+)\s*\("
)
_C_CLASS = re.compile(r"^(\s*)(?:public\s+)?class\s+(\w+)")

# Dart: test('desc', ...), testWidgets('desc', ...), group('desc', ...)
_DART_TEST = re.compile(r"^(\s*)(?:test|testWidgets)\s*\(")
_DART_GROUP = re.compile(r"^(\s*)group\s*\(")

# Dart declarations.  A Dart declaration is written type-first and reads,
# character for character, like an ordinary statement -- ``return build(x);``
# and ``const SizedBox(height: 8),`` have the shape of "word word(".  A false
# positive here is not merely a misnamed function: in brace scoping a matched
# one-liner sets the function's brace floor at the current depth, so the very
# next line closes the REAL enclosing method early and every citation below it
# in that method loses its bound.  These patterns therefore refuse every word
# that can open a statement, at the type position AND at the name position.
_DART_KEYWORDS = (
    r"assert|await|break|case|catch|const|continue|do|dynamic|else|export|extends|"
    r"external|factory|final|finally|for|if|implements|import|in|is|late|library|new|"
    r"on|part|required|rethrow|return|static|super|switch|sync|this|throw|try|typedef|"
    r"var|while|with|yield"
)
_DART_NOT_KEYWORD = rf"(?!(?:{_DART_KEYWORDS})\b)"
# A return type: a (possibly qualified, possibly generic, possibly nullable)
# name.  Inside the generic a brace is admitted only within a parenthesised
# group, so a record type argument -- ``Future<({String? code, DateTime? at})>``
# -- is read while a match still cannot span a block: the outer ``[^;{}]``
# refuses a bare brace exactly as it did before.
_DART_TYPE = r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)?(?:<(?:[^;{}]|\([^;()]*\))*>)?\??"
# A record type written as the return type itself: ``({String a, int b}) f(``.
# Parenthesis-free within, so it cannot swallow a call's argument list.
_DART_RECORD_TYPE = r"\([^()]*\)\??"

# String get title => _t;  /  Widget get child { ... }
_DART_GETTER = re.compile(
    rf"^(\s*)(?:(?:static|external|final|const|late)\s+)*(?:{_DART_TYPE}\s+)?"
    rf"get\s+(\w+)\s*(?:=>|\{{)"
)

# ``factory`` opens a constructor declaration and nothing else -- no call, no
# statement, no field may begin with it -- so unlike the unadorned constructor
# below it needs no further evidence and no same-line body.  That matters for
# the formatter-split form, whose parameters and ``) {`` sit on the lines
# beneath, which the evidence lookahead cannot see.
_DART_FACTORY = re.compile(
    r"^(\s*)(?:(?:const|external)\s+)*factory\s+"
    r"([A-Z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)?)\s*\("
)

# A constructor is the one declaration written without a return type, which is
# also the shape of every call statement and of every widget in a Flutter tree.
# It is admitted only on evidence a call cannot carry: a ``this.``/``super.``
# parameter (legal only in a constructor's parameter list), or a parameter list
# holding no parenthesis of its own and closed by a body, an initialiser list or
# an arrow, or a named-parameter brace opening the list.  A parameter list is
# required to be paren-free because ``) {`` and ``) =>`` are NOT by themselves
# evidence against a call: a closure argument carries both, and
# ``Timer(d, () { ... });`` or ``ElevatedButton(onPressed: () {}, ...)`` would
# otherwise read as a declaration.  That costs the rare
# ``Foo(void Function(int) cb) {`` and refuses every closure-argument call,
# which is the pervasive shape.
# Left deliberately unmatched, because nothing tells them from a call:
# ``Foo();``, ``Foo._();``, and a formatter-split ``Foo(`` with its positional
# parameters on the lines below.  Those fall to REQ-d00254-D's second branch,
# which is the same answer Dart got for every declaration before this branch
# existed -- never a worse one.
_DART_CONSTRUCTOR = re.compile(
    r"^(\s*)(?:(?:const|factory|external)\s+)*"
    r"([A-Z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)?)\s*"
    r"\((?=[^)]*(?:this|super)\.|[^();]*\)\s*(?:\{|:|=>)|\s*\{\s*$)"
)

# void build() {  /  Future<void> load() async {  /  Widget build(BuildContext c) {}
_DART_FUNC = re.compile(
    rf"^(\s*)(?:(?:static|external|abstract)\s+)*"
    rf"(?:{_DART_RECORD_TYPE}\s*|{_DART_NOT_KEYWORD}(?:void|{_DART_TYPE})\s+)"
    rf"{_DART_NOT_KEYWORD}(?!Function\b)(\w+)\s*\("
)

# A signature the formatter split across lines leaves the return type on the
# line above, so the declaration line carries the name alone:
# ``getLastEnrollmentDisplay() async {``.  ``name(args) {`` and ``name(args) =>``
# are not statements in Dart -- no call, cascade or literal entry can be spelled
# that way -- so the shape is evidence enough, on the same terms the constructor
# demands: a parameter list holding no parenthesis of its own (which refuses
# every closure-argument call, ``setState(() {``) and closed on this line by a
# body or an arrow, with every statement-opening word refused.
_DART_CONTINUED_SIGNATURE = re.compile(
    rf"^(\s*){_DART_NOT_KEYWORD}([a-z_$][\w$]*)\s*"
    rf"\([^()]*\)\s*(?:(?:async|sync)\*?\s*)?(?:\{{|=>)"
)

# class X extends Y {  /  abstract class X {  /  mixin M on N {  /  enum E { ... }
_DART_CLASS = re.compile(
    r"^(\s*)(?:(?:abstract|base|final|interface|sealed|mixin)\s+)*"
    r"(?:class|mixin|enum|extension)\s+(\w+)"
)


# File extension to language mapping
_LANG_MAP: dict[str, str] = {
    ".py": "python",
    ".pyw": "python",
    ".js": "js",
    ".jsx": "js",
    ".ts": "js",
    ".tsx": "js",
    ".mjs": "js",
    ".cjs": "js",
    ".go": "go",
    ".rs": "rust",
    ".c": "c",
    ".cpp": "c",
    ".cc": "c",
    ".cxx": "c",
    ".h": "c",
    ".hpp": "c",
    ".java": "c",
    ".cs": "c",
    ".kt": "c",
    ".dart": "dart",  # test files additionally use dart_prescan()
}


def detect_language(file_path: str) -> str:
    """Detect programming language from file extension.

    Args:
        file_path: Path to the source file.

    Returns:
        Language key: 'python', 'js', 'go', 'rust', 'c', 'dart', or 'unknown'.
    """
    ext = Path(file_path).suffix.lower()
    return _LANG_MAP.get(ext, "unknown")


def _patterns_for(language: str) -> tuple[list, list, str]:
    """The function patterns, class patterns and scope mode for a language.

    ONE selection, read by every pre-scan that needs to recognise a
    declaration by sight: the context builder and ``declaration_starts``.
    """
    if language == "python":
        return [_PYTHON_FUNC], [_PYTHON_CLASS], "indent"
    if language == "js":
        return [_JS_FUNC, _JS_METHOD], [_JS_CLASS], "brace"
    if language == "go":
        return [_GO_FUNC], [_GO_STRUCT], "brace"
    if language == "rust":
        return [_RUST_FUNC], [_RUST_IMPL], "brace"
    if language == "c":
        return [_C_FUNC], [_C_CLASS], "brace"
    if language == "dart":
        # Getter before function: ``String get title`` would otherwise read as
        # a function named ``get``.  Factory and constructor before function: a
        # constructor has no return type, so the typed form cannot see it.  The
        # split signature last: it is the weakest evidence of the five and must
        # not answer for a line a fuller shape accounts for.
        return (
            [
                _DART_GETTER,
                _DART_FACTORY,
                _DART_CONSTRUCTOR,
                _DART_FUNC,
                _DART_CONTINUED_SIGNATURE,
            ],
            [_DART_CLASS],
            "brace",
        )
    # Unknown language: try Python-style patterns as fallback
    return [_PYTHON_FUNC], [_PYTHON_CLASS], "indent"


def _syntax_tree_reading(path: str | None, lines: list[tuple[int, str]]):
    """The tree-sitter reading of *lines*, or None where *path* has none."""
    if not path:
        return None
    from elspais.graph.parsers import syntax_tree

    if not syntax_tree.handles(path):
        return None
    return syntax_tree.read(path, "\n".join(text for _, text in lines))


# Implements: REQ-d00254-D
def declaration_starts(
    lines: list[tuple[int, str]],
    language: str,
    syntax: PythonSyntax | None = None,
    path: str | None = None,
) -> list[int]:
    """The line each function declaration in a file BEGINS at, ascending.

    REQ-d00254-D bounds a citation that no function encloses at "the start of
    the next function declaration (its first decorator line, where it has
    decorators)".  A decorator is part of the declaration written below it, so
    the declaration begins at the first decorator and not at the ``def``:
    counting from the ``def`` would leave the decorator lines of a function
    attributed to a citation written about something else.

    Read from the AST where the source parses, because a declaration written
    under an ``if`` or a ``try`` is a declaration like any other, and a
    structural walk that stopped at classes and functions would miss it --
    a missed declaration is exactly the hole this bound closes.
    ``python_line_context`` descends through the same compound statements for
    the same reason, so the extent and the bound agree about what a
    declaration is.
    Where the source does not parse, or the language has no AST here, the same
    patterns ``build_line_context`` recognises are matched line by line and
    the walk steps back over any decorators above the match.

    Returns an empty list when nothing can be read, so the caller imposes no
    bound rather than a wrong one.

    A file whose language ``syntax_tree`` reads (*path* names it) takes its
    declarations from that reading where the ``ast`` extra is installed, for
    the same reason the AST is preferred for Python.
    """
    if language == "python":
        syntax = _python_syntax(syntax, lines)
        if syntax.parsed:
            return list(syntax.declaration_starts)
    reading = _syntax_tree_reading(path, lines)
    if reading is not None:
        return reading.declaration_starts

    func_patterns, _class_patterns, _scope_mode = _patterns_for(language)
    found: set[int] = set()
    for idx, (ln, text) in enumerate(lines):
        if not any(pattern.match(text) for pattern in func_patterns):
            continue
        start = ln
        back = idx - 1
        while back >= 0:
            prev_ln, prev_text = lines[back]
            if _DECORATOR.match(prev_text):
                start = prev_ln
                back -= 1
                continue
            break
        found.add(start)
    return sorted(found)


# Implements: REQ-d00254-D
def build_line_context(
    lines: list[tuple[int, str]],
    language: str,
    syntax: PythonSyntax | None = None,
    path: str | None = None,
) -> dict[int, tuple[str | None, str | None, int, int]]:
    """Build function/class context map for each line.

    Pre-scans lines to determine which function/class each line
    belongs to. Supports Python (indentation-based) and C-family
    languages (brace-based scoping).

    After the initial scan, performs a forward-looking fixup: a comment line
    binds to the next function declaration below it, passing over blank lines,
    further comments, and the declaration headers (decorators, class
    statements) that may stand between the two. This handles the common pattern
    of ``# Implements: <REQ-ID>`` placed above a function. A comment the initial
    scan already placed inside a function is offered to the fixup as well, so a
    citation written directly above a NESTED declaration binds to that one
    rather than to the function that merely contains both; see
    ``the_walk_decides``.

    Args:
        lines: List of (line_number, content) tuples.
        language: Detected language key.
        syntax: The source already read by ``read_python``, where the caller
            holds it; read from *lines* otherwise.
        path: The file's path, which selects a ``syntax_tree`` reading.

    Returns:
        Dict mapping line_number to (function_name, class_name, function_line, function_end_line).
        function_end_line is 0 (sentinel) for text-based scanning since end lines are unreliable.
    """
    func_patterns, class_patterns, scope_mode = _patterns_for(language)

    # Implements: REQ-d00254-D
    # A citation's enclosing function bounds the lines it attributes, so the
    # precise reading is preferred wherever it is available.
    if language == "python":
        ast_context = python_line_context(lines, syntax)
        if ast_context is not None:
            return _bind_comments_to_declarations(lines, ast_context, func_patterns, class_patterns)
    reading = _syntax_tree_reading(path, lines)
    if reading is not None:
        return _tree_line_context(lines, reading, class_patterns)

    current_class: str | None = None
    current_class_indent: int = -1
    current_func: str | None = None
    current_func_indent: int = -1
    current_func_line: int = 0

    # Brace tracking for C-family scope
    brace_depth = 0
    func_brace_start: int = -1
    class_brace_start: int = -1

    line_context: dict[int, tuple[str | None, str | None, int, int]] = {}

    for ln, text in lines:
        stripped = text.strip()

        # Track braces for C-family languages
        if scope_mode == "brace":
            open_count = text.count("{")
            close_count = text.count("}")
            # Implements: REQ-d00254-D
            # The floor a declaration on THIS line encloses its body above is
            # the depth the line was reached at, before its own braces are
            # applied.  Deriving it from the depth afterwards by subtracting
            # only the opens mis-states it whenever a ``}`` shares the line --
            # ``Widget build(c) {}``, ``const Foo({super.key});`` -- and sets a
            # floor the depth can never fall back to, so the declaration stays
            # current over every line below it until something else replaces it.
            depth_before = brace_depth
            brace_depth += open_count - close_count

            # Exit function scope when braces close
            if current_func and brace_depth <= func_brace_start:
                current_func = None
                current_func_indent = -1
                current_func_line = 0

            # Exit class scope when braces close
            if current_class and brace_depth <= class_brace_start:
                current_class = None
                current_class_indent = -1

        # Check class patterns
        for pattern in class_patterns:
            class_match = pattern.match(text)
            if class_match:
                indent = len(class_match.group(1))
                # For indent-based: check if we've left current class
                if scope_mode == "indent" and current_class and indent <= current_class_indent:
                    pass  # Will be replaced below
                current_class = class_match.group(2)
                current_class_indent = indent
                current_func = None
                current_func_indent = -1
                if scope_mode == "brace":
                    class_brace_start = depth_before
                break

        # Check function patterns
        for pattern in func_patterns:
            func_match = pattern.match(text)
            if func_match:
                indent = len(func_match.group(1))
                # For indent-based: check if function exits class scope
                if scope_mode == "indent":
                    if current_class and indent <= current_class_indent:
                        current_class = None
                        current_class_indent = -1
                current_func = func_match.group(2)
                current_func_indent = indent
                current_func_line = ln
                if scope_mode == "brace":
                    func_brace_start = depth_before
                break

        # For indent-based: track scope exits via indentation
        if scope_mode == "indent" and stripped and not class_match and not func_match:
            actual_indent = len(text) - len(text.lstrip())
            if current_class and actual_indent <= current_class_indent:
                if not stripped.startswith("#") and not stripped.startswith("//"):
                    current_class = None
                    current_class_indent = -1
            if current_func and actual_indent <= current_func_indent:
                if not stripped.startswith("#") and not stripped.startswith("//"):
                    current_func = None
                    current_func_indent = -1
                    current_func_line = 0

        # Suppress match variable leaking (used in loop above)
        class_match = None  # type: ignore[assignment]
        func_match = None  # type: ignore[assignment]

        # func_end_line=0 sentinel: text-based scanning can't reliably determine end lines
        line_context[ln] = (current_func, current_class, current_func_line, 0)

    # Bind "# Implements: <REQ-ID>" and its like to the declaration below it.
    def _declaration_at(_idx, ahead_ln, ahead_text):
        for pattern in func_patterns:
            m = pattern.match(ahead_text)
            if m:
                _, ahead_class, _, _ = line_context.get(ahead_ln, (None, None, 0, 0))
                return (m.group(2), ahead_class, ahead_ln)
        return None

    def _assign(ln, target):
        ahead_func, ahead_class, ahead_ln = target
        _, class_name, _, _ = line_context[ln]
        line_context[ln] = (ahead_func, ahead_class or class_name, ahead_ln, 0)

    bind_unowned_comments(
        lines,
        the_walk_decides,
        _declaration_at,
        _assign,
        skippable=lambda text: opens_a_declaration(text, class_patterns),
    )

    # Implements: REQ-d00254-D
    # The last line a function was current for is the end of its extent. It is
    # read after binding so a comment bound to the declaration below it inherits
    # that declaration's extent rather than a zero.
    end_by_start: dict[int, int] = {}
    for ln, _text in lines:
        start = line_context[ln][2]
        if start and line_context[ln][0] is not None:
            end_by_start[start] = max(end_by_start.get(start, start), ln)
    for ln in line_context:
        name, class_name, start, _ = line_context[ln]
        line_context[ln] = (name, class_name, start, end_by_start.get(start, 0) if start else 0)

    return line_context


# Implements: REQ-d00269-E
def ast_string_literal_lines(source: str, syntax: PythonSyntax | None = None) -> set[int]:
    """Every line genuinely interior to a Python string literal.

    A keyword written inside a literal names a keyword rather than invoking
    one, and a line-based scanner cannot tell such a line from a comment.
    Only the parser knows, so the parser is asked.

    A literal spans lines ``lineno..end_lineno``. The opening line
    (``lineno``) is excluded: it may hold real code before the quote
    starts (``def render(label="x"):``), so a line merely *containing* a
    string constant is not, by itself, evidence the line is quoted text.
    Only the lines strictly after the opening line -- ``lineno + 1 ..
    end_lineno`` -- are interior to the literal's content and therefore
    excluded from binding.

    Returns an empty set when the source does not parse: a file the tool
    cannot read is not a file it may make claims about.

    *syntax* is the source already read by ``read_python``, where the caller
    holds it.
    """
    if syntax is None:
        syntax = read_python(source)
    return set(syntax.string_literal_lines)


# Implements: REQ-d00332-A
def ast_prescan(
    source: str,
    lines: list[tuple[int, str]],
    syntax: PythonSyntax | None = None,
) -> tuple[
    dict[int, tuple[str | None, str | None, int, int]],
    list[tuple[int, str, str | None]],
]:
    """Pre-scan Python source using AST for accurate class/function context.

    Uses ast.parse() to walk the syntax tree, immune to multiline strings,
    decorators, and other constructs that confuse text-based scanning.

    Args:
        source: Full source text of the file.
        lines: List of (line_number, content) tuples.
        syntax: *source* already read by ``read_python``, where the caller
            holds it.

    Returns:
        Tuple of (line_context, all_test_funcs):
        - line_context: Maps line_number -> (func_name, class_name, func_line, func_end_line)
        - all_test_funcs: List of (func_line, func_name, class_name)
    """
    if syntax is None:
        syntax = read_python(source)
    if syntax.error is not None:
        raise syntax.error

    # Implements: REQ-d00254-O
    # Where a test starts, in the same terms the runner uses. pytest reports a
    # test at the first line of its decorated definition, so a decorated test
    # is reported at its first decorator, not at `def`. Reading `def` here
    # would disagree with every result pytest writes for a decorated test --
    # which is every parametrized one -- and the result would bind to the file
    # instead of to the test that produced it.  ``read_python`` records each
    # test that way.
    #
    # (start, end_lineno, func_name, class_name): every test_* function inside
    # a Test* class, and every module-level test_* function.
    func_ranges = list(syntax.test_funcs)
    all_test_funcs = [(start, name, cname) for start, _end, name, cname in func_ranges]

    # Sort by line number for consistent ordering
    func_ranges.sort(key=lambda x: x[0])
    all_test_funcs.sort(key=lambda x: x[0])

    # Build line_context map: for each source line, determine which
    # function (if any) it falls within
    line_context: dict[int, tuple[str | None, str | None, int, int]] = {}
    for ln, _text in lines:
        func_name = None
        class_name = None
        func_line = 0
        func_end_line = 0
        for start, end, fname, cname in func_ranges:
            if start <= ln <= end:
                func_name = fname
                class_name = cname
                func_line = start
                func_end_line = end
                break
        line_context[ln] = (func_name, class_name, func_line, func_end_line)

    # Comment lines above a function def fall outside the AST range; bind them
    # to the function they describe.
    def _declaration_at(_idx, ahead_ln, _ahead_text):
        entry = line_context.get(ahead_ln, (None, None, 0, 0))
        return entry if entry[0] is not None else None

    bind_unowned_comments(
        lines,
        lambda ln: line_context[ln][0] is not None,
        _declaration_at,
        lambda ln, target: line_context.__setitem__(ln, target),
        skippable=opens_a_loop,
    )

    return line_context, all_test_funcs


def text_prescan(
    lines: list[tuple[int, str]],
) -> tuple[
    dict[int, tuple[str | None, str | None, int, int]],
    list[tuple[int, str, str | None]],
]:
    """Pre-scan source using text-based indent tracking.

    Fallback for non-Python files or when AST parsing fails.

    Args:
        lines: List of (line_number, content) tuples.

    Returns:
        Same tuple format as ast_prescan.
    """
    func_pattern = re.compile(r"^(\s*)def\s+(test_\w+)\s*\(")
    class_pattern = re.compile(r"^(\s*)class\s+(Test\w*)\s*[:(]")

    current_class: str | None = None
    current_class_indent: int = -1
    current_func: str | None = None
    current_func_indent: int = -1
    current_func_line: int = 0

    line_context: dict[int, tuple[str | None, str | None, int, int]] = {}
    all_test_funcs: list[tuple[int, str, str | None]] = []

    for ln, text in lines:
        class_match = class_pattern.match(text)
        if class_match:
            indent = len(class_match.group(1))
            current_class = class_match.group(2)
            current_class_indent = indent
            current_func = None
            current_func_indent = -1

        func_match = func_pattern.match(text)
        if func_match:
            indent = len(func_match.group(1))
            if current_class and indent <= current_class_indent:
                current_class = None
                current_class_indent = -1
            current_func = func_match.group(2)
            current_func_indent = indent
            current_func_line = ln
            all_test_funcs.append((ln, current_func, current_class))

        stripped = text.strip()
        if stripped and not stripped.startswith("#") and not class_match and not func_match:
            actual_indent = len(text) - len(text.lstrip())
            if current_class and actual_indent <= current_class_indent:
                current_class = None
                current_class_indent = -1
            if current_func and actual_indent <= current_func_indent:
                current_func = None
                current_func_indent = -1

        # func_end_line=0 sentinel: text-based scanning can't reliably determine end lines
        line_context[ln] = (current_func, current_class, current_func_line, 0)

    # Implements: REQ-d00254-D
    # A citation written above a test binds to it here too; without this a file
    # reaching this branch has no forward binding at all.
    def _declaration_at(_idx, ahead_ln, ahead_text):
        m = func_pattern.match(ahead_text)
        if not m:
            return None
        _, ahead_class, _, _ = line_context.get(ahead_ln, (None, None, 0, 0))
        return (m.group(2), ahead_class, ahead_ln)

    bind_unowned_comments(
        lines,
        lambda ln: line_context[ln][0] is not None,
        _declaration_at,
        lambda ln, target: line_context.__setitem__(ln, (target[0], target[1], target[2], 0)),
        skippable=opens_a_loop,
    )

    return line_context, all_test_funcs


# Implements: REQ-d00332-A
def _match_brace_end(
    lines: list[tuple[int, str]],
    start_idx: int,
    stop_line: int | None = None,
) -> tuple[int, bool]:
    """Return (end_line, accurate). `accurate` is False only when the brackets
    did not balance before the bound -- i.e. the span was clamped to `stop_line`
    (the next detected test()/group() start) or ran to EOF without depth<=0.
    A clean close is accurate even if a bracket appeared inside a quoted string
    on the way (a slightly-wrong END is harmless; attachment uses the START line).

    The brackets are read from the span's lines joined into one text, so a
    string or comment that opens on one line and closes on a later one is
    followed across them. The span closes at the end of the first line where
    the brackets have balanced.
    """
    from bisect import bisect_right

    from elspais.graph.parsers.dart_lexer import code_brackets
    from elspais.graph.parsers.patterns import comment_pattern_for_path

    span = lines[start_idx:]
    if stop_line is not None:
        # The span never reads past the line it is clamped at.
        bound = next((k for k, (ln, _t) in enumerate(span) if ln >= stop_line), len(span) - 1)
        span = span[: bound + 1]
    first = span[0][0]

    def clamped() -> tuple[int, bool]:
        # Clamped: never balanced before the next test. The clamp must never
        # produce an end before the span's own start line.
        return max(first, stop_line - 1), False  # type: ignore[operator]

    if stop_line is not None and first >= stop_line:
        return clamped()
    starts: list[int] = []
    offset = 0
    for _ln, text in span:
        starts.append(offset)
        offset += len(text) + 1
    joined = "\n".join(text for _ln, text in span)
    pattern = comment_pattern_for_path(".dart")
    assert pattern is not None
    depth = 0
    seen = False
    k = 0  # the line of the span being read

    def finish_line() -> tuple[int, bool] | None:
        """End line k; the span's end where it closes or is clamped, else None."""
        nonlocal k
        if seen and depth <= 0:
            return span[k][0], True  # clean close
        if k + 1 >= len(span):
            return span[k][0], False  # ran to EOF without closing
        k += 1
        if stop_line is not None and span[k][0] >= stop_line:
            return clamped()
        return None

    for at, bracket in code_brackets(joined, 0, pattern.marker):
        line = bisect_right(starts, at) - 1
        while k < line:
            if (done := finish_line()) is not None:
                return done
        if bracket in "([{":
            depth += 1
            seen = True
        else:
            depth -= 1
    while True:
        if (done := finish_line()) is not None:
            return done


# Implements: REQ-d00332-A
def dart_prescan(
    lines: list[tuple[int, str]],
) -> tuple[
    dict[int, tuple[str | None, str | None, int, int]],
    list[tuple[int, str | None, str | None]],
]:
    """Pre-scan Dart source: anchor each line to the test() that encloses it.

    Regex-detects test()/testWidgets() call sites and brace-matches each to its
    end line. func_name/class_name stay None (Dart test ids are line-based, not
    identifier-based); only func_line (the call-site line) and func_end_line are
    populated. The forward-look pass below binds a comment line above a test()
    to that test, if the comment is not inside another test. It binds a
    comment above a group() that holds a test to the extent of that group.

    Args:
        lines: List of (line_number, content) tuples.

    Returns:
        Tuple of (line_context, all_test_funcs):
        - line_context: Maps line_number -> (None, None, func_line, func_end_line)
        - all_test_funcs: List of (test_line, None, None) for each test()/testWidgets()
    """
    arr = lines
    # 0) collect ALL detected start lines (test + group) -- used to bound any
    #    runaway brace match: a span may never cross the next start line.
    start_lines = sorted(
        ln for ln, text in arr if _DART_TEST.match(text) or _DART_GROUP.match(text)
    )

    # 1) find each test() start and its brace-matched end (bounded)
    spans: list[tuple[int, int]] = []  # (start_line, end_line)
    inaccurate = False
    for i, (ln, text) in enumerate(arr):
        if not _DART_TEST.match(text):
            continue
        # next detected start strictly after this one (cap for the span)
        nxt = next((s for s in start_lines if s > ln), None)
        end, accurate = _match_brace_end(arr, i, stop_line=nxt)
        inaccurate = inaccurate or (not accurate)
        spans.append((ln, end))

    if inaccurate:
        from elspais.graph.parsers.parse_cache import reading_warning

        reading_warning(
            "Warning: dart_prescan could not balance a test() body before the "
            "next test or end-of-file; comment-inside-test span boundaries may "
            "be inaccurate."
        )

    # 2) line_context: each line inside a span -> that test (innermost wins)
    line_context: dict[int, tuple[str | None, str | None, int, int]] = {}
    for ln, _t in lines:
        owner_start = 0
        owner_end = 0
        best = -1
        for s, e in spans:
            if s <= ln <= e and s > best:  # innermost (largest start) wins
                best, owner_start, owner_end = s, s, e
        line_context[ln] = (None, None, owner_start, owner_end)

    # Implements: REQ-d00332-F+G
    # 3) This pass binds each unowned comment (a comment no test encloses) to
    #    the declaration below it.  A group start is a target, like a test
    #    start, only if the group holds a test.  The runner reports results for
    #    the tests inside a group.  It never reports results for the group.
    #    Consequently, a group that holds no test has no verdict for a
    #    citation.  _match_brace_end finds the extent of a group at its own
    #    closing bracket.  The extent does not stop at the next start, because
    #    the tests of the group start inside it.  If the brackets of a group
    #    never balance, then its extent is unknown.  Consequently, the group
    #    binds nothing and claims no test below it.
    bindable: dict[int, tuple[int, int]] = {s: (s, e) for s, e in spans}
    for i, (ln, text) in enumerate(arr):
        if _DART_GROUP.match(text) and ln not in bindable:
            end, accurate = _match_brace_end(arr, i)
            if accurate and any(ln < s <= end for s, _e in spans):
                bindable[ln] = (ln, end)

    bind_unowned_comments(
        lines,
        lambda ln: bool(line_context[ln][2]),
        lambda _idx, aln, _atext: bindable.get(aln),
        lambda ln, target: line_context.__setitem__(ln, (None, None, target[0], target[1])),
        skippable=opens_a_loop,
    )

    all_test_funcs = [(s, None, None) for s, _e in spans]
    return line_context, all_test_funcs


# Implements: REQ-d00332-A+E+F+G+I
def tree_prescan(
    lines: list[tuple[int, str]],
    reading,
) -> tuple[
    dict[int, tuple[str | None, str | None, int, int]],
    list[tuple[int, str | None, str | None]],
]:
    """Pre-scan a test file from a ``syntax_tree`` reading.

    Each test's extent is the declaration or call the syntax tree holds, so
    it ends where the test ends and never takes in the comments written above
    the next one.  A line inside several tests belongs to the innermost.  A
    comment no test encloses binds to the test, or to the group holding a
    test, written directly below it -- the same rule ``dart_prescan`` applies.
    """
    tests = sorted(reading.tests, key=lambda t: t[0])
    line_context: dict[int, tuple[str | None, str | None, int, int]] = {}
    for ln, _text in lines:
        owner: tuple[str | None, str | None, int, int] = (None, None, 0, 0)
        for start, end, name, group in tests:
            if start <= ln <= end and start > owner[2]:
                owner = (name, group, start, end)
        line_context[ln] = owner

    bindable: dict[int, tuple[str | None, str | None, int, int]] = {
        start: (name, group, start, end) for start, end, name, group in tests
    }
    for start, end, name in reading.groups:
        bindable.setdefault(start, (None, name, start, end))

    bind_unowned_comments(
        lines,
        lambda ln: bool(line_context[ln][2]),
        lambda _idx, ahead_ln, _text: bindable.get(ahead_ln),
        lambda ln, target: line_context.__setitem__(ln, target),
        skippable=opens_a_loop,
    )
    return line_context, [(start, name, group) for start, _end, name, group in tests]


# Implements: REQ-d00284-H
def _dart_description(text: str, i: int) -> str | None:
    """The description a ``test(`` / ``group(`` call's first argument writes.

    ``text[i]`` is just past the opening parenthesis, and the argument may run
    over many lines.  The description is known only where the argument is one
    or more adjacent string literals, which Dart joins into one string.
    """
    from elspais.graph.parsers.dart_lexer import dart_string

    while i < len(text) and text[i] in " \t\r\n":
        i += 1
    read = dart_string(text, i)
    if read is None:
        return None
    value, i = read
    while i < len(text) and text[i] in " \t\r\n":
        i += 1
    return value if i < len(text) and text[i] in ",)" else None


# Implements: REQ-d00284-E
def reads_test_names(path: str) -> bool:
    """Whether the scan reads the full name of each test in the file at ``path``.

    A test file's names are read where its framework names a test by the
    descriptions of the test and its groups, and may record no source line
    for a result, leaving the name to bind it by: Dart, and JavaScript or
    TypeScript where the ``ast`` extra reads them.
    """
    if path.endswith(".dart"):
        return True
    from elspais.graph.parsers import syntax_tree

    return syntax_tree.names_tests_by_description(path) and syntax_tree.available()


# Implements: REQ-d00284-G+H
def dart_test_names(lines: list[tuple[int, str]]) -> dict[int, str]:
    """Each Dart test's full name, keyed by the line its ``test(`` call starts on.

    The full name is the descriptions of the groups that enclose the test and
    its own description, in order, joined by single spaces: the name the Dart
    test runner records for it.  A test has no full name where any of those
    descriptions is not written as literals, or where a group above it has no
    known extent, because then which groups enclose it is unknown.
    """
    joined = "\n".join(text for _ln, text in lines)
    line_offsets: list[int] = []
    offset = 0
    for _ln, text in lines:
        line_offsets.append(offset)
        offset += len(text) + 1

    def description(idx: int, match: re.Match) -> str | None:
        return _dart_description(joined, line_offsets[idx] + match.end())

    groups: list[tuple[int, int | None, str | None]] = []  # (start, end, description)
    tests: list[tuple[int, str | None]] = []
    for i, (ln, text) in enumerate(lines):
        test = _DART_TEST.match(text)
        if test:
            tests.append((ln, description(i, test)))
            continue
        group = _DART_GROUP.match(text)
        if group:
            end, accurate = _match_brace_end(lines, i)
            groups.append((ln, end if accurate else None, description(i, group)))

    names: dict[int, str] = {}
    for ln, own in tests:
        parts: list[str | None] = []
        for start, end, group_name in groups:
            if start >= ln:
                break
            if end is None:
                parts.append(None)
            elif ln <= end:
                parts.append(group_name)
        parts.append(own)
        if all(part is not None for part in parts):
            names[ln] = " ".join(parts)  # type: ignore[arg-type]
    return names


# Implements: REQ-d00332-A, REQ-d00332-I
def external_prescan(
    file_entries: list[dict],
    lines: list[tuple[int, str]],
) -> tuple[
    dict[int, tuple[str | None, str | None, int, int]],
    list[tuple[int, str, str | None]],
]:
    """Build prescan data from externally-provided test structure.

    The extent of a test (its span of lines) ends at the end line its
    attribution record reports.  If the attribution record reports none, then
    the extent ends at the last line before the next test that is neither
    blank nor a comment.
    Consequently, the comment block above the next test binds to that test.
    This function does not read that block as the body of this test.

    Args:
        file_entries: List of dicts with keys: function, class, line, and
            optionally end_line.
        lines: List of (line_number, content) tuples.

    Returns:
        Same tuple format as ast_prescan.
    """
    all_test_funcs: list[tuple[int, str, str | None]] = []
    sorted_entries = sorted(file_entries, key=lambda e: e["line"])
    text_at = dict(lines)
    last_line = lines[-1][0] if lines else 0
    # (start, end, fname, cname)
    func_ranges: list[tuple[int, int, str, str | None]] = []

    for i, entry in enumerate(sorted_entries):
        start = entry["line"]
        fname = entry["function"]
        cname = entry.get("class")
        # Implements: REQ-d00332-A+C
        # An attribution record names one test, so an attribution record IS a
        # test. Reading a naming convention here asked every framework to spell its tests the way
        # pytest does, and a test named otherwise reached no node at all --
        # which then stripped the citation above it of its relationship and
        # reported the author for writing one.
        all_test_funcs.append((start, fname, cname))
        end = entry.get("end_line") or 0
        if not end:
            end = sorted_entries[i + 1]["line"] - 1 if i + 1 < len(sorted_entries) else last_line
            while end > start and (
                not text_at.get(end, "").strip() or is_comment_line(text_at.get(end, ""))
            ):
                end -= 1
        func_ranges.append((start, max(end, start), fname, cname))

    line_context: dict[int, tuple[str | None, str | None, int, int]] = {}
    for ln, _text in lines:
        line_context[ln] = (None, None, 0, 0)
        for start, end, fname, cname in func_ranges:
            if start <= ln <= end:
                line_context[ln] = (fname, cname, start, end)
                break

    # Implements: REQ-d00254-D, REQ-d00332-D+F
    # A citation above a test belongs to that test.  Every built-in pre-scan
    # route reads a citation the same way.
    by_start = {start: (fname, cname, start, end) for start, end, fname, cname in func_ranges}
    bind_unowned_comments(
        lines,
        lambda ln: bool(line_context[ln][2]),
        lambda _idx, ahead_ln, _ahead_text: by_start.get(ahead_ln),
        lambda ln, target: line_context.__setitem__(ln, target),
        skippable=opens_a_loop,
    )

    return line_context, all_test_funcs
