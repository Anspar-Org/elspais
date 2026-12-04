# LINKING REQUIREMENTS TO CODE AND TESTS

Linking connects your requirements to the code that implements them and the tests that validate them. elspais scans your source files for one comment form -- a keyword, a colon and a list of references -- then builds a traceability graph showing what is covered and what is not.

## Code Linking

Add a comment above or inside any function that implements a requirement:

```python
# Implements: REQ-d00001-A
def hash_password(plain: str) -> str: ...
```

```javascript
// Implements: REQ-d00001-A
function hashPassword(plain) { ... }
```

```sql
-- Implements: REQ-d00001-A
CREATE PROCEDURE hash_password ...
```

## Comment Patterns

Every scannable file type is associated with exactly ONE comment pattern,
drawn from this named set. A *Traceability* keyword is read only in a comment
opened by that file's own pattern. A double dash introduces a reference in SQL
and is arithmetic in Python; a hash introduces one in Python and is nothing in
JavaScript.

<!-- generated: comment-patterns -->
<!-- Rendered from the program's own definitions; edits here are overwritten. Regenerate: python -m elspais.utilities.doc_tables -->

| Name | Marker | Extensions | Whole file names |
| --- | --- | --- | --- |
| `c-like` | `//` | `.c` `.cc` `.cjs` `.cpp` `.cs` `.cxx` `.dart` `.go` `.h` `.hpp` `.java` `.js` `.jsx` `.kt` `.kts` `.less` `.mjs` `.php` `.proto` `.rs` `.scala` `.scss` `.swift` `.ts` `.tsx` `.zig` | -- |
| `shell-like` | `#` | `.bash` `.cmake` `.dockerfile` `.ex` `.exs` `.hcl` `.jl` `.ksh` `.mk` `.nix` `.pl` `.pm` `.ps1` `.py` `.r` `.rb` `.sh` `.tf` `.tfvars` `.toml` `.yaml` `.yml` `.zsh` | `containerfile` `dockerfile` |
| `function-like` | `--` | `.ada` `.adb` `.ads` `.elm` `.hs` `.lua` `.sql` `.vhd` `.vhdl` | -- |
| `lisp-like` | `;` | `.clj` `.cljc` `.cljs` `.edn` `.el` `.lisp` `.lsp` `.rkt` `.scm` `.ss` | -- |
| `math-like` | `%` | `.cls` `.erl` `.hrl` `.sty` `.tex` | -- |
| `basic-like` | `'` | `.bas` `.frm` `.vb` `.vbs` | -- |
| `jinja-like` | `{#` | `.j2` | -- |

A whole file name is matched without regard to case: `Dockerfile`,
`dockerfile` and `DOCKERFILE` are one file type.
<!-- /generated: comment-patterns -->

This decides WHERE a reference may be written, never WHAT it may say. The
identifier grammar is one set of rules in every context that accepts a
reference -- a Python comment, a SQL comment and a spec metadata line all
admit exactly the same targets. There are no per-file reference overrides.

### Block comments carry no reference

Block comment forms -- `/* ... */` and `<!-- ... -->` -- are NOT supported for
linking. A *Traceability* keyword written inside one is never read:

```css
/* Implements: REQ-d00001-A */   <-- NOT read. CSS has no line comment.
```

```html
<!-- Implements: REQ-d00001-A -->   <-- NOT read.
```

A language whose only comment form is a block therefore has no reference form
at all. `.css`, `.html`, `.xml` and `.svg` are in that position, and are
associated with no pattern above. A Jinja template that RENDERS to one of them
is a different matter -- see below.

### Extensions outside the set

An extension the set does not name has no comment pattern, so no keyword in
that file is read anywhere. This is deliberately the restrictive answer:
guessing a marker would bind references off the strength of a shape. `.m`
(MATLAB `%` vs Objective-C `//`) and `.s` (assembler dialects disagree) are
left out for exactly that reason -- they cannot name ONE pattern.

A template (`.j2`) is `c-like` whatever it renders to -- `viewer.js.j2`,
`page.css.j2` and `conf.yml.j2` all annotate with `//`. A template is one
scannable file type, so it carries one pattern; reading the suffix beneath it
would give it several, and would silence the annotations in every template
rendering to a block-comment language.

Multiple requirements on one line:

```python
# Implements: REQ-d00001-A, REQ-d00002-B
```

`Refines:` is not valid in code files. Refines is a requirement-to-requirement
relationship (see `elspais docs graph-model`). Use `Verifies:` in code files
that produce pass/fail result output (e.g., benchmarks writing JUnit XML).

## Code Linking -- Multiline Lists

When a file implements many requirements, end the line with the list
separator and continue on the next comment line:

```python
# Implements: REQ-d00001-A,
#             REQ-d00002-B,
#             REQ-d00003
```

