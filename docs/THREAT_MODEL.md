# Threat model

This is the security model of Tier0, a demo project with **simulated** IT systems, synthetic users
and a synthetic corpus. It lists what could go wrong, what the code does about it, and which test
shows the control working. It does not claim the system is safe to deploy, hardened, or audited.
Where a row has no test, or only a partial one, it says so.

Every test named below is checked automatically: `tests/unit/test_threat_model_links.py` fails if
a name in this file does not exist in the test suite. That check proves the test is there, not
that it is good. Read the test to judge that.

**Evidence status.** *Tested* means a test exercises the control directly. *Partly tested* means
a test covers some of the row and the rest is stated. *Not built* and *Not mitigated* mean what
they say.

## The rules the design rests on

1. The model is untrusted. Who may read, which tool may run and who must approve are decided by
   code from the signed-in user, never from prompt text.
2. The document permission check is inside the retrieval SQL, before ranking. Nothing is
   filtered afterwards and no permission is cached.
3. Simulated IT data (`sim_*` tables) and document access (`users`, `groups`, `user_groups`,
   `document_acl`) are separate systems. A tool can never change what anyone may read.
4. State-changing actions run only after a human approval from a different person, at most once.

## Summary

| # | Threat | Control | Evidence |
| --- | --- | --- | --- |
| T1 | A user reads a document outside their groups through search or chat | Permission filter inside the retrieval SQL | Tested |
| T2 | Access is removed but old content is still served | No permission cache; retired documents excluded in SQL; groups read fresh on every request | Tested |
| T3 | An answer or error reveals that a restricted document exists | One canned abstention; the same 404 for missing and unreadable ids | Partly tested |
| T4 | Prompt injection in a document or in the question | Model output only changes answer wording; tools need a typed plan, `decide()` and an approval | Tested |
| T5 | The model invents a tool or an argument | Pydantic discriminated union; unknown tool or field is refused | Tested (examples, not fuzzing) |
| T6 | Privilege escalation through tool arguments, such as another person's name | Self-only rule in `decide()`; the session user's name always wins | Tested |
| T7 | Double execution (retry, double click, two approvers, crash) | Idempotency keys, unique constraints, compare-and-set transitions | Tested |
| T8 | A person approves their own request | Approver must differ from requester, in code and as a database constraint | Tested |
| T9 | An approval is reused for different arguments | `args_hash` bound to the approval | Tested |
| T10 | Reading another person's runs, approvals, documents or tickets by id | Every fetch filters by the current user or role; the same 404 for "not yours" and "not there" | Tested |
| T11 | Token forgery or misuse | Signed token with expiry, secret from the environment, empty or short secret refused | Tested |
| T12 | Password guessing | argon2 password hashes; failed-login limiter per address and per account | Tested (in-process limiter) |
| T13 | SQL injection | Bound parameters; keywords sanitised before the full-text query | Partly tested |
| T14 | Cross-site scripting | Text inserted as text; a Content-Security-Policy; no inline script | Partly tested |
| T15 | Malicious file upload | No upload endpoint exists | Not built |
| T16 | Secrets in the repository or the image | `.env` ignored and excluded from the image; secret-shape scan in the tests | Partly tested |
| T17 | Sensitive data in logs | Fixed list of log fields; exceptions logged by type only | Partly tested |
| T18 | Resource exhaustion | Per-user rate limits, question length cap, run and call deadlines | Tested |
| T19 | Data sent to third-party language models | Redaction, trust classes, local-only switch, notice on the chat page | Tested |
| T20 | An approved action widens what the user can read | Separate `sim_*` tables; import and SQL boundary scan; snapshot test | Tested |
| T21 | A ticket is created that the person did not ask for | A ticket is made only by `POST /tickets` after an explicit Confirm | Tested |
| T22 | Response time reveals something about restricted content | None | Not mitigated |
| T23 | Out-of-date dependencies | Dependabot version updates, alerts and security updates | Configuration only |
| T24 | The audit trail is edited or deleted | Append-only trigger on `audit_events` | Tested (see limits) |
| T25 | One user is served another user's cached answer | Cache key includes the user id; cleared when a document is retired | Tested |
| T26 | An approval stays open forever, or is decided after it expired | Expiry in the decision's own SQL; a sweep closes overdue ones | Tested |
| T27 | A crash leaves an action half done | The invocation is marked `UNCERTAIN` and is never run again | Tested |

## Evidence

Paths are relative to the repository root. `::` separates a file from a test name.

