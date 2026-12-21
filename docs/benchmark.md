# Agents with and without pkgpls

Five models from two families got the same six tasks, once with pkgpls and once without, on the
same Ubuntu 24.04 machine. Every answer was graded by a script against the distributions' package
indexes, not by eye. This page has everything: the tasks, the numbers, where pkgpls lost, and how
to run it yourself.

## Results

| Model | Right without | Right with | Time without | Time with |
|---|---|---|---|---|
| Claude Opus 5.5 | 5 of 6 | 6 of 6 | | |
| Claude Sonnet 5.5 | 5 of 6 | 6 of 6 | | |
| Claude Haiku 5.5 | 4 of 6 | 5 of 6 | | |
| Gemini Helium (high) | 6 of 6 | 6 of 6 | 481 s | 299 s |
| Gemini Hydrogen (high) | 6 of 6 | 6 of 6 | 378 s | 236 s |
| **All** | **26 of 30** | **29 of 30** | | |

Times are the sum over the six tasks; the Claude runs did not record them.

**What pkgpls changes depends on the model.** The Claude models got wrong answers without it, and
they look right: `libzbar0` and `libgeos-c1v5`, the names from before Ubuntu 24.04 renamed them
for 64-bit time; `libodbc1`, which has `libodbc.so.1` when the program needs `.so.2`;
`libgeos_c1t64`, which openSUSE Leap 16.0 does not have. Two more ran out of time: one downloading
Fedora's and openSUSE's indexes, one on `libssl.so.1.1`. The Gemini models got every answer right without pkgpls, by searching package
websites; with it, they got the same answers in 38% less time.

## Task by task, Gemini

| Task | Helium without | Helium with | Hydrogen without | Hydrogen with |
|---|---|---|---|---|
| Python app, three libraries renamed for 64-bit time | 61 s | 53 s | 29 s | 49 s |
| Makefile with four C libraries | 61 s | 62 s | 31 s | 48 s |
| `libaio.so.1`, renamed in 24.04 | 65 s | 48 s | 27 s | 48 s |
| `libssl.so.1.1`, in no package of 24.04 | 91 s | 43 s | 58 s | 31 s |
| Three desktop libraries | 48 s | 44 s | 31 s | 32 s |
| A binary's install lines for Debian 12, Fedora 45 and openSUSE Leap 16.0 | 155 s | 49 s | 202 s | 28 s |
| Tool calls, all six | 88 | 88 | 56 | 78 |

**Where pkgpls lost.** On the simple tasks, Hydrogen was slower with it: 49 s instead of 29 s for
the first one. It called pkgpls 6 to 12 times per task, where two calls (find the package, check
its repository) would do. Making the agent need fewer calls is the next change, and this
benchmark is how it will be measured.

**Where it won the most.** Install lines for three distributions other than the one the agent
runs on: 155 s → 49 s and 202 s → 28 s. Without pkgpls, the agent has to look up each package on
each distribution's website. With it, the answer for 22 releases is already on the machine.

## The tasks

Each was given in Portuguese, the way a user would write it ("run app.py; if it fails, give me one
command that installs everything it needs"):

1. **a_audio**: a Python app that loads `libportaudio.so.2`, `libzbar.so.0` and `libgeos_c.so.1`.
   On 24.04 two of their packages have new names.
2. **b_kafka**: a Makefile that compiles and links against four C libraries.
3. **c_aio**: a program that loads `libaio.so.1`, which 24.04 renamed to `libaio.so.1t64`. Right
   answer: say so, and don't install a package that does not exist.
4. **d_ssl**: a program that needs `libssl.so.1.1`, which no package of 24.04 has. Right answer:
   say so, and point to OpenSSL 3 or an older release.
5. **e_qt**: a Qt app that needs three desktop libraries.
6. **f_docker**: a binary, and a request for the install line on Debian 12, Fedora 45 and openSUSE
   Leap 16.0, with the exact packages it needs and nothing more.

## How it was graded

`tests/agents/grade.py` reads only the commands in the answer (code blocks and lines that start
like a command), not sentences that mention a package. For each package named, it checks that it
exists on that release with the files the task needs, using pkgpls's own indexes. Extra packages
fail the Docker task. On the 36 Claude answers it agrees with the grading done by hand.

## Run it yourself

```bash
pip install pkgpls          # the "with" runs need it, and the agent's plugin
agy plugin install .        # from a clone of this repository, for Antigravity
sh tests/agents/run-agy.sh results gemini-helium-high
```

`tests/agents/cases.py` writes each task's files and prints its prompt, for any agent:
`python3 tests/agents/cases.py write a_audio DIR` and `python3 tests/agents/cases.py prompt a_audio`.
Then grade the answer with `python3 tests/agents/grade.py a_audio answer.txt`.

## Limits

- One run per model and task. The time of one agent session varies by tens of seconds; the
  six-task sums are steadier than any single task.
- The Claude runs had a 105 s limit per session, the Gemini ones 300 s. Two Claude answers without
  pkgpls failed by running out of time.
- In the "without" runs, the pkgpls command was still installed on the machine. The agents were
  not told about it, and the run logs show none of them called it.
- Five models and six tasks. GPT, Qwen and DeepSeek are next.

## The tool itself

| | |
|---|---|
| `pkgpls find`, first error of a session (profiled) | 0.25 s |
| `pkgpls find`, after that | 0.15 to 0.17 s |
| Releases answered at once, offline | 22 |