The separator is what says the list has not ended. Without it, the first line
is a complete list and anything below it is a citation with no keyword of its
own -- reported as an undeclared relationship (`references.undeclared`),
never as part of the list above it and never as an unresolved reference.

A list is continued this way and no other. Nothing outside a keyword's own
list declares a relationship: an indented identifier written beneath a
keyword line the separator did not continue is reported as an undeclared
relationship (`references.undeclared`) and produces nothing.

How you divide the references changes nothing about what they do. One list,
a list continued across lines, and separate keyword lines naming one
requirement each all declare the same relationships and attribute the same
code -- including the code a citation precedes when it sits in no function.
Divide the list to suit the reader.

## Test Linking

A test is linked by a comment above it, in exactly the form code uses. A
test function's NAME declares nothing, however it is spelled -- a test called
`test_REQ_d00001_A_hashes_with_bcrypt` is linked to `REQ-d00001-A` only if a
comment above it says so.

The recommended keyword in a test file is `Verifies:`, and it is the only one
a test file admits; `Implements:` and `Refines:` are read there and refused.

```python
# Verifies: REQ-d00001-A
def test_password_hashing(): ...
```

```python
# Verifies: REQ-d00001-A, REQ-d00001-B
def test_full_auth_flow(): ...
```

The colon is required, and it must abut the keyword: `# Verifies : REQ-d00001-A`
is prose.

> **Note:** Indented reference comments are supported.  Both column-0 and
> indented placements work:
>
> ```python
> class TestAuth:
>     # Verifies: REQ-d00001-A
>     def test_hashing(self):
>         ...
> ```

A citation speaks for the declaration it is written above, and for nothing
further down the file. A comment at the top of a file does not reach the
declarations below it, so each test carries its own.

```python
# Verifies: REQ-d00001-A
def test_bcrypt_cost(): ...


# Verifies: REQ-d00001-B
def test_no_plaintext_storage(): ...
```

A citation written where no declaration follows it -- at module level, above
statements rather than a `def` -- speaks for the executable lines after it, and
stops at the next citation or the next declaration, whichever comes first.
In a test file, such a citation binds to no test. Nothing a runner reports can
reach it. Consequently, it credits nothing, and `tests.unbound_citation` names
it. This rule includes a citation at the top of a test file with an import or
any other statement between it and the first test. The one exception is a
test file that a target declaring `file_results` scans: there such a citation
binds to the file, and the exit status of the target's command decides it
(`elspais docs test-targets`, *file_results*).

A citation written directly above a Dart `group(...)` that holds tests binds
to the group. The citation takes its verdict from the results of the tests
inside the group. It reads as passing if they all pass. It reads as failing if
any of them fails. A group that holds no test binds no citation.

A loop header between a citation and its test does not stop the citation. A
test declared in a loop body is one test that the runner reports once per
pass, and a citation written above the loop binds to it:

```dart
// Verifies: REQ-d00001-E
for (final status in [401, 403, 503]) {
  testWidgets('a $status refusal shows the reason', (tester) async { ... });
}
```

The loop header is the line that opens the loop: `for (...) {`,
`while (...) {`, `xs.forEach((x) {` or `xs.forEach((x) => {`, or Python's
`for x in xs:`. Any other line of work between them still ends the search.

## Multi-Assertion Syntax

Reference multiple assertions of the same requirement with a compact syntax
using the `+` separator:

```python
# Implements: REQ-d00001-A+B+C
```

This expands to three separate references:
  `REQ-d00001-A`, `REQ-d00001-B`, `REQ-d00001-C`

Works wherever a keyword introduces a reference list.

> **Configuration:** The multi-assertion separator defaults to `+` and can be
> changed via `multi_separator` under `[id-patterns.assertions]` in
> `.elspais.toml`. It is exactly one character; there is no value of it that
> turns the compact form off.

## A Target Not Yet Chosen

Where the target is not yet written, say so in place of naming it. A target
enclosed in `<...>` or `[...]` is a **placeholder**: it binds nothing, and it
is reported so the blank stays visible.

```markdown
Validates: <the sponsor-overlay data-sync requirement, not yet written>
```

The enclosure is what keeps a placeholder out of the identifier grammar's
reach, so it can never be read as a reference and a mistyped reference can
never be excused as a placeholder. What goes inside is yours; it is kept as
written until you replace it, and a comma inside the enclosure does not
divide the list.

A placeholder may sit beside real references, and the rest of the list is
read normally:

```markdown
Validates: REQ-p00014-A, <the escalation-tier requirement>
```

Placeholders appear under `references.placeholder`, at `info` by default.
This is the difference between a journey awaiting its requirement and one
whose author forgot the line: the first is reported as awaiting, the second
under `uat.inert_journey`.

