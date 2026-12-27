# When the second window stops fitting

Run this example from the root of a Pareja checkout. It exercises the real
`Journal` API against two Python implementations of a window-sizing rule
from [Mesa IA](https://github.com/peperoni437/mesa-ia/blob/1.0.0/Sources/MesaLayout/Layout.swift). It uses a temporary journal, Python’s standard library and
no model calls. It never opens or moves a window.

```sh
python -m examples.window_review
python -m examples.window_review --width 1920 --minima 730 0 0
python -m examples.window_review --report
```

**Why the first draft fails.** Three windows share 1,300 usable points. The
first needs 700, the second needs 400 and the third can take any positive
width. A single pass fixes the first at 700 and divides the rest into 300
and 300. The second window is now 100 points too narrow. Recomputing the
share after each fixed width gives **700, 400, 200**.

**What gets reviewed.** A simulated reviewer compares each draft with a
slow reference that starts at the minimums and awards each spare point
to the leftmost narrowest window. It tests your input and 6,174 more cases covering
widths 1–18 and every triple of minimums 0–6. The default run finds 133 failures
in the first draft and zero in the revision. Pareja records the counterexample,
the response and the verdict under separate review tickets. Use `--report`
to see the Markdown record and code diff. Session IDs vary between runs.

**Scope.** Supply the usable width after margins and gaps, in logical points.
One to eight columns share equal weight. A zero minimum still reserves one
point. An impossible layout returns `None`. This example leaves out the
native app, weighted columns and real window measurements. Passing the grid
does not prove correctness for all inputs.
