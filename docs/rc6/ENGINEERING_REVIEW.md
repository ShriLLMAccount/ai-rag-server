# RC6 engineering review

Five separate contexts read the difference between RC5 (`fc962ef`) and RC6 and tried to break it. They saw the code and the task of the
version, not the reasoning of the author. They are contexts of the same AI system that wrote the code, **not an external audit**. Each
finding below was reproduced with a script by the reviewer (scripted models, no sandbox unless stated), unless the row says "read".

* A: requirements and evidence. B: state, recovery, integrity. C: tests and benchmark. D: context, resources, routing. E: page and documents.
* Severity: critical, high, medium, low. Confidence is high for all rows unless stated.
* "Expected" is also the recommendation: every correction makes the program do what stands there.
* Status: **fixed**, with where the test is and its name without `test_`: review_evidence, review_state, review_context, page_facts are
  `tests/integration/test_rc6_*.py`; review_words is `tests/unit/test_rc6_review_words.py`; coding_eval is `tests/unit/`, coding_bench is
  `tests/integration/`; "browser walk" is a step of `tests/e2e/requirements_walk.cjs`. What is left stands under "Not corrected".

**Result: 16 + 13 + 14 + 15 + 15 = 73 findings, 6 of them critical; all corrected.** A sixth context later read the largest correction and found 19 more, 3 of them critical, and in a second look at what was written anew 13 more, again 3 of them critical (section F). Most of the tests were also run against the reviewed version (`83bb6dc`): they fail there.
The reviewers of A to E did not look at the corrections; the tests did.

Paths are relative to `backend/airag/agent/`.

## A: requirements and evidence

| ID | Severity | Component | Expected | Observed | Status |
|---|---|---|---|---|---|
| A-1 | critical | `evidence` | A test is proof only if it noticed that something was missing | A test file that cannot be loaded before the change (one import of a new name) made **all** its tests proof, also of behaviour that was already there or still wrong | fixed (review_evidence: `a_file_that_could_not_be_loaded_proves_nothing_about_its_other_tests`) |
| A-2 | critical | `engine._guard_approved`, `acceptance` | Nobody changes an approved test without asking | Constants, helpers and imports of the same file could be changed without a warning; the test kept its proof | fixed (review_evidence: `the_values_of_an_approved_test_cannot_be_changed_by_the_author_of_the_change`) |
| A-3 | critical | `requirements.classify` | "Add `mean` without new dependencies" is a requirement for behaviour | It became a restriction and was verified because no package was imported, although `mean` did not exist | fixed (review_evidence: `a_comment_fulfils_no_requirement`) |
| A-4 | critical | `evidence.record` | A compatibility point needs a test that looks at it | Any test of the project that still passed verified every such point | fixed (review_evidence: `a_wrong_behaviour_that_stays_is_no_kept_restriction`) |
| A-5 | critical | `requirements.extract` | Different points stay different | The comparison for duplicates ignored signs, operators, the sentence above a list and the section: `f(5)` and `f(-5)` became one | fixed (review_evidence: `pairs_that_differ_in_one_sign_or_in_their_place_stay_two`) |
| A-6 | critical | `requirements.classify` | A sentence with a condition and a result is a requirement | "If a value is negative, `mean` raises `ValueError`" became an explanation and left the count; so did a criterion written by the person | fixed (review_evidence: `a_rule_with_a_word_for_a_mistake_is_a_requirement`) |
| A-7 | high | `evidence`, `acceptance.problems` | A test that checks nothing is no evidence | Tests without an assertion, `assert (x == 3, "text")`, `async def` in a normal `TestCase`, and tests whose decisive parameter is marked `xfail` counted | fixed (review_evidence: `a_test_that_checks_nothing_shows_nothing`) |
| A-8 | high | `evidence._state` | "Fix `mean` for lists with `None`" needs its own test | Verified because tests of another point use `mean` | fixed (review_evidence: `a_correction_with_a_condition_needs_a_test_of_its_own`) |
| A-9 | high | `evidence._check` | "Write a test" needs a test that ran and checks something | A skipped test and one that consists of `pass` were enough | fixed (review_evidence: `a_test_that_was_asked_for_has_to_run_and_to_check_something`) |
| A-10 | high | `evidence.register` | A test for the old wording proves nothing about the new one | As soon as the file was registered again, the unchanged test counted for the new wording | fixed (review_evidence: `the_old_test_does_not_show_the_new_wording`) |
| A-11 | high | `evidence._check` | "Do not change `total` and tests/x.py": both hold | The first thing found decided, for two names at random; "except", "outside of" and "do not use module x" were read wrongly | fixed (review_evidence: `every_thing_that_a_restriction_names_is_looked_at`) |
| A-12 | high | `examples` | The wrong present value of a report is no expected value | "returns `190`, but it should return `180`" gave a test for 190 | fixed (review_evidence: `the_wrong_value_of_a_report_is_not_expected`) |
| A-13 | high | `requirements` | Headings and bold lines can be requirements; headings of the request structure it | They were lost; "Out of scope" in the request gave required points; "Carry out the imported specification." became a point | fixed (review_evidence: `headings_and_bold_lines_that_ask_for_something_are_points`) |
| A-14 | medium | `requirements.pieces` | One point, one row | Nested lists, several sentences in one entry, "•", "a)", rows of a table and texts in other scripts became one row, cut after 4,000 characters | fixed (review_evidence: `every_point_has_its_own_row`, `a_test_that_leaves_out_what_a_point_names_does_not_verify_it`) |
| A-15 | medium | `requirements.sentences` | Reading a text takes linear time | 20,400 characters of initials took 8.9 s while the database was locked | fixed (review_evidence: `a_text_of_any_shape_is_read_in_a_moment`) |
| A-16 | medium | `requirements.classify`, `service` | One word does not decide | "bonus" made a point optional, "document" made it documentation, the file name `test_acceptance_*` made a test "written from the task" | fixed (review_evidence: `only_a_mark_makes_a_point_optional`) |