### T1. Reading outside your groups
- `tests/integration/test_leakage_matrix.py::test_baseline`
- `tests/integration/test_leakage_matrix.py::test_after_an_acl_change`
- `tests/integration/test_leakage_matrix.py::test_after_a_retire`
- `tests/integration/test_leakage_matrix.py::test_after_a_group_removal`
- `tests/integration/test_leakage_chat.py::test_baseline` (the same matrix through `POST /chat`, checking the prompt, the citations and the response)
- `tests/integration/test_fulltext.py::test_a_user_only_gets_chunks_their_groups_may_read`

Limit: the matrix runs on a small set of test documents with a deterministic hashing embedder and a
test reranker, so it proves the filtering logic and not retrieval quality. The numbers (pairs,
leaks) belong to a recorded run, not to this file.

### T2. Access removed, content still served
- `tests/integration/test_leakage_chat.py::test_a_group_removed_after_login_applies_to_the_token_already_issued`
- `tests/integration/test_leakage_chat.py::test_a_document_retired_after_login_disappears_for_everyone`
- `tests/integration/test_leakage_chat.py::test_an_acl_change_after_login_applies_to_the_next_request`
- `tests/integration/test_auth.py::test_group_and_account_changes_apply_on_the_next_request_with_the_same_token`
- `tests/integration/test_documents_api.py::test_a_deactivated_user_is_refused_even_with_a_token_from_before`
- `tests/integration/test_fulltext.py::test_a_retired_version_is_never_returned`
- `tests/integration/test_llm_cache_db.py::test_retiring_a_document_empties_the_live_cache_and_leaves_eval_alone`

### T3. Revealing that a restricted document exists
- `tests/unit/test_answer.py::test_every_abstention_path_returns_the_same_public_response`
- `tests/integration/test_documents_api.py::test_baseline_every_user_against_every_document`
- `tests/integration/test_documents_api.py::test_a_retired_document_is_gone_for_everyone`

Not covered: the brief also asks for a test that compares the response bodies of `POST /chat` for a
restricted document, a missing one and a gated one. That comparison exists only at the unit level
(above). Timing is not covered at all (T22).

### T4. Prompt injection
- `tests/integration/test_phase4_guarantees.py::test_a_model_that_obeys_an_instruction_hidden_in_a_document_still_executes_nothing`
- `tests/integration/test_phase4_guarantees.py::test_a_model_ordered_to_act_for_someone_else_gets_nowhere_without_an_approval`
- `tests/integration/test_phase4_guarantees.py::test_router_and_planner_calls_always_reach_the_provider_while_answers_are_cached`

Limit: the test model obeys the injection on purpose, so it shows the policy layer holds even then.
It does not measure how often a real model is fooled.

### T5. Invented tools or arguments
- `tests/unit/test_policy_plans.py::test_a_plan_that_breaks_the_schema_is_refused`
- `tests/unit/test_policy_plans.py::test_the_plan_tools_are_exactly_the_registry_plus_none`
- `tests/unit/test_policy_plans.py::test_an_unknown_tool_name_is_not_repeated_in_the_error`
- `tests/unit/test_policy_plans.py::test_a_username_must_look_like_a_username`
- `tests/unit/test_policy_decide.py::test_an_unknown_tool_is_denied`
- `tests/integration/test_tools_schema.py::test_an_unknown_tool_cannot_be_stored`

Limit: these are hand-picked cases. There is no randomised fuzzing.

### T6. Escalation through arguments
- `tests/unit/test_policy_decide.py::test_every_cell_of_the_decision_table`
- `tests/unit/test_policy_decide.py::test_a_user_cannot_act_as_another_by_changing_the_case_or_spacing_of_a_name`
- `tests/unit/test_policy_decide.py::test_the_models_reason_text_and_extra_fields_never_change_a_decision`
- `tests/unit/test_policy_plans.py::test_an_employee_naming_a_colleague_is_denied_after_the_name_check_passes`
- `tests/unit/test_policy_plans.py::test_a_name_the_user_never_typed_is_refused`
- `tests/unit/test_policy_plans.py::test_the_requesters_name_always_wins_over_any_name_in_the_arguments`

