from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

from postlatch.learning_store import DiscoveryEvidenceRecord, DiscoverySuggestionRecord
from postlatch.routing_actions import RuleAction
from postlatch.routing_models import (
    LearningMode,
    MatcherOrigin,
    RoutingPlan,
    RoutingRule,
    RuleMatcher,
    RuleSet,
    RuleType,
)
from postlatch.rules import RuleMatch
from postlatch.terminal.actions import action_for_key
from postlatch.terminal.app import TerminalRuntime
from postlatch.terminal.components.confirm import confirm_fragments
from postlatch.terminal.components.rules_view import rules_detail_rows
from postlatch.terminal.effects import EffectEvent
from postlatch.terminal.events import (
    RuleDiscoveryReviewOutcome,
    RuleDiscoveryReviewRequest,
    RuleDiscoverySuggestionsOutcome,
    RuleDiscoverySuggestionsRequest,
    RuleLearningOutcome,
    RuleLearningRequest,
    RuleMigrationApplyRequest,
    RuleMutationOutcome,
    RuleMutationRequest,
    RuleSuggestionCountsOutcome,
    RuleTestOutcome,
    RuleTestRequest,
)
from postlatch.terminal.jobs import JobState
from postlatch.terminal.reducer import reduce, reduce_event
from postlatch.terminal.state import (
    ConfirmOverlay,
    EditorOverlay,
    MailPanel,
    MenuOverlay,
    MessageRef,
    UiMode,
    WorkbenchState,
    Workspace,
)


def _rule(rule_id: str = "primary", *, matchers: tuple[RuleMatcher, ...] = ()) -> RoutingRule:
    return RoutingRule(
        id=rule_id,
        enabled=True,
        type=RuleType.SEMANTIC,
        action=RuleAction.KEEP,
        definition="Classify this message.",
        matchers=matchers,
    )


def _mail_state(*, rules: RuleSet | None = None) -> WorkbenchState:
    ref = MessageRef("account-hash", "INBOX", 42, 17)
    detail = SimpleNamespace(
        folder=ref.folder,
        uidvalidity=ref.uidvalidity,
        item=SimpleNamespace(uid=ref.uid, message=object()),
    )
    return WorkbenchState(
        workspace=Workspace.MAIL,
        mail_panel=MailPanel.DETAIL,
        opened_message=ref,
        opened_detail=detail,
        routing_rules=rules or RuleSet((_rule(),)),
        rule_service_available=True,
    )


def _rules_state(*, rules: RuleSet | None = None, view: str = "list") -> WorkbenchState:
    return WorkbenchState(
        workspace=Workspace.RULES,
        routing_rules=rules or RuleSet((_rule(),)),
        rule_service_available=True,
        rules_view=view,
    )


def _discovery_suggestion(proposal_id: str = "proposal-a") -> DiscoverySuggestionRecord:
    return DiscoverySuggestionRecord(
        proposal_id=proposal_id,
        account_key="account-hash",
        rule_id="primary",
        target_action="keep",
        source="discovery",
        classification_fingerprint="classification-fingerprint",
        candidate_fingerprint="candidate-fingerprint",
        candidate={"from_address": "alice@example.org"},
        support_count=3,
        sample_match_count=4,
        candidate_confidence=0.93,
        safe_probability=0.96,
        exclusive_probability=0.91,
        status="review",
        model="model-v1",
        request_id="request-1",
        created_at="2026-01-01T00:00:00Z",
        last_seen_at="2026-01-01T00:00:00Z",
        evidence=(
            DiscoveryEvidenceRecord("INBOX", 42, 17, "primary", 0.94, "alice@example.org", "Quarterly update"),
            DiscoveryEvidenceRecord("INBOX", 42, 18, "primary", 0.92, "alice@example.org", "Monthly update"),
        ),
    )


class _RulesReceiver:
    def __init__(self) -> None:
        self.rules = None

    def set_rules(self, rules: RuleSet) -> None:
        self.rules = rules


