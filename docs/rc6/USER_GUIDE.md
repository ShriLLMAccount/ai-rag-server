# Working with the coding agent (RC6)

For people who use the application. Replaces the guide of RC5; how it works inside: [ARCHITECTURE.md](ARCHITECTURE.md).

## Before the first run

1. **A project with files** (*Code* page).
2. **A model.** Any configured provider that is approved for the project's classification. Size matters much more than settings; what local models managed:
   [CODING_EVALUATION.md](CODING_EVALUATION.md).
3. **The sandbox** ([../DEPLOYMENT.md](../DEPLOYMENT.md)). It is off by default. Without it no test can run, and nothing about behaviour can be called *verified*.

## Describe the task

*Agent → New run*, or the *Agent* tab next to the editor.

**Every sentence becomes a point that is checked on its own.** So write what has to be true at the end, one demand in a sentence:

> `list_orders(page)` returns 20 orders per page. Page 2 starts with the 21st order. A page after the last one returns an empty list. A page below 1 raises
> `ValueError`. Do not change `count_orders`.

* **Examples are worth a lot.** `` `slug("A b")` returns `"a-b"` `` is turned into a test word for word, without a model.
* **Say what must stay.** "Do not change …", "only change `a.py`", "no new dependencies" are looked up afterwards.
* A **specification** in Markdown can be imported. It is stored word for word, and every point in it is listed with its section.
* Vague words ("appropriate", "as discussed") are pointed out. You decide whether to answer.

**How thorough** is chosen for the task and can be changed when the plan is shown.

| | Plan by a model | Tests from the task before the change | Last look at untested points | For |
|---|---|---|---|---|
| quick | no | only from examples in the text | no | small changes, documentation, tasks about tests |
| standard | for large tasks | yes, by a model | no | most tasks |
| thorough | yes | yes, asked again for points without a test | yes | long specifications |

**Slow or expensive model?** Try *quick* first and read the change with care. In a measurement with a small local model it solved about as many tasks as the others for a third of the tokens or less, but it can show almost nothing about its result.

The plan says what will really happen in this run, for example "no tests are written from the task". If you leave the choice to the application, it adds work after a
failure (another correction, a last look), within the limits of the run. Your own choice is never changed.

## From start to end

**1. Requirements and plan.** Read the table first; it costs a minute and is the best place to prevent a wrong result. Correct a wording, add what is missing, waive what you do not
want, move a sentence that is only an explanation. Then approve the plan.

**2. Tests from the task.** You see each test next to the words that it checks. Values that are not in your text are marked: please work them out, because a test with a wrong
value would lead the agent astray. You can reject the tests with a reason. After your approval they run once without the change.

**3. Change.** You see the difference and warnings. Accept it, accept some files, edit it, or reject it with a reason. The shown command runs right after your click, once, in an
isolated copy.

**4. If something fails,** the page says what kind of failure it is. The agent proposes a correction, which you see as a change again. If a test from the
task fails, it is first worked out once more what your text demands. If that does not confirm the test, you are asked: correct the value, leave the test out, or keep it. You can say why it is right.
No test that you approved changes silently.

**5. Result.** The box at the top says how far it is:

| It says | It means |
|---|---|
| Every requirement is verified | for each point there is a test that failed before and passes now, or a look-up. If you confirmed some by hand it says "or confirmed by you", and the box is blue, not green |
| Every required point … | the same, but something optional is open, or you waived a point |
| … The rest needs your eyes | documentation, points that no test can judge, and points whose tests leave out something that the point names |
| Only a part of the requirements is verified | the table shows which are not, and why |
| Something that was asked for does not work | a point is contradicted. You can still accept the result, after a confirmation |

For a point that no test shows, look at the change and press *It is fulfilled*. That holds until a file changes. *Name a test* ties an existing test to a
point, and *Run the tests again* shows its result before you decide. If the list was changed in another window, the page shows the new list first. *Apply to the project* writes one patch, which can be undone under *Code → Patches*.
Committing is up to you.

"Verified" means that the tests you approved say so. Read the tests: a wrong test that you approve proves the wrong thing.

You can close the browser at any time. The badge on *Agent* counts the runs that wait for you.

## If a run stops

| Message | Try |
|---|---|
| corrections used up, same failure again | a hint in one sentence ("the rounding happens in `money.py`"), then continue |
| answers could not be used | another model, or a smaller step. Models under about 3 billion parameters often fail here |
| the model repeats itself | the application ends such an answer and uses what was complete before. If it happens often, start the server with the settings that the maker of the model recommends, for Qwen3-Coder and llama.cpp `--repeat-penalty 1.05 --repeat-last-n 16384 --top-k 20 --top-p 0.8`; strongly compressed files (Q2, Q3) do it most |
| "the server delivered no text" in the history | some servers (llama.cpp with gpt-oss) throw away what a model asks for unless the tools are declared to them. The application notices that and declares them from then on. `"native_tools": true` in the configuration of the provider does it from the start |
| the answer was cut off | a higher limit *size of one answer*, above all for models that think before they answer |
| context too small | fewer files in the step, a larger context window |
| "test(s) … call the program in a way that it does not support" | look at the test. If it is nonsense, agree: it is left out, and its requirement does not count as verified any more, whatever other tests show. If it shows what you want, reject: it stays |
| "Correct or leave out these tests?" | compare the two values with your text. Agree if the test is wrong. If it is right, choose *Keep these tests* and say why in a sentence; then the program is corrected |
| "test(s) … still fail after a correction" | the correction got no further and was taken back. Decide who is right: leave the test out, or keep it |
| a question instead of a change | the model says that your text lacks something. Answer in a sentence, or write "decide yourself" |
| something is missing in the sandbox | add the package to the sandbox image, or say that the change must do without it |
| budget | look at what was used, then raise the limit |
| your files changed meanwhile | *Take my changes over into this run*; nothing of yours is overwritten |

You can change the model of a stopped run and continue with the same points, tests and files.

## Different models for different roles

*Other models for single roles*: planning, tests from the task, implementation, documentation, correction, review. A second model for *tests from the task* is the most useful one: a
misunderstanding of one model then meets a test of the other. The result says whether both came from one model, from related models, or from different ones. Each request is
checked against the project's classification.

## What the application remembers

*Agent → Project memory* shows entries with their origin and how often they were given to a model. After you applied a result, it keeps your answers and the points that
tests showed. The latter are forgotten as soon as the file changes. Only what you wrote or confirmed, or what the application checked itself, is given to a model. Every entry can be corrected or deleted.

## Everything else

Notebooks, llama.cpp settings, native tool calls and settings for administrators have not changed: [../rc5/USER_GUIDE.md](../rc5/USER_GUIDE.md).

## What the agent never does

Change your files before your last click, run a command that you did not see, use a provider you did not choose, change an approved test without asking, commit, push, or merge.