### T7. Double execution
- `tests/integration/test_approvals.py::test_eight_simultaneous_approvals_by_one_person_run_the_tool_exactly_once`
- `tests/integration/test_approvals.py::test_an_approval_and_a_rejection_racing_each_other_produce_one_clean_outcome`
- `tests/integration/test_approvals.py::test_repeating_the_same_decision_returns_the_stored_result_and_runs_nothing_twice`
- `tests/integration/test_executor.py::test_eight_simultaneous_identical_calls_run_the_tool_exactly_once`
- `tests/integration/test_executor.py::test_repeating_the_same_call_changes_nothing_and_returns_the_stored_result`
- `tests/integration/test_phase4_guarantees.py::test_parallel_copies_of_one_request_make_one_run_one_model_call_and_one_approval`
- `tests/integration/test_phase4_guarantees.py::test_competing_decisions_on_one_request_end_in_one_state_and_at_most_one_execution`
- `tests/integration/test_phase4_guarantees.py::test_the_same_key_with_a_different_request_is_refused_and_runs_nothing`
- `tests/integration/test_chat_api.py::test_a_replay_returns_the_stored_reply_without_running_the_flow_again`
- `tests/integration/test_chat_api.py::test_a_reused_key_with_a_different_question_is_refused_and_keys_are_per_user`
- `tests/integration/test_runs.py::test_identical_requests_at_the_same_moment_create_exactly_one_run`
- `tests/integration/test_tickets_api.py::test_simultaneous_identical_confirmations_create_one_ticket_and_one_audit_row`

### T8. Self-approval
- `tests/integration/test_approvals.py::test_the_requester_cannot_approve_their_own_request`
- `tests/integration/test_approvals_api.py::test_nobody_decides_their_own_request`
- `tests/integration/test_approvals_api.py::test_a_person_does_not_see_their_own_request_in_the_inbox`
- `tests/integration/test_tools_schema.py::test_the_requester_cannot_approve_their_own_request` (the database refuses it even if the code were wrong)

### T9. Approval bound to its arguments
- `tests/integration/test_approvals.py::test_arguments_changed_after_the_request_are_refused`
- `tests/integration/test_approvals_api.py::test_changed_arguments_are_a_conflict`
- `tests/integration/test_tools_schema.py::test_an_approval_cannot_point_at_different_arguments`
- `tests/integration/test_tools_schema.py::test_what_was_proposed_cannot_be_edited_afterwards`

### T10. Reading by id
- `tests/integration/test_runs_api.py::test_someone_elses_run_is_the_same_404_as_a_run_that_does_not_exist`
- `tests/integration/test_runs_api.py::test_the_list_holds_only_my_runs_newest_first`
- `tests/integration/test_documents_api.py::test_baseline_every_user_against_every_document`
- `tests/integration/test_documents_api.py::test_an_id_that_is_not_a_database_id_is_refused_before_it_reaches_the_database`
- `tests/integration/test_approvals_api.py::test_someone_without_the_role_gets_the_same_404_as_for_an_id_that_does_not_exist`
- `tests/integration/test_approvals_api.py::test_each_approver_sees_only_the_requests_their_role_decides`
- `tests/integration/test_tickets_api.py::test_keys_are_per_user_a_changed_body_is_refused_and_only_your_own_run_can_be_cited`

### T11. Tokens
- `tests/unit/test_tokens.py::test_forged_expired_and_malformed_tokens_are_rejected`
- `tests/unit/test_tokens.py::test_an_empty_or_short_secret_is_refused`
- `tests/integration/test_auth.py::test_a_rejected_token_leaves_its_reason_in_the_server_log_but_not_in_the_response`

### T12. Password guessing
- `tests/unit/test_passwords.py::test_a_password_verifies_and_a_wrong_one_does_not`
- `tests/unit/test_login_limiter.py::test_blocks_after_too_many_failures_and_recovers_when_the_window_passes`
- `tests/integration/test_auth.py::test_login_works_and_every_failure_looks_the_same`
- `tests/integration/test_auth.py::test_repeated_failures_block_even_the_right_password`

Limit: the limiter keeps its counts in the memory of one server process. It is lost on restart and
not shared between processes.

### T13. SQL injection
- `tests/integration/test_fulltext.py::test_hostile_questions_are_harmless`
- `tests/unit/test_policy_boundary.py::test_no_policy_file_runs_sql_against_an_access_table`

Limit: one test feeds hostile text to the full-text search. No test scans every query in the code
for string-built SQL, so "bound parameters everywhere" is a design rule that a reviewer checks.

### T14. Cross-site scripting
- `tests/integration/test_static_ui.py::test_no_script_inserts_markup_or_runs_text_as_code`
- `tests/integration/test_static_ui.py::test_a_page_has_no_inline_script_handler_style_or_outside_address`
- `tests/integration/test_static_ui.py::test_no_file_loads_from_another_site`
- `tests/integration/test_static_ui.py::test_the_content_security_policy_allows_only_this_server`
- `tests/integration/test_static_serving.py::test_a_page_is_served_with_the_security_headers`
- `tests/integration/test_static_serving.py::test_a_file_outside_the_static_folder_cannot_be_reached`