def _suggestion_detail_state(suggestion: DiscoverySuggestionRecord) -> WorkbenchState:
    queue = replace(
        _rules_state(),
        rules_view="suggestions",
        discovery_suggestions=(suggestion,),
        discovery_suggestion_rule_filter=suggestion.rule_id,
    )
    return reduce(queue, "rules.suggestion.select").state


def test_discovery_suggestion_queue_loads_rule_scoped_records_and_renders_details() -> None:
    state = _rules_state()
    assert action_for_key("s", state).id == "rules.discovery-suggestions-for-rule"
    started = reduce(state, "rules.discovery-suggestions-for-rule")
    request = started.effects[0].payload
    assert isinstance(request, RuleDiscoverySuggestionsRequest)
    assert request.rule_id == "primary"

    suggestion = _discovery_suggestion()
    event = EffectEvent(
        "rules.discovery.suggestions",
        request,
        started.effects[0].token,
        RuleDiscoverySuggestionsOutcome("primary", (suggestion,)),
    )
    loaded = reduce_event(started.state, event)

    assert loaded.state.rules_view == "suggestions"
    assert loaded.state.discovery_suggestions == (suggestion,)
    queue = "".join(text for _style, text in rules_detail_rows(loaded.state, width=100))
    assert "1 pending" in queue and "primary" in queue
    assert "alice@example.org" in queue
    assert "Matcher suggestions" in queue and "discovery" in queue

    detail_state = reduce(loaded.state, "rules.suggestion.select").state
    detail = "".join(text for _style, text in rules_detail_rows(detail_state, width=120))
    assert "Proposal ID: proposal-a" in detail
    assert "Source: discovery" in detail
    assert "Support: 3 messages · 4 sample matches" in detail
    assert "Quarterly update" in detail
    assert "Monthly update" in detail


def test_discovery_suggestion_accept_and_reject_are_explicit_review_actions() -> None:
    suggestion = _discovery_suggestion()
    detail_state = _suggestion_detail_state(suggestion)
    accepted = reduce(detail_state, "rules.suggestion.accept")
    request = accepted.effects[0].payload
    assert isinstance(request, RuleDiscoveryReviewRequest)
    assert request.operation == "accept"
    matcher = RuleMatcher(
        "discovered-alice",
        True,
        MatcherOrigin.LEARNED,
        RuleMatch(from_address="alice@example.org"),
        "sha256:" + "a" * 64,
    )
    updated_rules = RuleSet((replace(_rule(), matchers=(matcher,)),))
    accepted_event = EffectEvent(
        "rules.discovery.accept",
        request,
        accepted.effects[0].token,
        RuleDiscoveryReviewOutcome("accept", suggestion.proposal_id, updated_rules, "Matcher accepted."),
    )
    completed_accept = reduce_event(accepted.state, accepted_event)
    assert completed_accept.state.routing_rules is updated_rules
    assert completed_accept.state.rules_generation == detail_state.rules_generation + 1
    assert completed_accept.state.discovery_suggestions == ()
    assert completed_accept.state.rules_view == "suggestions"
    assert completed_accept.state.routing_rules.rules[0].matchers[0].origin is MatcherOrigin.LEARNED
    assert completed_accept.effects[0].kind == "rules.suggestion-counts"

    rejected = reduce(detail_state, "rules.suggestion.reject")
    reject_request = rejected.effects[0].payload
    assert reject_request.operation == "reject"
    rejected_event = EffectEvent(
        "rules.discovery.reject",
        reject_request,
        rejected.effects[0].token,
        RuleDiscoveryReviewOutcome("reject", suggestion.proposal_id, None, "Suggestion rejected and suppressed."),
    )
    completed_reject = reduce_event(rejected.state, rejected_event)
    assert completed_reject.state.routing_rules is detail_state.routing_rules
    assert completed_reject.state.discovery_suggestions == ()
    assert completed_reject.state.status == "Suggestion rejected and suppressed."
    assert completed_reject.effects[0].kind == "rules.suggestion-counts"


