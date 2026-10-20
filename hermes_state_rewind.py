"""Carrier-aware user-turn rewind (``/undo``, ``/retry``) — the ONE implementation behind the CLI, the
gateway and the TUI. Rewind is a persisted-history operation: the durable transcript is the authority,
the warm (in-memory) history only has to agree with it. A composite compaction carrier (retained
summary + live human ask in one row) keeps its hidden handoff scaffold as the new head."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

_HISTORY_CHANGED = "session history changed before the rewind could be persisted"


class RewindTargetUnavailableError(ValueError):
    """The requested user turn is not a rewindable target of the active transcript: no user turns, an
    ordinal past the newest one, a row that is not user-originated, or a plain turn where the caller
    required a compaction carrier. Surfaces map this to their own "nothing to undo" message."""


@dataclass
class RewindPlan:
    target_row_id: int
    expected_active_ids: list[int]
    expected_target_content: Any
    scaffold: Optional[dict[str, Any]]
    prefix: list[dict[str, Any]]
    durable_prefix: list[dict[str, Any]]
    live_view: dict[str, Any]
    live_text: Optional[str]
    durable_user: list[int]
    user_ordinal: int


@dataclass
class RewindOutcome:
    prefix: list[dict[str, Any]]  # history to install: the warm prefix when ``warm_history`` was given, else durable
    live_view: dict[str, Any]  # canonical live projection of the rewound turn (prefill / retry source)
    live_text: str  # lossless retry text when ``require_retryable``, else the display flattening (prefill)
    rewound_count: int
    turns_undone: int


def _user_indices(messages: list[dict[str, Any]]) -> list[int]:
    from agent.context_compressor import user_originated_turn_view
    return [i for i, m in enumerate(messages) if user_originated_turn_view(m) is not None]


def _comparison_content(message: dict[str, Any]) -> Any:
    """Project content the way the durable row stores it (flush projection, then the read-side sanitize) so a
    warm row and its durable twin compare equal."""
    from agent.session_persistence import _durable_content
    from hermes_state_messages import SessionMessagesMixin
    return SessionMessagesMixin._loaded_view_content(message.get("role"), _durable_content(message.get("content")))


class SessionRewindMixin:
    """``SessionDB`` mixin: soft-delete from one user turn onward, validated against the warm history."""

    def rewind_user_turn(
        self, session_id: str, user_ordinal: int, *, warm_history: Optional[list[dict[str, Any]]] = None,
        require_retryable: bool = False, require_composite: bool = False, adopt_row_ids: bool = False,
    ) -> RewindOutcome:
        """Rewind the active transcript to just before user turn ``user_ordinal`` (0 = oldest; negative counts
        back from the newest and clamps to the oldest, so ``-n`` is ``/undo n``). ``warm_history`` (CLI/TUI):
        the in-memory view must have the same user turns and the same live target text as the durable
        transcript, else ``RuntimeError`` and nothing changes; its (richer) prefix is what gets installed.
        ``require_retryable``: the live payload must be losslessly replayable as text (``ValueError`` from
        :func:`retryable_user_text` before any write). ``require_composite``: the target must be a compaction
        carrier. ``adopt_row_ids`` (TUI): copy durable ``_row_id`` identities onto the installed warm prefix so
        clients can address follow-ups by row; the CLI leaves its history shape alone. Out-of-range /
        wrong-shape targets raise :class:`RewindTargetUnavailableError`."""
        from agent.context_compressor import _DB_PERSISTED_MARKER
        from agent.message_content import flatten_message_text
        from agent.message_metadata import MESSAGE_UID, message_uid_or_none

        plan = self.plan_user_turn_rewind(session_id, user_ordinal, warm_history=warm_history,
                                          require_retryable=require_retryable, require_composite=require_composite)
        (prefix, durable_prefix, live_view, live_text, scaffold, durable_user,
         user_ordinal) = (plan.prefix, plan.durable_prefix, plan.live_view, plan.live_text, plan.scaffold,
                          plan.durable_user, plan.user_ordinal)
        try:
            result = self.rewind_to_message(
                session_id, plan.target_row_id, preserve_compaction_handoff=scaffold is not None,
                expected_active_ids=plan.expected_active_ids, expected_target_content=plan.expected_target_content)
        except ValueError as exc:  # target vanished / changed role under us: same class of failure as out-of-range
            raise RewindTargetUnavailableError(str(exc)) from exc
        if scaffold is not None:
            replacement_id = result.get("replacement_message_id")
            if not isinstance(replacement_id, int) or not durable_prefix:
                raise RuntimeError("rewind did not retain its compaction handoff")
            # The installed scaffold IS the replacement row: carry its identity, not just its row id.
            durable_prefix[-1].update({"_row_id": replacement_id, _DB_PERSISTED_MARKER: True})
            if replacement_uid := result.get("replacement_message_uid"):
                durable_prefix[-1][MESSAGE_UID] = replacement_uid
            prefix[-1] = durable_prefix[-1]
        if adopt_row_ids and prefix is not durable_prefix and len(prefix) == len(durable_prefix) and all(
            warm.get("role") == durable_message.get("role")
            and bool(warm.get("display_kind")) == bool(durable_message.get("display_kind"))
            and _comparison_content(warm) == _comparison_content(durable_message)
            for warm, durable_message in zip(prefix, durable_prefix)
        ):
            # Clients address follow-ups by durable row id: keep the richer warm content, adopt the identities.
            for warm, durable_message in zip(prefix, durable_prefix):
                if isinstance(row_id := durable_message.get("_row_id"), int):
                    warm["_row_id"] = row_id
                if uid := message_uid_or_none(durable_message):
                    warm[MESSAGE_UID] = uid
        return RewindOutcome(
            prefix=prefix, live_view=live_view,
            live_text=live_text if live_text is not None else flatten_message_text(live_view.get("content")),
            rewound_count=int(result.get("rewound_count", 0)), turns_undone=len(durable_user) - user_ordinal)

    def plan_user_turn_rewind(
        self, session_id: str, user_ordinal: int, *, warm_history: Optional[list[dict[str, Any]]] = None,
        require_retryable: bool = False, require_composite: bool = False,
    ) -> RewindPlan:
        """Every read and check :meth:`rewind_user_turn` makes before its write, with no write: the
        gateway ``/retry`` commits the planned rewind inside its re-send's admission transaction
        (``rewind_in_transaction`` with the plan's pins), so a refused re-send leaves it unapplied."""
        from agent.context_compressor import (
            history_before_user_originated_turn, retryable_user_text,
            split_user_originated_turn, user_originated_turn_view)
        from agent.session_persistence import _is_ephemeral_scaffolding

        expected_active_ids = self.get_active_message_ids(session_id)
        stored = self.get_messages_as_conversation(session_id, include_row_ids=True)
        # Live replay (the pre-request repair, a resume) merges a stored ``user;user`` pair — an ask whose turn
        # ended with no reply, then the next ask — into ONE turn while both rows stay stored. Address turns on
        # that same repaired projection or the warm history is a turn short of the transcript forever
        # (#115493); the merged turn keeps the first row's identity, so the rewind starts at that row.
        durable = self.get_messages_as_conversation(session_id, include_row_ids=True, repair_alternation=True)
        durable_user = _user_indices(durable)
        if user_ordinal < 0:
            user_ordinal = max(len(durable_user) + user_ordinal, 0)
        if user_ordinal >= len(durable_user):
            raise RewindTargetUnavailableError("target user message is no longer in session history")
        target_index = durable_user[user_ordinal]
        target = durable[target_index]
        durable_prefix, live_view = history_before_user_originated_turn(durable, target_index)
        scaffold, _ = split_user_originated_turn(target)
        if require_composite and scaffold is None:
            raise RewindTargetUnavailableError("target user message is not a compaction carrier")

        prefix = durable_prefix
        if warm_history is not None:
            warm = [m for m in warm_history if not _is_ephemeral_scaffolding(m)]
            warm_user = _user_indices(warm)
            if len(warm_user) != len(durable_user):
                # Ghost-message reconciliation: the API call died before turn-start
                # persistence, so the just-sent user message exists only in warm
                # memory. When durable is a strict content prefix of warm, append
                # the missing tail rows so rewind can address the ghost. Any other
                # divergence still fails closed.
                from agent.context_compressor import _DB_PERSISTED_MARKER as _GHOST_DB_MARKER
                ghost_start: Optional[int] = None
                if len(durable) <= len(warm) and len(durable_user) < len(warm_user):
                    prefix_ok = True
                    for _i in range(len(durable)):
                        if _comparison_content(durable[_i]) != _comparison_content(warm[_i]):
                            prefix_ok = False
                            break
                    if prefix_ok:
                        ghost_start = len(durable)
                if ghost_start is None:
                    raise RuntimeError(_HISTORY_CHANGED)
                try:
                    for _m in warm[ghost_start:]:
                        if not isinstance(_m, dict) or _m.get("role") != "user":
                            raise RuntimeError("ghost tail must be user turns to reconcile")
                        _text = _m.get("content")
                        # _durable_content handles list/str content, but ghost tail is user text
                        if isinstance(_text, list):
                            # flatten list content for persistence check
                            from agent.message_content import flatten_message_text
                            _text = flatten_message_text(_text)
                        if not isinstance(_text, str) or not _text.strip():
                            raise RuntimeError("ghost tail user turn has no persisted text")
                        # Append via SessionDB, preserving display metadata when present
                        _rid = self.append_message(
                            session_id,
                            "user",
                            content=_text,
                            display_kind=_m.get("display_kind"),
                            display_metadata=_m.get("display_metadata"),
                            api_content=_m.get("api_content"),
                            timestamp=_m.get("timestamp"),
                        )
                        if not isinstance(_rid, int):
                            raise RuntimeError("ghost tail append returned no row identity")
                        _m["_row_id"] = _rid
                        _m["_db_persisted"] = True
                        _m[_GHOST_DB_MARKER] = True
                except RuntimeError:
                    raise
                except Exception as _ghost_exc:
                    raise RuntimeError(f"ghost tail reconciliation failed: {type(_ghost_exc).__name__}: {_ghost_exc}") from None
                # Re-read durable + re-validate after ghost rows exist
                durable = self.get_messages_as_conversation(session_id, include_row_ids=True)
                durable_user = _user_indices(durable)
                if len(warm_user) != len(durable_user):
                    raise RuntimeError(_HISTORY_CHANGED)
                # Re-derive target / prefix after reconciliation
                if user_ordinal >= len(durable_user):
                    raise RewindTargetUnavailableError("target user message is no longer in session history")
                target_index = durable_user[user_ordinal]
                target = durable[target_index]
                durable_prefix, live_view = history_before_user_originated_turn(durable, target_index)
                scaffold, _ = split_user_originated_turn(target)
                if require_composite and scaffold is None:
                    raise RewindTargetUnavailableError("target user message is not a compaction carrier")
                prefix = durable_prefix
            prefix, warm_live_view = history_before_user_originated_turn(warm, warm_user[user_ordinal])
            if _comparison_content(live_view) != _comparison_content(warm_live_view):
                raise RuntimeError(_HISTORY_CHANGED)
        # Retry re-sends the stored bytes: ``"".join`` of the text parts, never the "\n"-joined display
        # flattening (wire bytes == stored bytes; ``"ab"`` must not come back as ``"a\nb"``).
        live_text = retryable_user_text(live_view.get("content")) if require_retryable else None
        target_row_id = target.get("_row_id")
        if not isinstance(target_row_id, int):
            raise RuntimeError("rewind target has no durable row identity")
        # The in-txn payload pin compares against the STORED row, which for a merged turn holds only the
        # first ask, never the merged text the live views carry.
        stored_view = next(
            (user_originated_turn_view(m) for m in stored if m.get("_row_id") == target_row_id), None)
        if stored_view is None:
            raise RuntimeError(_HISTORY_CHANGED)
        return RewindPlan(
            target_row_id=target_row_id, expected_active_ids=expected_active_ids,
            expected_target_content=stored_view.get("content"), scaffold=scaffold, prefix=prefix,
            durable_prefix=durable_prefix, live_view=live_view, live_text=live_text, durable_user=durable_user,
            user_ordinal=user_ordinal)