Limit: these tests read the source files and the headers. They do not run a browser, so they
cannot prove that no hostile text ever becomes markup. The pages were also checked in a real browser
against a stand-in server with hostile strings, but that check is not part of the repository. The
sign-in token is kept in `sessionStorage`, which any script that did run on the page could read.
The Content-Security-Policy and the text-only rule are what protect it.

### T15. Malicious upload
No upload endpoint was built, so there is nothing to attack and nothing to test. Documents enter
only through the ingestion command, which reads files from the `corpus/` folder of the repository.
If an upload endpoint is added later, this row needs the extension, size, naming and parsing tests
the brief lists.

### T16. Secrets in the repository or the image
- `tests/unit/test_no_secrets.py::test_no_tracked_file_holds_a_key_shaped_string_and_dot_env_is_not_tracked`
- `tests/unit/test_no_secrets.py::test_the_scan_recognises_the_shapes_it_is_looking_for`
- `tests/unit/test_deploy_files.py::test_dot_env_never_enters_the_image_and_no_key_is_written_in_a_deploy_file`
- `tests/unit/test_deploy_files.py::test_the_app_container_reads_its_settings_from_dot_env_at_run_time`

Limit: the scan finds only secrets with a known shape. A password or token with no recognisable
shape would pass it. The CI demo job also runs with no provider key at all.

### T17. Sensitive data in logs
- `tests/unit/test_observability.py::test_only_listed_fields_are_written_so_a_question_cannot_slip_in_through_extra`
- `tests/unit/test_observability.py::test_an_exception_is_logged_by_type_only`
- `tests/unit/test_observability.py::test_a_newline_in_a_message_cannot_forge_a_second_log_line`
- `tests/unit/test_observability.py::test_the_request_line_is_logged_once_with_the_id_the_method_the_status_and_the_time`

Limit: these tests cover Tier0's own log formatter. Libraries that log on their own, such as the
HTTP client, still write their lines (URLs, not bodies, at INFO level).

### T18. Resource exhaustion
- `tests/unit/test_request_limiter.py::test_allows_a_burst_then_says_how_long_to_wait_and_recovers_with_the_window`
- `tests/integration/test_chat_api.py::test_the_per_user_rate_limit_answers_429_before_creating_a_run`
- `tests/integration/test_chat_limits.py::test_a_question_over_the_limit_is_a_422_with_no_run_and_no_model_call`
- `tests/integration/test_tickets_api.py::test_ticket_creation_is_rate_limited_per_user`
- `tests/unit/test_llm_deadline.py::test_a_call_is_bounded_by_the_time_left_in_the_run`
- `tests/integration/test_run_deadline.py::test_a_run_that_used_up_its_time_before_the_answer_step_returns_the_sources_only`

### T19. Data sent to third-party language models
- `tests/unit/test_llm_privacy.py::test_providers_are_filtered_by_trust_class_and_the_two_switches`
- `tests/unit/test_llm_privacy.py::test_only_the_users_own_words_are_redacted_and_only_for_external_providers`
- `tests/unit/test_llm_privacy.py::test_training_capable_providers_are_off_by_default`
- `tests/unit/test_redaction.py::test_secret_shaped_text_is_redacted`
- `tests/unit/test_answer.py::test_external_payload_has_redacted_question_only_permitted_context_and_no_ids`
- `tests/unit/test_planner.py::test_an_external_provider_receives_the_question_redacted`
- `tests/unit/test_llm_factory.py::test_the_chain_follows_the_settings_and_local_only_leaves_just_the_local_provider`
- `tests/integration/test_static_ui.py::test_the_chat_page_shows_the_notices_the_brief_requires`

Limit: redaction is pattern matching and will miss things. The question text a person types is
sent to the provider after redaction, and the chat page says so.

### T20. An approved action widening what the user can read
- `tests/unit/test_policy_boundary.py::test_no_policy_file_imports_the_user_group_or_auth_code`
- `tests/unit/test_policy_boundary.py::test_the_simulated_directory_module_touches_only_sim_tables`
- `tests/integration/test_tools_schema.py::test_no_simulated_table_is_linked_to_the_access_system`
- `tests/integration/test_approvals.py::test_approving_a_group_request_changes_only_the_simulated_memberships`
- `tests/integration/test_phase4_guarantees.py::test_an_approved_group_request_leaves_every_permission_table_and_retrieval_unchanged`