def test_discovery_example_open_returns_to_the_selected_suggestion() -> None:
    suggestion = _discovery_suggestion()
    detail_state = replace(
        _suggestion_detail_state(suggestion),
        connection_status="CONNECTED",
        account_key="account-hash",
    )
    selected_example = reduce(detail_state, "rules.suggestion.example.next")
    assert action_for_key("l", detail_state).id == "rules.suggestion.example.next"
    assert action_for_key("h", detail_state).id == "rules.suggestion.example.previous"
    assert action_for_key("e", detail_state).id == "rules.suggestion.example.open"
    assert action_for_key("a", detail_state).id == "rules.suggestion.accept"
    assert action_for_key("x", detail_state).id == "rules.suggestion.reject"
    assert selected_example.state.discovery_example_index == 1

    opened = reduce(selected_example.state, "rules.suggestion.example.open")
    ref = opened.state.opened_message
    assert opened.effects[0].kind == "mail.get_message"
    assert ref == MessageRef("account-hash", "INBOX", 42, 18)
    detail = SimpleNamespace(folder="INBOX", uidvalidity=42, item=SimpleNamespace(uid=18, message=object()))
    loaded = reduce_event(
        opened.state,
        EffectEvent("mail.get_message", ref, opened.effects[0].token, detail),
    )
    returned = reduce(loaded.state, "global.close")
    assert returned.state.workspace is Workspace.RULES
    assert returned.state.rules_view == "suggestion-detail"
    assert returned.state.discovery_example_index == 1
    assert returned.state.opened_message is None
    assert returned.state.discovery_suggestion_return_state is None


def test_completed_discovery_job_jumps_to_pending_suggestion_queue() -> None:
    job = JobState(
        "discovery-job",
        SimpleNamespace(folders=("INBOX",), purpose="discover", apply=False),
        discovery_proposal_ids=("proposal-a",),
    )
    state = replace(_rules_state(), workspace=Workspace.JOBS, jobs=(job,), jobs_view="detail")
    assert action_for_key("S", state).id == "jobs.discovery-suggestions"

    jump = reduce(state, "jobs.discovery-suggestions")

    assert jump.state.workspace is Workspace.RULES
    assert jump.state.rules_view == "suggestions"
    assert jump.effects[0].kind == "rules.discovery.suggestions"
    assert jump.effects[0].payload.rule_id is None