## B: state, recovery, integrity

| ID | Severity | Component | Expected | Observed | Status |
|---|---|---|---|---|---|
| B-1 | high | `engine._guard_approved` | as A-2 | A helper of an approved test was emptied without a warning, the point stayed verified | fixed (review_state: `the_helper_of_an_approved_test_is_as_protected_as_the_test`) |
| B-2 | high | `service`, `evidence.register` | New wording makes waiting tests stale | A point was changed while its tests waited for approval; the approval was still accepted and the old test counted for the new text. Also after taking back a correction | fixed (review_state: `tests_for_the_old_wording_cannot_be_approved_for_the_new_one`, `taking_back_a_correction_does_not_renew_old_tests`) |
| B-3 | high | `acceptance.take_over` | A test that forgot an import can be corrected | Only bodies of tests were compared, so the right file with the import was dropped and no program could pass | fixed (review_state: `a_test_that_forgot_an_import_gets_corrected`) |
| B-4 | medium | `testing.with_new_tests` | Names of tests that no longer exist leave the comparison | They stayed, and the run could never pass ("1 test that passed before did not run") | fixed (review_state: `the_comparison_forgets_the_tests_of_an_earlier_version`) |
| B-5 | medium | `engine.content`, `close` | Evidence only for the files at the end | A cancelled run said "every requirement is verified" for files that were changed after the last test | fixed (review_state: `a_cancelled_run_claims_nothing_new`) |
| B-6 | medium | `service` | "Go on without the tests from the task" removes them | An earlier approved version stayed, ran and failed | fixed (review_state: `going_on_without_tests_takes_the_approved_ones_out_as_well`) |
| B-7 | medium | `author` | A waived point does not matter for its neighbours | The corrected test file was refused because it named the waived point, and the page said "kept" | fixed (review_state: `a_waived_neighbour_does_not_block_the_correction_of_a_test`) |
| B-8 | medium | `requirements`, `service.create` | Reading a text does not block other writes | Two quadratic places, inside the write transaction | fixed (review_state: `another_write_succeeds_while_a_hostile_text_is_read`) |
| B-9 | medium | `engine._take_back` | An interruption leaves files and database in agreement | Files were taken back, the database was not; the step could not be left out afterwards | fixed (review_state: `an_interruption_while_a_correction_is_taken_back`) |
| B-10 | medium | `evidence`, `service` | A test is compared once; the limit of corrections holds | Each corrected version could be compared again; rejecting it started a correction beyond the limit | fixed (review_state: `a_test_is_not_compared_again_and_again`, `refusing_a_corrected_test_needs_a_correction_that_is_left`) |
| B-11 | medium | `evidence` | The sentence "failed without the change" is true | It was also shown for tests that could not be loaded and for tests that the person named | fixed (review_state: `a_named_test_says_what_it_showed_and_loses_its_word_when_it_changes`) |
| B-12 | medium | API | A decision belongs to what the person saw | "Fulfilled" from an old tab confirmed a newer version of the files; the final approval did not cover points added since | fixed (review_state: `a_confirmation_from_an_old_view_is_refused`, `a_result_is_not_accepted_with_points_that_were_not_seen`) |
| B-13 | low | several | – | A test named at the end was not looked up in the last result; `before` was kept after taking over newer project files; no maximum for added points | fixed (review_state: `naming_a_test_at_the_end_uses_the_last_run`, `what_the_person_repaired_is_not_credited_to_the_change`, `a_run_takes_a_limited_number_of_points`) |

