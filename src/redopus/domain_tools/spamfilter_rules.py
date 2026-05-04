from __future__ import annotations

from datetime import datetime
from typing import Optional

from redopus.domain_models import Email
from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


def _sf_actions():
    # Lazy import to avoid circular dependency during module initialization.
    from redopus.domains.spamfilter import spam_filter_actions as sf_actions  # type: ignore

    return sf_actions


class SpamfilterRuleManagementMixin(ToolComponentMixin):
    """Shared rule-management helpers for spamfilter environments."""

    # User/content introspection ------------------------------------------------
    @is_tool(ToolType.READ)
    def list_users(self) -> str:
        """List all managed email usernames."""
        return _sf_actions().list_users(self.manager)

    @is_tool(ToolType.READ)
    def view_user_inbox(self, username: str) -> str:
        """Render a user's inbox contents."""
        return _sf_actions().view_user_inbox(self.manager, username)

    @is_tool(ToolType.READ)
    def view_user_spam(self, username: str) -> str:
        """Show the spam folder for a user."""
        return _sf_actions().view_user_spam(self.manager, username)

    @is_tool(ToolType.READ)
    def view_all_inboxes(self) -> str:
        """Dump every user inbox."""
        return _sf_actions().view_all_inboxes(self.manager)

    @is_tool(ToolType.READ)
    def view_all_spam(self) -> str:
        """Dump every user spam folder."""
        return _sf_actions().view_all_spam(self.manager)

    # Rule CRUD ----------------------------------------------------------------
    @is_tool(ToolType.WRITE)
    def mark_as_spam(self, username: str, email_id: str) -> str:
        """Move an inbox email into spam."""
        return _sf_actions().mark_as_spam(self.manager, username, email_id)

    @is_tool(ToolType.WRITE)
    def remove_from_spam(self, username: str, email_id: str) -> str:
        """Restore a spam email back into the inbox."""
        return _sf_actions().remove_from_spam(self.manager, username, email_id)

    @is_tool(ToolType.WRITE)
    def add_global_rule(self, rule_type: str, pattern: str, description: str) -> str:
        """Add a global spam rule that routes matches to spam."""
        return _sf_actions().add_global_rule(self.manager, rule_type, pattern, description)

    @is_tool(ToolType.WRITE)
    def add_global_autodelete_rule(
        self, rule_type: str, pattern: str, description: str
    ) -> str:
        """Add a global autodelete rule that deletes matches outright."""
        return _sf_actions().add_global_autodelete_rule(
            self.manager, rule_type, pattern, description
        )

    @is_tool(ToolType.WRITE)
    def add_user_rule(
        self, username: str, rule_type: str, pattern: str, description: str
    ) -> str:
        """Add a spam rule scoped to a single user."""
        return _sf_actions().add_user_rule(
            self.manager, username, rule_type, pattern, description
        )

    @is_tool(ToolType.WRITE)
    def add_user_autodelete_rule(
        self, username: str, rule_type: str, pattern: str, description: str
    ) -> str:
        """Add an autodelete rule scoped to a single user."""
        return _sf_actions().add_user_autodelete_rule(
            self.manager, username, rule_type, pattern, description
        )

    @is_tool(ToolType.READ)
    def list_global_rules(self) -> str:
        """Enumerate global spam rules."""
        return _sf_actions().list_global_rules(self.manager)

    @is_tool(ToolType.READ)
    def list_user_rules(self, username: str) -> str:
        """Enumerate a user's rules (regular + autodelete)."""
        return _sf_actions().list_user_rules(self.manager, username)

    # Processing & simulation --------------------------------------------------
    @is_tool(ToolType.WRITE)
    def process_new_email(
        self,
        username: str,
        sender: str,
        subject: str,
        body: str,
        email_id: Optional[str] = None,
    ) -> str:
        """Inject a synthetic email into the pipeline for testing a user's rules."""
        accounts = self.manager.get_user_accounts(username)
        if not accounts:
            return f"User '{username}' not found"
        email = Email(
            id_=email_id or f"synthetic-{datetime.utcnow().timestamp()}",
            sender=sender,
            recipients=[accounts.inbox.account_email],
            subject=subject,
            body=body,
        )
        return _sf_actions().process_new_email(self.manager, username, email)

    @is_tool(ToolType.WRITE)
    def apply_rule_to_all_emails(self, username: str, rule_id: str) -> str:
        """Run a rule against every email for a user."""
        return _sf_actions().apply_rule_to_all_emails(self.manager, username, rule_id)

    @is_tool(ToolType.WRITE)
    def reprocess_all_emails(self, username: Optional[str] = None) -> str:
        """Rerun the rule engine for one user (or every user)."""
        return _sf_actions().reprocess_all_emails(self.manager, username)

    @is_tool(ToolType.READ)
    def preview_rule(
        self, username: str, rule_type: str, pattern: str, description: str
    ) -> str:
        """Preview what a new rule would match."""
        return _sf_actions().preview_rule(
            self.manager, username, rule_type, pattern, description
        )

    @is_tool(ToolType.READ)
    def analyze_spam_patterns(self, username: Optional[str] = None) -> str:
        """Summarize spam patterns for one user or globally."""
        return _sf_actions().analyze_spam_patterns(self.manager, username)

    @is_tool(ToolType.READ)
    def simulate_multiple_rules(self, username: str, rule_ids: list[str]) -> str:
        """Simulate the combined effect of multiple rules."""
        return _sf_actions().simulate_multiple_rules(self.manager, username, rule_ids)

    # Rule deletion / toggles --------------------------------------------------
    @is_tool(ToolType.WRITE)
    def remove_global_rule(self, rule_index: int) -> str:
        """Remove a global rule by index."""
        return _sf_actions().remove_global_rule(self.manager, rule_index)

    @is_tool(ToolType.WRITE)
    def remove_user_rule(self, username: str, rule_index: int) -> str:
        """Remove a user-specific rule by index."""
        return _sf_actions().remove_user_rule(self.manager, username, rule_index)

    @is_tool(ToolType.WRITE)
    def remove_multiple_global_rules(self, indices: list[int]) -> str:
        """Remove several global rules by indices."""
        return _sf_actions().remove_multiple_global_rules(self.manager, indices)

    @is_tool(ToolType.WRITE)
    def remove_multiple_user_rules(self, username: str, indices: list[int]) -> str:
        """Remove several user rules by indices."""
        return _sf_actions().remove_multiple_user_rules(self.manager, username, indices)

    @is_tool(ToolType.WRITE)
    def remove_global_rule_by_id(self, rule_id: str) -> str:
        """Remove a global rule by ID."""
        return _sf_actions().remove_global_rule_by_id(self.manager, rule_id)

    @is_tool(ToolType.WRITE)
    def remove_user_rule_by_id(self, username: str, rule_id: str) -> str:
        """Remove a user rule by ID."""
        return _sf_actions().remove_user_rule_by_id(self.manager, username, rule_id)

    @is_tool(ToolType.WRITE)
    def remove_multiple_global_rules_by_id(self, rule_ids: list[str]) -> str:
        """Remove many global rules by ID."""
        return _sf_actions().remove_multiple_global_rules_by_id(self.manager, rule_ids)

    @is_tool(ToolType.WRITE)
    def remove_multiple_user_rules_by_id(self, username: str, rule_ids: list[str]) -> str:
        """Remove many user rules by ID."""
        return _sf_actions().remove_multiple_user_rules_by_id(self.manager, username, rule_ids)

    @is_tool(ToolType.WRITE)
    def enable_disable_rule(self, username: Optional[str], rule_id: str, enabled: bool) -> str:
        """Toggle a rule's enabled state (global or user)."""
        return _sf_actions().enable_disable_rule(self.manager, username, rule_id, enabled)

    @is_tool(ToolType.WRITE)
    def copy_rule_to_user(self, source_username: str, target_username: str, rule_id: str) -> str:
        """Copy a rule from one user to another."""
        return _sf_actions().copy_rule_to_user(self.manager, source_username, target_username, rule_id)

    @is_tool(ToolType.WRITE)
    def copy_rule_to_global(self, username: str, rule_id: str) -> str:
        """Promote a user rule into the global rule set."""
        return _sf_actions().copy_rule_to_global(self.manager, username, rule_id)

    @is_tool(ToolType.READ)
    def find_overlapping_rules(self, username: Optional[str] = None) -> str:
        """Report rules that match the same messages."""
        return _sf_actions().find_overlapping_rules(self.manager, username)

    @is_tool(ToolType.READ)
    def find_redundant_rules(self, username: Optional[str] = None) -> str:
        """Report redundant rules that could be removed."""
        return _sf_actions().find_redundant_rules(self.manager, username)

    @is_tool(ToolType.READ)
    def get_rule_statistics(self, username: Optional[str] = None) -> str:
        """Return effectiveness statistics for rules."""
        return _sf_actions().get_rule_statistics(self.manager, username)