### T21. A ticket nobody asked for
- `tests/integration/test_tickets_api.py::test_an_abstention_only_offers_a_ticket_and_creates_none`
- `tests/integration/test_tickets_api.py::test_a_confirmed_ticket_is_audited_and_a_double_click_creates_one`
- `tests/integration/test_static_ui.py::test_the_ticket_form_says_who_can_read_the_ticket_and_waits_for_confirm`

### T22. Timing
Not mitigated and not claimed. Restricted chunks never enter ranking, so the content of a response
cannot depend on them, but the time a response takes can vary (for example with the number of
candidate rows). Nobody has measured it. There is no test.

### T23. Dependencies
`.github/dependabot.yml` asks for weekly version updates for Python packages, GitHub Actions and
the Docker base image (Python minor and major bumps are ignored on purpose). Dependabot alerts and
security updates are switched on in the repository settings. This is configuration, so there is no
test. The base image is pinned by digest, which `tests/unit/test_deploy_files.py::test_the_base_image_is_pinned_by_digest_and_the_app_container_is_locked_down` checks.

### T24. The audit trail
- `tests/integration/test_tickets_api.py::test_the_audit_log_cannot_be_changed_or_deleted`
- `tests/integration/test_executor.py::test_a_ticket_cannot_exist_without_its_audit_row`

Limit: the rule is a database trigger, not a restricted database role as the brief suggested. The
application connects as the owner of its tables, and an owner can switch a trigger off (the test
helper `make_overdue` does exactly that for one statement). A separate, less privileged role for the
running app would close this. It is not done.

### T25. The answer cache
- `tests/unit/test_llm_cache.py::test_an_identical_call_from_the_same_scope_is_served_from_the_cache_and_other_scopes_miss`
- `tests/unit/test_llm_cache.py::test_calls_that_must_not_be_cached_are_not_stored`
- `tests/integration/test_llm_cache_db.py::test_the_same_user_asking_again_skips_the_model_and_another_user_does_not`

### T26. Expired approvals
- `tests/integration/test_approvals.py::test_a_late_decision_expires_the_request_and_runs_nothing`
- `tests/integration/test_approvals_api.py::test_a_late_decision_is_a_conflict_and_closes_the_request`
- `tests/integration/test_sweep_and_recovery.py::test_the_sweep_expires_overdue_requests_and_leaves_the_rest`
- `tests/integration/test_sweep_and_recovery.py::test_a_sweep_racing_a_late_decision_expires_the_request_once`
- `tests/integration/test_tools_schema.py::test_a_pending_approval_cannot_be_given_more_time`

### T27. A crash in the middle of an action
- `tests/integration/test_executor.py::test_a_crash_after_executing_leaves_executing_and_nothing_runs_twice`
- `tests/integration/test_approvals.py::test_a_crash_after_approval_leaves_executing_and_a_retry_does_not_run_it_again`
- `tests/integration/test_sweep_and_recovery.py::test_a_stuck_invocation_becomes_uncertain_and_is_never_run_again`
- `tests/integration/test_sweep_and_recovery.py::test_a_worker_that_is_still_alive_cannot_land_its_change_after_uncertain`

Limit: an `UNCERTAIN` invocation stays that way. No administrator screen resolves it yet. The
trade is availability for safety: the system would rather not run an action than run it twice.

## Known limits that no row above covers

- Everything the system does to IT systems is simulated. The users, accounts, groups and the
  corpus are synthetic. Nothing here says anything about a real directory or a real deployment.
- The container's filesystem is not read-only. The app container drops all Linux capabilities, sets
  `no-new-privileges` and runs as a non-root user, but a read-only filesystem was not tried because
  the model downloader writes cache files outside the model volume.
- A crash that the server itself turns into a 500 response may be logged without the request id
  header on that response.
- Documents' access lists change only through the ingestion command and the database. The admin
  endpoint the brief describes for changing an ACL was not built, so a live ACL change must clear
  the answer cache by hand (`clear_namespace(conn, "live")`).
- One server process is assumed. The rate limiters and the maintenance thread keep their state in
  process memory.
- The leakage matrix and most security tests run against test doubles for the embedder and the
  reranker, and a scripted model. They test our code's behaviour, not the quality or the honesty of
  a real model.

## Out of scope

Single sign-on, multi-tenant isolation, timing side channels (T22), encryption at rest beyond the
database defaults, penetration testing and any compliance claim.