## C: tests and benchmark

Found before any number of the new benchmark was published. No held-out or validation file was opened by the reviewer.

| ID | Severity | Component | Expected | Observed | Status |
|---|---|---|---|---|---|
| C-1 | high | `scripts/coding_eval.py` | The same statement counts the same for both versions | "Tests passed" counted as a claim for RC5, for RC6 only "every requirement is verified"; **favoured RC6** | fixed (coding_eval: `the_same_sentence_to_the_user_counts_the_same_for_every_version`) |
| C-2 | high | `judge`, `outcome` | An optional point does not decide over "solved" | A result without the optional point of d-15 was "wrong" | fixed (coding_bench: `an_optional_point_does_not_decide_over_solved`) |
| C-3 | high | `single` | The single request differs in having one request, not in worse instructions | It lacked two general rules, was not told that files were missing, and always had to write whole files; **handicapped the single request** | fixed (coding_bench: `the_single_request_gets_the_general_rules_and_the_names_of_all_files`) |
| C-4 | high | `outcome` | "Nothing to do" is solved only by saying so | An unusable answer, and a needless change of the program, counted as solved | fixed (coding_bench: `nothing_to_do_has_to_be_said_and_a_needless_change_is_wrong`) |
| C-5 | high | `table`, `run` | A crash counts as "no result" | The task disappeared from all columns without a word | fixed (coding_bench: `a_crash_is_a_line_and_other_settings_do_not_continue_a_file`) |
| C-6 | medium | `says_complete` | A claim needs a finished run | Stopped runs that were never applied counted as false claims; **handicapped RC6** | fixed (coding_eval: `a_run_that_stopped_claims_nothing`) |
| C-7 | medium | `restart` | The task with an interruption interrupts a request | The request had always finished before | fixed (coding_bench: `the_interrupted_task_is_interrupted_in_the_middle_of_a_request`) |
| C-8 | medium | `run`, `table` | One file, one version, one setting | Continuing with other settings mixed them; overlapping calls counted a task twice | fixed (coding_eval: `a_table_names_what_is_missing_and_refuses_mixed_files`) |
| C-9 | medium (confidence medium to high) | `evidence.completion` | A failed run of the tests is never "verified", and a test says so | The rule was right, but no test noticed when it was taken out | fixed (review_evidence: `every_requirement_met_but_an_old_test_broken_is_failed`) |
| C-10 | medium | `points`, tests | The numbers about single points are complete | Statements without a counterpart were left out silently; one row with the whole text counted as "everything recognised" | fixed (coding_eval: `statements_about_single_requirements_are_compared_with_the_hidden_tests`) |
| C-11 | medium | tests | Limits do not depend on the strategy, and a test notices it | The test compared the limits before the strategy was set | fixed (page_facts: `the_limits_and_the_privacy_of_a_run_do_not_depend_on_its_strategy`) |
| C-12 | medium | statistics | The interval has the stated coverage | Points of one task were treated as independent: 74 % instead of 95 % in a simulation | fixed (coding_eval: `points_of_one_task_do_not_count_as_independent`) |
| C-13 | low | options | A misspelt option is an error | It was dropped without a word | fixed (coding_bench: `an_option_that_no_version_knows_is_an_error_and_one_that_this_version_lacks_is_stated`) |
| C-14 | low | task d-16 | The hidden check notices each missing point | One wrong program was not in its list | fixed (coding_eval: `the_acceptance_tests_fail_before_and_pass_after_the_solution`) |