def test_terminal_discovery_review_effect_reads_and_accepts_persisted_suggestions(tmp_path, monkeypatch) -> None:
    import hashlib
    import json

    from postlatch.learning_store import LearningStore
    from postlatch.routing_config import write_routing_rules
    from postlatch.routing_models import LearningMode
    from postlatch.routing_rule_service import RoutingRuleService
    from postlatch.terminal.effects import Effect

    target = replace(_rule(), learning=LearningMode.AUTO)
    rules = RuleSet((target,))
    rules_path = tmp_path / "rules.toml"
    write_routing_rules(rules, rules_path)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = LearningStore()
    candidate = RuleMatch(from_address="alice@example.org")
    fingerprint = (
        "sha256:"
        + hashlib.sha256(
            json.dumps(candidate.as_dict(), sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
    )
    suggestion = store.record_discovery_suggestion(
        account_key="default",
        rule_id=target.id,
        target_action=target.action.value,
        classification_fingerprint=target.classification_fingerprint(),
        candidate_fingerprint=fingerprint,
        candidate=candidate.as_dict(),
        support_count=3,
        sample_match_count=3,
        candidate_confidence=0.93,
        safe_probability=0.96,
        exclusive_probability=0.91,
        evidence=(
            {
                "source_folder": "INBOX",
                "uidvalidity": 42,
                "uid": 17,
                "jev_rule_id": target.id,
                "semantic_confidence": 0.94,
                "from_address": "alice@example.org",
                "subject": "Quarterly update",
            },
        ),
    )
    runtime = TerminalRuntime.__new__(TerminalRuntime)
    runtime.session = SimpleNamespace(
        routing_rule_service=RoutingRuleService(rules_path),
        settings=None,
        routing_rules=rules,
        analysis_service=None,
        action_service=None,
    )

    listed = runtime._execute_rules_effect(
        Effect("rules.discovery.suggestions", RuleDiscoverySuggestionsRequest("primary"))
    )
    assert isinstance(listed, RuleDiscoverySuggestionsOutcome)
    counts = runtime._execute_rules_effect(Effect("rules.suggestion-counts", None))
    assert counts == RuleSuggestionCountsOutcome((("primary", 1),))
    assert listed.suggestions[0].proposal_id == suggestion.proposal_id

    accepted = runtime._execute_rules_effect(
        Effect("rules.discovery.accept", RuleDiscoveryReviewRequest("accept", suggestion.proposal_id))
    )
    assert isinstance(accepted, RuleDiscoveryReviewOutcome)
    assert accepted.rules.rules[0].matchers[0].match == candidate
    assert accepted.rules.rules[0].matchers[0].origin is MatcherOrigin.LEARNED
    assert runtime.session.routing_rules is accepted.rules

    mode_change = runtime._execute_rules_effect(
        Effect(
            "rules.mutate",
            RuleMutationRequest(
                "rule.learning",
                target.id,
                replacement=replace(accepted.rules.rules[0], learning=LearningMode.REVIEW),
            ),
        )
    )
    assert mode_change.rules.rules[0].learning is LearningMode.REVIEW
    assert runtime.session.routing_rules is mode_change.rules


def test_saved_rules_are_synchronized_with_live_mail_services() -> None:
    rules = RuleSet((_rule(),))
    analysis = _RulesReceiver()
    actions = _RulesReceiver()
    runtime = TerminalRuntime.__new__(TerminalRuntime)
    runtime.session = SimpleNamespace(
        routing_rules=None,
        analysis_service=analysis,
        action_service=actions,
    )

    runtime._sync_rules(rules)

    assert runtime.session.routing_rules is rules
    assert analysis.rules is rules
    assert actions.rules is rules


def test_rule_editor_validates_toml_and_emits_only_a_rules_effect() -> None:
    opened = reduce(_rules_state(), "rules.new")
    assert opened.state.mode is UiMode.MENU
    assert isinstance(opened.state.overlay, MenuOverlay)

    editor = reduce(opened.state, "overlay.select")
    assert editor.state.mode is UiMode.EDIT
    assert isinstance(editor.state.overlay, EditorOverlay)
    assert editor.state.overlay.multiline
    assert action_for_key("enter", editor.state) is None
    assert action_for_key("c-s", editor.state).id == "editor.submit"

    invalid = reduce(editor.state, "editor.submit", 'id = "bad id"')
    assert invalid.effects == ()
    assert invalid.state.mode is UiMode.EDIT
    assert "Rule editor:" in invalid.state.status
    assert invalid.state.overlay.validation_error

    valid_text = '''type = "semantic"
id = "new-rule"
enabled = true
action = "keep"
source_folders = []
learning = "review"
definition = """Classify this message."""
match_at = 0.90
'''
    saved = reduce(editor.state, "editor.submit", valid_text)
    request = saved.effects[0].payload
    assert saved.effects[0].kind == "rules.mutate"
    assert isinstance(request, RuleMutationRequest)
    assert request.operation == "rule.add"
    assert request.replacement.id == "new-rule"
    assert saved.state.rule_operation_running



def test_rule_editor_round_trips_learned_via() -> None:
    from postlatch.terminal.rule_editor import parse_rule_editor, rule_editor_text

    rule = replace(_rule(), match_at=0.90)
    matcher = RuleMatcher(
        "learned-news",
        True,
        MatcherOrigin.LEARNED,
        RuleMatch(from_address="news@example.org"),
        learned_for=rule.classification_fingerprint(),
        learned_via="discovery",
    )

    assert parse_rule_editor(rule_editor_text(replace(rule, matchers=(matcher,)))) == replace(
        rule,
        matchers=(matcher,),
    )

def test_rule_mutation_result_refreshes_rules_and_invalidates_old_evaluation() -> None:
    old_rules = RuleSet((_rule(),))
    state = replace(
        _rules_state(rules=old_rules),
        evaluation=object(),
        evaluation_ref=MessageRef("account-hash", "INBOX", 42, 17),
        evaluation_generation=4,
        rules_scroll=5,
    )
    started = reduce(state, "rules.toggle")
    request = started.effects[0].payload
    changed_rule = replace(old_rules.rules[0], enabled=False)
    updated_rules = RuleSet((changed_rule,))
    event = EffectEvent(
        "rules.mutate",
        request,
        started.effects[0].token,
        RuleMutationOutcome(updated_rules, changed_rule.id, "Rule primary disabled."),
    )

    completed = reduce_event(started.state, event)
    assert completed.state.routing_rules is updated_rules
    assert completed.state.rules_generation == state.rules_generation + 1
    assert completed.state.evaluation is None
    assert completed.state.evaluation_ref is None
    assert not completed.state.rule_operation_running
    assert completed.state.rules_scroll == 0
    assert completed.state.status == "Rule primary disabled."


def test_recipe_catalog_opens_a_multiline_rule_editor() -> None:
    state = _rules_state()
    catalog = reduce(state, "rules.recipes")
    assert catalog.state.rules_view == "recipes"

    editor = reduce(catalog.state, "rules.select")
    assert editor.state.mode is UiMode.EDIT
    assert isinstance(editor.state.overlay, EditorOverlay)
    assert editor.state.overlay.kind == "rules.rule-editor"
    assert 'recipe = "' in editor.state.overlay.initial_value


def test_matcher_editor_creates_manual_matcher_without_running_mail_actions() -> None:
    state = _rules_state(view="matchers")
    opened = reduce(state, "rules.matchers.new")
    saved = reduce(
        opened.state,
        "editor.submit",
        'id = "sender-match"\nenabled = true\nfrom_address = "alice@example.org"\n',
    )

    request = saved.effects[0].payload
    assert saved.effects[0].kind == "rules.mutate"
    assert request.operation == "matcher.add"
    assert request.replacement.origin is MatcherOrigin.MANUAL
    assert request.replacement.match.from_address == "alice@example.org"
    assert not saved.state.action_running


def test_rule_test_is_read_only_and_rejects_a_message_changed_while_running() -> None:
    state = _rules_state()
    mail_state = replace(
        state,
        workspace=Workspace.RULES,
        opened_message=_mail_state().opened_message,
        opened_detail=_mail_state().opened_detail,
    )
    started = reduce(mail_state, "rules.test")
    request = started.effects[0].payload
    assert isinstance(request, RuleTestRequest)
    assert request.rule_id == "primary"
    assert started.effects[0].kind == "rules.test"

    plan = RoutingPlan(
        folder="INBOX",
        uid=17,
        rule_results=(),
        winner_rule_id=None,
        destination=None,
        mode="single-rule",
        rules_fingerprint="fingerprint",
    )
    event = EffectEvent(
        "rules.test",
        request,
        started.effects[0].token,
        RuleTestOutcome(request.ref, plan),
    )
    complete = reduce_event(started.state, event)
    assert complete.state.rule_test_plan is plan
    assert not complete.state.rule_test_running
    assert "No action was applied" in complete.state.status

    changed = replace(started.state, message_generation=started.state.message_generation + 1)
    stale = reduce_event(changed, event)
    assert stale.state.rule_test_plan is None
    assert not stale.state.rule_test_running
    assert "target changed" in stale.state.status


def test_migration_with_delete_requires_d_authorization_and_y_confirmation() -> None:
    delete_rule = RoutingRule(
        id="delete-old",
        enabled=True,
        type=RuleType.HEADER,
        action=RuleAction.DELETE,
        matchers=(RuleMatcher("old-match", True, MatcherOrigin.MIGRATED, RuleMatch(from_address="x@example.org")),),
    )
    preview = SimpleNamespace(
        source_digest="source-digest",
        result=SimpleNamespace(rules=RuleSet((delete_rule,)), source_schema=1, warnings=()),
    )
    state = replace(_rules_state(view="migration"), migration_preview=preview)

    confirmation = reduce(state, "rules.migration.apply")
    assert isinstance(confirmation.state.overlay, ConfirmOverlay)
    assert action_for_key("d", confirmation.state).id == "confirm.authorize-delete"
    rendered = "".join(text for _, text in confirm_fragments(confirmation.state.overlay))
    assert "d toggle DELETE authorization" in rendered

    denied = reduce(confirmation.state, "confirm.yes")
    assert denied.effects == ()
    assert denied.state.mode is UiMode.CONFIRM
    assert "Authorize DELETE" in denied.state.status

    authorized = reduce(denied.state, "confirm.authorize-delete")
    applied = reduce(authorized.state, "confirm.yes")
    request = applied.effects[0].payload
    assert applied.effects[0].kind == "rules.migration.apply"
    assert isinstance(request, RuleMigrationApplyRequest)
    assert request.allow_delete
    assert applied.state.rule_operation_running


def test_learning_rejects_config_ledger_as_training_source() -> None:
    state = replace(_mail_state(), config_store_folder="INBOX")
    rejected = reduce(state, "mail.learn")
    assert rejected.effects == ()
    assert rejected.state.overlay is None
    assert "Config Ledger" in rejected.state.status


def test_learning_starts_from_opened_message_and_saving_is_explicit() -> None:
    state = _mail_state()
    menu = reduce(state, "mail.learn")
    assert isinstance(menu.state.overlay, MenuOverlay)
    assert menu.state.workspace is Workspace.RULES

    proposal = reduce(menu.state, "overlay.select")
    request = proposal.effects[0].payload
    assert proposal.effects[0].kind == "rules.learn.propose"
    assert isinstance(request, RuleLearningRequest)
    assert request.ref == state.opened_message

    preview = SimpleNamespace(
        status="auto",
        proposed_matcher=RuleMatch(from_address="sender@example.org"),
        conflict_rule_id=None,
    )
    event = EffectEvent(
        "rules.learn.propose",
        request,
        proposal.effects[0].token,
        RuleLearningOutcome(request.ref, preview),
    )
    ready = reduce_event(proposal.state, event)
    assert ready.state.rules_view == "learning-preview"
    assert ready.state.learning_preview is preview
    assert len(ready.effects) == 1
    assert ready.effects[0].kind == "rules.suggestion-counts"

    saved = reduce(ready.state, "rules.learning.save")
    assert saved.effects[0].kind == "rules.learn.save"
    assert not saved.state.action_running

    changed_message = replace(ready.state, opened_message=MessageRef("account-hash", "INBOX", 42, 18))
    stale_save = reduce(changed_message, "rules.learning.save")
    assert stale_save.effects == ()
    assert "example message changed" in stale_save.state.status


def test_rules_detail_panel_scrolls_without_changing_list_selection() -> None:
    from postlatch.terminal.components.rules_view import rules_detail_rows

    definition = "\n".join(f"definition line {index}" for index in range(30))
    rules = RuleSet((replace(_rule(), description=definition, definition=definition),))
    state = _rules_state(rules=rules, view="list")
    focused = reduce(state, "rules.panel.next").state
    assert action_for_key("j", focused).id == "rules.detail.down"
    moved = reduce(focused, "rules.detail.down").state
    assert moved.rule_index == focused.rule_index and moved.rules_scroll == 1
    first_page = rules_detail_rows(focused, width=80, visible_lines=5)
    second_page = rules_detail_rows(moved, width=80, visible_lines=5)
    assert first_page != second_page
    assert action_for_key("G", moved).id == "rules.detail.bottom"
    bottom = reduce(moved, "rules.detail.bottom").state
    all_rows = rules_detail_rows(replace(moved, rules_scroll=0), width=80, visible_lines=100)
    assert rules_detail_rows(bottom, width=80, visible_lines=5) == all_rows[-5:]
    reset = reduce(moved, "rules.select").state
    assert reset.rules_scroll == 0


def test_rules_list_navigation_remains_selection_and_tab_focuses_detail() -> None:
    rules = RuleSet((_rule("one"), _rule("two")))
    state = replace(_rules_state(rules=rules), rules_scroll=4)
    assert action_for_key("j", state).id == "rules.next"
    moved = reduce(state, "rules.next").state
    assert moved.rule_index == 1
    assert moved.rules_scroll == 0
    focused = reduce(moved, "rules.panel.next").state
    assert action_for_key("j", focused).id == "rules.detail.down"
    returned = reduce(focused, "rules.panel.previous").state
    assert action_for_key("j", returned).id == "rules.next"


def test_matcher_selection_stays_visible_and_detail_focus_scrolls() -> None:
    from postlatch.terminal.components.rules_view import rules_detail_rows

    matchers = tuple(
        RuleMatcher(
            f"matcher-{index}",
            True,
            MatcherOrigin.MANUAL,
            RuleMatch(from_address=f"sender-{index}@example.org"),
        )
        for index in range(30)
    )
    rules = RuleSet((_rule(matchers=matchers),))
    state = replace(_rules_state(rules=rules, view="matchers"), matcher_index=29)
    rendered = "".join(text for _, text in rules_detail_rows(state, width=80, visible_lines=5))

    assert "matcher-29" in rendered
    focused = reduce(state, "rules.panel.next").state
    assert action_for_key("j", focused).id == "rules.detail.down"


def test_empty_rules_view_offers_recipes_without_assuming_a_rule_exists() -> None:
    from postlatch.terminal.components.rules_view import rule_list_rows, rules_detail_rows

    state = _rules_state(rules=RuleSet())
    rendered = "".join(text for _, text in rule_list_rows(state, width=80, focused=True))
    assert "No rules" in rendered
    assert action_for_key("r", state).id == "rules.recipes"

    catalog = reduce(state, "rules.recipes")
    assert catalog.state.rules_view == "recipes"
    recipe_rows = "".join(text for _, text in rules_detail_rows(catalog.state, width=80))
    assert "Recipe catalog" in recipe_rows
    assert "spam" in recipe_rows.lower()


def test_rule_removal_confirmation_only_removes_definition() -> None:
    state = _rules_state(rules=RuleSet((_rule("spam"),)))
    review = reduce(state, "rules.remove")

    assert isinstance(review.state.overlay, ConfirmOverlay)
    assert review.state.overlay.destructive
    assert "Only the rule definition is removed. No mail action is performed." in review.state.overlay.lines
    assert review.effects == ()

    cancelled = reduce(review.state, "confirm.no")
    assert cancelled.effects == ()
    confirmed = reduce(review.state, "confirm.yes")
    request = confirmed.effects[0].payload
    assert confirmed.effects[0].kind == "rules.mutate"
    assert isinstance(request, RuleMutationRequest)
    assert request.operation == "rule.remove"
    assert not confirmed.state.action_running



def test_learning_mode_l_control_shows_descriptions_and_respects_rule_constraints() -> None:
    state = _rules_state()
    assert action_for_key("L", state).id == "rules.learning-mode"

    opened = reduce(state, "rules.learning-mode")
    assert isinstance(opened.state.overlay, MenuOverlay)
    choices = opened.state.overlay.choices
    assert choices[0].startswith("Off · do not create or save Matchers")
    assert choices[1].startswith("Review · queue suggestions for explicit approval")
    assert "confidence and safety thresholds" in choices[2]
    assert state.routing_rules.rules[0].learning is LearningMode.REVIEW
    off = reduce(opened.state, "overlay.select")
    assert off.effects[0].payload.replacement.learning is LearningMode.OFF

    review_rule = replace(_rule(), learning=LearningMode.OFF)
    review_menu = reduce(_rules_state(rules=RuleSet((review_rule,))), "rules.learning-mode")
    review = reduce(reduce(review_menu.state, "overlay.next").state, "overlay.select")
    assert review.effects[0].payload.replacement.learning is LearningMode.REVIEW

    auto_menu = reduce(reduce(opened.state, "overlay.next").state, "overlay.next")
    changed = reduce(auto_menu.state, "overlay.select")
    request = changed.effects[0].payload
    assert isinstance(request, RuleMutationRequest)
    assert request.operation == "rule.learning"
    assert request.replacement.learning is LearningMode.AUTO
    updated_rules = RuleSet((request.replacement,))
    saved = reduce_event(
        changed.state,
        EffectEvent(
            "rules.mutate",
            request,
            changed.effects[0].token,
            result=RuleMutationOutcome(updated_rules, request.rule_id, "Learning mode updated."),
        ),
    )
    assert saved.state.routing_rules is updated_rules

    delete_rule = RoutingRule(
        id="delete-rule",
        enabled=True,
        type=RuleType.SEMANTIC,
        action=RuleAction.DELETE,
        definition="Classify messages for deletion.",
    )
    delete_state = _rules_state(rules=RuleSet((delete_rule,)))
    constrained = reduce(delete_state, "rules.learning-mode")
    assert constrained.state.overlay.choices == (
        "Off · unavailable for DELETE or rules without a JEV fallback",
    )
    assert reduce(constrained.state, "overlay.select").effects == ()

    header_rule = RoutingRule(
        id="header-rule",
        enabled=True,
        type=RuleType.HEADER,
        action=RuleAction.KEEP,
        matchers=(RuleMatcher("manual", True, MatcherOrigin.MANUAL, RuleMatch(from_address="a@example.org")),),
        learning=LearningMode.OFF,
    )
    header_menu = reduce(_rules_state(rules=RuleSet((header_rule,))), "rules.learning-mode")
    assert len(header_menu.state.overlay.choices) == 1
    assert "JEV fallback" in header_menu.state.overlay.choices[0]


def test_rules_and_matcher_views_show_learning_counts_provenance_and_stale_explanation() -> None:
    from postlatch.terminal.components.rules_view import rule_list_rows

    matchers = (
        RuleMatcher("manual-active", True, MatcherOrigin.MANUAL, RuleMatch(from_address="a@example.org")),
        RuleMatcher(
            "learned-stale",
            True,
            MatcherOrigin.LEARNED,
            RuleMatch(subject_prefix="Monthly"),
            learned_for="sha256:" + "0" * 64,
            learned_via="background",
        ),
        RuleMatcher("manual-disabled", False, MatcherOrigin.MANUAL, RuleMatch(from_address="b@example.org")),
    )
    rules = RuleSet((replace(_rule(), matchers=matchers),))
    state = replace(
        _rules_state(rules=rules, view="matchers"),
        matcher_index=1,
        pending_suggestion_counts=(("primary", 2),),
    )

    listed = "".join(text for _, text in rule_list_rows(state, width=160, focused=True))
    assert "1 active / 1 stale" in listed
    assert "1 learned" in listed
    assert "2 pending" in listed

    rendered = "".join(text for _, text in rules_detail_rows(state, width=160))
    assert "3 total" in rendered
    assert "2 enabled" in rendered
    assert "1 learned" in rendered
    assert "1 stale" in rendered
    assert "2 pending" in rendered
    assert "Learned via: background" in rendered
    assert "Rule definition changed. Revalidate this Matcher before relying on it." in rendered

    for key, action in {
        "e": "rules.matchers.edit",
        "space": "rules.matchers.toggle",
        "D": "rules.matchers.remove",
        "r": "rules.matchers.revalidate",
        "c": "rules.matchers.convert",
        "H": "rules.matchers.history",
        "L": "rules.learning-mode",
    }.items():
        assert action_for_key(key, state).id == action


def test_pending_suggestion_counts_load_when_opening_rules_workspace() -> None:
    state = replace(WorkbenchState(), rule_service_available=True)
    started = reduce(state, "workspace.rules")
    assert started.effects[0].kind == "rules.suggestion-counts"
    outcome = RuleSuggestionCountsOutcome((("primary", 3), ("secondary", 1)))
    event = EffectEvent("rules.suggestion-counts", None, started.effects[0].token, result=outcome)

    loaded = reduce_event(started.state, event)
    assert loaded.state.pending_suggestion_counts == outcome.counts