> Placeholders work under any *Traceability* keyword, not only `Validates:`.

## Indirect Coverage

When a test validates a requirement that is implemented by code with an `Implements:` comment, coverage rolls up through the graph edges:

```python
# src/auth.py
# Implements: REQ-d00001-A
def hash_password(plain: str) -> str: ...
```

```python
# tests/test_auth.py
# Verifies: REQ-d00001-A
def test_hashing():
    result = hash_password("secret")
    assert result.startswith("$2b$")
```

Indirect coverage is tracked separately from direct coverage. Use `elspais viewer` to see the breakdown.

> **Note:** `elspais link` can recommend which tests should be linked to which requirements by analyzing import chains, function names, and keyword overlap. These are suggestions only -- run `elspais link` to see recommendations, then add explicit links where appropriate.

## When to Use Each Approach

  **Code files**: Add `# Implements: REQ-xxx` to functions that
  satisfy a requirement. Use `# Verifies: REQ-xxx` only for code
  that produces pass/fail result output (e.g., benchmarks). Do not
  use `Refines:` in code files.

  **Test files**: Use `# Verifies: REQ-xxx`. It is the only valid
  keyword in a test file, and a comment is the only thing that links a
  test -- its name never does.

  **Spec files**: Use `Implements:` for child requirements that fully
  satisfy a parent. Use `Refines:` when a requirement adds detail to
  another or splits an assertion into sub-assertions.

  **Unit tests**: Indirect linking is acceptable. If the function under
  test already has `# Implements: REQ-xxx`, the coverage rolls up. Add
  direct links only when the test validates something beyond what the
  function signature implies.

## AI Agent Instructions

The following snippet can be added to agent configuration files (e.g., CLAUDE.md) to guide automated linking:

```
When writing code that implements a requirement, add a comment
above the function:  # Implements: REQ-xxx-Y

When writing tests, use Verifies (not Implements):
  # Verifies: REQ-xxx-Y
  def test_description():

A test function's name links nothing. Only the comment does.

Use multi-assertion syntax for compact references:
  # Implements: REQ-xxx-A+B+C  (in code files)
  # Verifies: REQ-xxx-A+B+C   (in test files)
```

## Configuration

What a reference may look like comes from the identifier configuration, in
`[id-patterns]`. A repository declares its own canonical template, component
style, and the single character separating a requirement from an *Assertion*
label; references are read and written in exactly that form. In a federation
each repository keeps its own, and a reference is understood under the grammar
of whichever repository owns the identifier it names.

```toml
[id-patterns]
canonical = "{namespace}-{level.letter}{component}"

[id-patterns.assertions]
separator = "-"          # between component and label
multi_separator = "+"    # between labels, as in A+B+C
```

There is no list of alternative separators. One spelling is accepted, the one
configured, so a reference written some other way is reported rather than
quietly resolved.

The keyword that introduces a reference in a test file is
`scanning.test.reference_keyword` (default `Verifies`). Comment patterns are NOT
configurable: each file type is associated with exactly one, from the named set
above, and a keyword inside a block comment is not read.

Where the list *ends* needs no knowledge of the language. A reference list is
identifiers, separators and whitespace, so it ends at the first content that is
none of those. `# Implements: REQ-d00001-A  # the only place this happens` binds
`REQ-d00001-A` and leaves the rest out of the list, and so does
`// Implements: REQ-d00001-A -- why` in a `.js` file: the double dash is
content the list is not made of, whatever it means in that language.

Everything from where the list ended is left over. It binds nothing. Where it
names a requirement, it is reported as an undeclared relationship, since a
requirement named without a keyword declares nothing; where it names none, it
is prose and nothing is reported.

The reference is read only where the first whitespace-delimited word IS that
reference. `REQ-d00001--A` is one word, so the identifier never ended: it is
reported as a reference written wrongly rather than read as `REQ-d00001`
followed by something else.

See `elspais docs config` for the full configuration reference.

## What a reference report says

Every reported reference carries a **class** — how far reading it got — and one
or more **codes** naming what is wrong with it. The classes are fixed, because
a project configures a severity per class. The codes are open: a diagnosis
becomes more specific over releases without anything having to be
reconfigured.

Each row below is an input and what the tool reports for it. The identifier
configuration is the default one shown above (`REQ-`, five numeric digits, `-`
before an *Assertion* label, `+` between labels), and the repository holds
`REQ-d00001` with assertions A and B.