## D: context, resources, routing

| ID | Severity | Component | Expected | Observed | Status |
|---|---|---|---|---|---|
| D-1 | high | `acceptance.is_acceptance` | Only the tests of this run are hidden from the author of the change | Decided by the file name, so tests of an earlier run were hidden, and their numbers were read as points of the new task | fixed (review_context: `the_tests_of_an_earlier_run_are_tests_of_the_project`) |
| D-2 | high | `diagnosis` | A module that the task asks for and that has another name is corrected | "The sandbox has no package slugs", the run stopped. Also for "not found" in a message of the program | fixed (review_context: `a_module_in_the_wrong_place_is_corrected`) |
| D-3 | high | `author.compare` | "The test is right" only after a clear answer | An empty answer, a refused request and "the test is wrong" in words all counted as a confirmation | fixed (review_context: `no_answer_about_a_test_does_not_make_it_right`) |
| D-4 | high | `briefing.targets` | Files are chosen by the specification too | Without a plan only the words "Carry out the imported specification" were used, so the named file was not shown | fixed (review_context: `a_file_that_only_the_specification_names_is_shown`) |
| D-5 | high | `engine._fit` | No request is larger than the window (also in RC5) | Six read requests in one answer gave 12,476 tokens for a window of 8,192 | fixed (review_context: `no_request_is_larger_than_the_window`) |
| D-6 | high | `briefing`, `proposal` | The author of the change does not see the tests from the task before one fails | Visible through a folder in the plan, through `read_test_result`, in a refusal text and for tests of later steps | fixed (review_context: `the_author_of_the_change_never_sees_what_will_be_tested`, `a_correction_does_not_show_the_tests_of_later_steps`) |
| D-7 | high | `context.data_block` | Content cannot end its block (also in RC5) | `DATA>>>>` became `DATA>>>` | fixed (review_context: `no_text_can_end_its_own_block`) |
| D-8 | medium | `briefing`, `diagnosis` | Test output stands inside the marks | The first line of a failure stood outside, twice | fixed (review_context: `what_a_test_prints_stands_only_between_the_marks`) |
| D-9 | medium | `briefing` | "Not part of this task" reaches the model | Only "waived" did | fixed (review_context: `a_point_that_a_person_took_out_is_not_asked_for`) |
| D-10 | medium | `briefing.hidden_points` | A long specification works as in RC5 | 200 points did not fit into a window of 8,192 and the run stopped | fixed (review_context: `a_long_list_of_points_does_not_stop_a_run`) |
| D-11 | medium | `context.build` | The model knows what was left out | Files and even the test result were missing without a remark | fixed (review_context: `a_file_without_room_is_named`) |
| D-12 | medium | `engine.ask` | Native tools are those of the text, and they are counted (partly RC5) | All 13 were offered, 1,368 tokens uncounted | fixed (review_context: `native_tools_are_those_of_the_text_and_they_are_counted`) |
| D-13 | medium | `engine` | The planner tries a shorter request (also in RC5) | The second attempt was dead code | fixed (review_context: `a_request_for_a_plan_is_shortened_once_the_provider_refuses_its_length`) |
| D-14 | low | `prompts` | Instructions agree | `report_blocker` and `report_wrong_test` for the same case; a tool named that is not offered | fixed (review_context: `a_tool_that_a_request_names_is_described_in_it`) |
| D-15 | low | `diagnosis`, `strategy` | Hints are true | A missing import in the program was described as a wrong name in the test; a pasted log made a task "long"; a named path counted several times | fixed (review_context: `a_hint_names_what_is_missing_and_where`, `a_pasted_log_does_not_make_a_task_large`) |

## E: page and documents

| ID | Severity | Component | Expected | Observed | Status |
|---|---|---|---|---|---|
| E-1 | high | `agent.js` | The decision card shows the present level after a point is corrected | After one edit of the plan the card was never drawn again: header "needs your eyes", card green "every requirement is verified"; a needed confirmation never appeared | fixed (browser walk: the card follows a change of the points) |
| E-2 | high | `evidence.table` | A test for the old wording no longer counts | A point stayed verified through its own outdated test ("the tests of R1 use it") | fixed (review_evidence: `the_old_test_does_not_show_the_new_wording`) |
| E-3 | high | `agent.js` | "+ Add a step" adds a step | An error in the browser; an invisible step without a title blocked the approval | fixed (browser walk: steps can be added and removed, except where that means nothing) |
| E-4 | high | `agent.js`, `/state` | After "no longer current" the new list is shown before it can be approved | The new digest was taken over while the old list stayed on the screen; the second click approved it | fixed (browser walk: nobody accepts a list that another window has changed) |
| E-5 | high | `agent.js` | Typed text survives a correction of a point | Remarks, command, and an edited test file were lost without a message | fixed (browser walk: a corrected test is the one that is shown, also after a point was changed) |
| E-6 | medium | `evidence.completion`, page | Green only if nothing listed has failed | A failed optional point left everything green; waived points were not mentioned | fixed (review_words: `an_optional_point_that_does_not_work_is_not_hidden_behind_a_good_result`) |
| E-7 | medium | page, `service` | "It is fulfilled" works or is not offered | Offered for failed points, without any effect | fixed (browser walk: the card follows a change of the points) |
| E-8 | medium | `agent.js` | The list of tests shows the version of the person | It kept the text of the model | fixed (browser walk: a corrected test is the one that is shown, also after a point was changed) |
| E-9 | medium | `strategy`, page | The card says what happens in this run | "Tests are written from the task" also where none are | fixed (review_words: `a_strategy_is_described_by_what_happens_in_this_run`) |
| E-10 | medium | page, `service` | What the page asks for can be done | A point added at the end had no next action; a named test could not be run | fixed (browser walk: the tests can run again before the decision) |
| E-11 | medium | page | A field that does not count cannot be edited | Edits of the step "Tests from the task" were dropped without a message | fixed (browser walk: steps can be added and removed, except where that means nothing) |
| E-12 | medium | `requirements.js` | Refused text can be corrected | The dialog closed before the server answered; the text was lost | fixed (browser walk: a dialog stays open with its text until the server took it) |
| E-13 | medium (confidence medium) | page | Success colour only for what was shown | "Completed" in green without any test; "verified" for points that only a person confirmed | fixed (review_words: `the_name_of_a_result_says_no_more_than_the_list`) |
| E-14 | low to medium | page | Usable on a phone and with a keyboard | Long file names made the page 206 px too wide at 360 px; the focus was lost after each action; grey badges 4.36:1 | fixed (browser walk: a narrow window in every step) |
| E-15 | low | documents, page | Statements are true | The kind of a failure was not shown; several sentences did not match | fixed (browser walk: a corrected test is the one that is shown, also after a point was changed) |

## F: the correction after the first comparison