| Input | Class | Codes |
|---|---|---|
| `# Implements: REQ-d00001` | — | binds |
| `# Implements: not a reference` | malformed | `E_NOT_AN_IDENTIFIER` |
| `# Implements: REQ-d00001+A` | malformed | `E_WRONG_ASSERTION_SEPARATOR` |
| `# Implements: REQ-d00001-A-B` | malformed | `E_WRONG_MULTI_SEPARATOR` |
| `# Implements: REQ-d00001-1` | malformed | `E_LABEL_OUT_OF_SERIES` |
| `# Implements: REQ-d123456` | malformed | `E_COMPONENT_OUT_OF_RANGE` |
| `# Implements: REQ-d00001-AB` | malformed | `E_IDENTIFIER_WITH_TRAILING_TEXT` |
| `# Implements: REQ-d00001 (A, C)` | — | binds `REQ-d00001`; the list ends at `(A`, and `(A, C)` names no requirement |
| `# Implements: REQ-d00001-A - one environment` | — | binds `REQ-d00001-A`; the rest names no requirement |
| `# Implements: REQ-d00001-A + B` | — | binds `REQ-d00001-A`; the spaced `+ B` is not part of the list |
| `# Implements: REQ-d00001-A # why` | — | binds `REQ-d00001-A`; the rest is left over |
| `# Implements: REQ-d00001,,REQ-d00002` | malformed | `E_EMPTY_ITEM` |
| `# Implements: REQ-d00001,` (nothing follows) | malformed | `E_TRAILING_SEPARATOR` |
| `# Implements:` | malformed | `E_EMPTY_REFERENCE_LIST` |
| `# Implements: WIDGET-42` | unknown_namespace | — |
| `# Implements: REQ-d00099` | unknown_requirement | — |
| `# Implements: REQ-d00001-Z` | unknown_assertion | — |
| `# Implements: REQ-d00001, REQ-d00001` | forbidden | `E_DUPLICATE_ITEM` (both instances) |
| `# Implements: REQ-d00001-A+B, REQ-d00001-B` | forbidden | `E_DUPLICATE_ITEM` (both items: each names `B`) |
| `# Refines: REQ-d00001` (in a code file) | forbidden | — |
| `# Implements: req-d00001` | — | binds; `E_NON_CANONICAL_SPELLING` `E_WRONG_CASE` |
| `# Implements: REQ-d1` | — | binds; `E_NON_CANONICAL_SPELLING` `E_WRONG_PADDING` |
| `#Implements: REQ-d00001` | — | binds; `E_KEYWORD_NO_MARKER_SPACE` |
| `# implements: REQ-d00001` | — | binds; `E_KEYWORD_WRONG_CASE` |
| `# **Implements**: REQ-d00001` (off markdown) | — | binds; `E_KEYWORD_MARKDOWN_EMPHASIS_OFF_MARKDOWN` |
| `#   REQ-d00001` (no keyword above) | — | reported as an undeclared relationship |

A copy made by `Satisfies:` is named `<declaring>::<original>`, for example
`REQ-p00002::REQ-d00001`. That name is the graph's, not one an author writes:
`::` is reserved out of every identifier, so a reference spelled that way is
`malformed` with `E_NOT_AN_IDENTIFIER`, whichever repository holds the copy. Where
the graph holds a copy under that name, the report names the original to cite
instead.

The `forbidden` class covers every reference that reads and resolves and whose
relationship is refused anyway. Its description says only what is true of all
of them; which refusal it was is the finding's code.

Where the code names a defect in how the reference was spelled, the report
also carries a sentence naming what the code alone cannot: which separators
this repository configures, and — for content the grammar could not account
for — where the reference ended and the leftover began. A reference that was
spelled correctly and simply names nothing this graph holds carries no such
sentence, because there is nothing about its spelling to describe.

`E_COMPONENT_OUT_OF_RANGE` is the value being wrong rather than the spelling:
five configured digits bound the component at 99999, and no amount of
repadding makes 123456 fit. It is reported instead of a padding or
trailing-text code precisely because those would name a defect the author does
not have.

`E_SYNTAX_ERROR` accompanies every reported fault. Carried *alone* it is the
report that nothing more specific is known — the tool declining to guess, not
the absence of a diagnosis. That is also what an item admitting two accounts of
equal extent carries: a code is issued only where the input determines the
defect it names, so where two accounts each explain the item, neither is
issued and the generic code stands alone.

The last six rows are not reference faults, and none of them costs a
relationship. A reference spelled in a form the configuration admits that is
not the canonical one — different case, different padding, an alias — binds
exactly as the canonical spelling would and is reported under
`references.identifier_form`, carrying `E_NON_CANONICAL_SPELLING` plus
whichever of case and padding the two spellings determine. The finding names
the file and the line; nothing rewrites the annotation for you. A keyword written in a non-canonical form is the same fact about
the keyword rather than the referent, reported under
`references.keyword_form`. And a comment opening with an identifier that no
keyword introduces is a relationship its author appears to intend and has not
spelled; it is reported under `references.undeclared` and produces nothing.