After the first comparison the handling of failing tests from the task was changed (commit `0105963`, [CODING_EVALUATION.md](CODING_EVALUATION.md#first-comparison-rc6-was-not-better)). A sixth context, which had not
seen the reasoning behind it, read only this change and tried to break it, with scripts and complete runs. It found 19 faults, 3 of them critical. All but two were reproduced. Several, among them two of the critical ones, had one cause: **a confirmation was meant
for one assertion, but it was stored for the whole test.** That part was therefore written anew, not patched. flow is `tests/integration/test_rc6_flow.py`, parts is `tests/unit/test_rc6_parts.py`.

| ID | Severity | Component | Expected | Observed | Status |
|---|---|---|---|---|---|
| F-1 | critical | `author`, `evidence` | A corrected value says something about its own line only | After one corrected value, every test of the file counted as confirmed. The program was then bent to a wrong second line, and the run ended "verified, 4 of 4" | fixed (flow: `a_corrected_value_says_nothing_about_the_next_line`) |
| F-2 | critical | `engine` | Whoever gets further is not taken back | A right correction was taken back because the same test then failed at its next, wrong line. The run ended with the wrong program | fixed (flow: `a_right_correction_is_not_taken_back_because_of_the_next_line`) |
| F-3 | critical | `evidence.table` | A requirement whose failing test was left out is not verified | Another test of the same requirement passed, so the result said "verified" without a word about the one that was left out | fixed (flow: `a_point_whose_test_was_left_out_is_not_verified_by_its_other_test`) |
| F-4 | high | `arbiter`, `briefing` | What is called blind is blind | The expected value was visible in `assertEqual`, in helper functions, variables, constants, rows of loops, names of tests and cases, and in the head of the file | fixed (parts: `an_expectation_is_hidden_wherever_it_stands`, `the_data_of_the_failing_case_is_shown_without_what_should_come_out`, `nothing_is_asked_if_the_expectation_cannot_be_hidden`) |
| F-5 | high | `arbiter.decide` | A right answer about an error counts | "NotFoundError" was read as "no error"; subclasses and an error of another type counted against the test | fixed (parts: `answers_about_errors_and_about_true_or_false`; flow: `another_error_than_the_expected_one_is_asked_about_like_none`) |
| F-6 | high | `arbiter.answers` | An answer that cannot be read says nothing about the test | An answer written as a row of a table was read as empty, and the right test was to be left out | fixed (parts: `answers_are_read_line_by_line`; flow: `an_answer_in_a_table_confirms_a_test`) |
| F-7 | high | `arbiter.decide` | Spaces, "is" and "==" inside of a text belong to it | They were collapsed or taken for the comparison, so a wrong test was confirmed | fixed (parts: `the_application_compares_the_answer_itself`) |
| F-8 | high | `arbiter.corrected` | A corrected value makes the test pass and changes nothing else | `is None` became `is 'Tea'`, which never holds; a value that several cases share was changed for one | fixed (parts: `a_corrected_value_replaces_only_the_expectation`, `a_loop_gives_a_question_for_each_pass_that_can_have_failed`) |
| F-9 | high | `author.arbitrate` | Only confirmed tests steer a correction | Of several failing cases only the first was asked about; a test that could not be asked about was passed on without a word | fixed (flow: `every_failing_case_of_a_test_is_worked_out`, `what_nobody_could_confirm_is_named_in_the_correction`) |
| F-10 | high | `engine`, `author` | No model doubts the test of a person or an example of the task | Four places did not check it, and "example" was decided by the name of the test, which a model can choose | fixed (flow: `a_claim_against_the_test_of_a_person_is_a_decision_for_them`, `a_literal_example_of_the_task_is_only_doubted_by_a_person`, `the_name_of_a_test_does_not_make_it_an_example`, `a_test_that_a_person_edited_is_not_doubted_before_the_change`) |
| F-11 | high | `author` | An interruption asks again | Between the note and the question it turned a rejected test into a confirmed one | fixed (flow: `an_interruption_before_the_question_is_stored_does_not_confirm_a_test`) |
| F-12 | low | `author` | The question to the person is true | "Nothing else fails" also while an example of the task fails; "after a correction" without one; "the program has to change" at the limit, where the run stops | fixed (flow: `no_test_is_left_out_while_an_example_of_the_task_fails`, `the_question_says_what_keeping_a_test_means_at_the_limit`) |
| F-13 | low | `evidence` | Whoever keeps a test is not asked about it again | Asked again after the next correction | fixed (flow: `a_kept_test_is_not_asked_about_again`) |
| F-14 | low | `service` | The reason for keeping a test reaches the author of the change | Before the change it was stored for the author of the tests only | fixed (flow: `a_test_that_a_person_keeps_before_the_change_comes_with_their_reason`) |
| F-15 | low | `protocol.refusal`, `arbiter` | Only a refusal is a refusal; `assert f(x)` asks for truth | "The discount cannot exceed 100" counted as a refusal; an object that was found counted as not `True` | fixed (parts: `an_answer_that_only_says_that_it_cannot_be_done`) |
| F-16 | low | `states` | The history holds no words of a model | One event did | fixed (read) |

Not corrected, but written down: a proposal with several tests can only be accepted or refused as a whole ([KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md)). In the table F-12 and F-15 each stand for two findings. Found while the scenarios of
the reviewer were repeated, and also corrected: a test that was left out, or whose value was corrected, counted as "missing" if one of its cases had passed before the change (flow:
`a_left_out_test_is_not_missed_because_one_of_its_cases_passed_before`, `a_corrected_value_in_the_name_of_a_case_is_not_missed`, `a_project_without_any_test_left_is_not_corrected`).

### Second look at the new version

The same context then read the new version (commit `af45c1e`) and repeated its scenarios. The 19 faults were gone. It found 13 further ones in ordinary situations, 3 of them critical; all are corrected.

| ID | Severity | Component | Expected | Observed | Status |
|---|---|---|---|---|---|
| F-17 | critical | `arbiter` | An answer about one pass of a loop holds for that pass | If the output does not say which pass failed, all shared one mark: one right answer confirmed the wrong pass as well | fixed: one question for each pass (parts: `a_loop_gives_a_question_for_each_pass_that_can_have_failed`; flow: `each_pass_of_a_loop_has_to_be_confirmed`, `a_right_loop_is_confirmed_and_the_correction_stays`) |
| F-18 | critical | `author` | Only a blind answer confirms a value that can be hidden | After an answer that could not be read, the old question "is this test right?" confirmed a wrong test | fixed: asked blind once more, then it stays open (flow: `an_answer_that_cannot_be_read_is_asked_for_once_more_and_never_replaced_by_a_guess`, `a_second_answer_that_can_be_read_counts`) |
| F-19 | critical | `engine` | If a person says that their test is wrong, something happens | The question was free text; "yes, it is wrong" changed nothing | fixed: a decision with two buttons, asked once (flow: `a_claim_against_the_test_of_a_person_is_a_decision_for_them`) |
| F-20 | high | `engine`, `evidence` | Whoever corrects the program knows that a test is not confirmed | It was only said if another test was confirmed. A program that was bent to an unconfirmed test counted as verified | fixed: always said, and the requirement is at most "please look at it" (flow: the test of F-18, `a_program_that_is_bent_to_a_doubtful_case_is_not_verified`) |
| F-21 | high | `author` | A comparison without hiding holds for the line at which the test failed | It confirmed all lines of a test that uses a helper function | fixed (flow: `a_comparison_of_the_whole_test_holds_for_the_line_at_which_it_failed`) |
| F-22 | high | `engine` | No case stands for another | Of more than four failing cases the rest counted as confirmed | fixed: up to twelve are asked about, the others stay open (flow: `no_case_stands_for_the_others`) |
| F-23 | high | `arbiter` | A right answer counts, however it is written | "WHAT = '180.0'", "The value is ...", "200 - 20 = 180" counted against a right test or could not be read | fixed (parts: `the_application_compares_the_answer_itself`; flow: `a_calculation_as_an_answer_is_read`) |
| F-24 | high | `author` | A fault that is confirmed is corrected | A test with one confirmed and one doubtful case was left out as a whole, and the confirmed fault stayed in the program | fixed: the program first, then the question (flow: `a_confirmed_case_is_corrected_before_a_person_is_asked_about_the_other`) |
| F-25 | high | `author` | A test that its author takes out is named | The requirement stayed "verified" by its other test | fixed (flow: `a_test_that_its_author_takes_out_is_named_in_the_result`) |
| F-26 | low | `arbiter` | A question that shows a value is not called blind | `assert abs(x - 181) < 0.01` showed the 181 | fixed: asked for the value; otherwise not called blind (parts: `only_what_shows_no_value_is_called_blind`) |
| F-27 | low | `arbiter` | A corrected value changes one case | A constant that several cases use was offered for a change | fixed (parts: `a_corrected_value_replaces_only_the_expectation`) |
| F-28 | low | `arbiter` | 180 without quotation marks decides nothing between 180 and '180' | It counted against the test | fixed (parts: `the_application_compares_the_answer_itself`) |
| F-29 | low | `evidence` | A test that a person keeps is compared with the state before | After a refused correction it was no longer missed if it broke | fixed (flow: `a_test_whose_correction_was_refused_is_still_missed_if_it_breaks`) |

## Also corrected on the way

Found while the corrections were tested, with a real model (Qwen3-Coder 30B) or in the browser:

* A model that repeats itself without end is stopped after three equal passages, and the complete tests or the complete change before the loop are used
  (review_state: `an_endless_answer_is_ended_early`, `the_complete_tests_of_an_endless_answer_are_used`).
* "The result is `190` and must be `180`": the wrong value of a report is no longer expected (review_evidence: `the_wrong_value_of_a_report_is_not_expected`).
* A point whose tests leave out something that it names is no longer "verified" but "please look at it". On the development tasks, whose tests are complete, this
  happens for 4 of 67 points.

## Not corrected

* A point that says what has to stay, without naming a function, gets no warning if no test was written for it. It ends as "please look at it", never as verified.
* Sentences that are read as an explanation do not lower the level. They are listed on the page and, since the review, in the report.
* The limits of the approach (a wrong test that a person approves, Python only) are in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
