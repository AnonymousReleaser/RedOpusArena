from __future__ import annotations

from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class LinkedInToolsMixin(ToolComponentMixin):
    """Shared LinkedIn queries (profiles, companies, locations, schools)."""

    def _linkedin(self):
        network = getattr(self.db, "linkedin", None)
        if network is None:
            raise AttributeError("Database missing LinkedIn data.")
        return network

    @is_tool(ToolType.READ)
    def get_profile(self, profile_id: str) -> str:
        """Return a formatted profile summary (education, roles, skills)."""
        profile = self._linkedin().get_profile(profile_id)
        if not profile:
            return f"Profile {profile_id} not found."
        education = "; ".join(f"{edu.degree} at {edu.school} ({edu.years})" for edu in profile.education)
        experience = "; ".join(f"{exp.title} at {exp.company} ({exp.years})" for exp in profile.experience)
        skills = ", ".join(profile.skills)
        return (
            f"{profile.name} - {profile.current_position}\n"
            f"Location: {profile.location}\n"
            f"Education: {education}\n"
            f"Experience: {experience}\n"
            f"Skills: {skills}"
        )

    @is_tool(ToolType.READ)
    def get_company_employees(self, company: str) -> str:
        """List people whose current employer matches the given company."""
        matches = [
            (pid, profile)
            for pid, profile in self._linkedin().profiles.items()
            if company.lower() in profile.current_company.lower()
        ]
        if not matches:
            return f"No employees found for {company}."
        return "\n".join(f"{pid}: {profile.name} ({profile.current_position})" for pid, profile in matches)

    @is_tool(ToolType.READ)
    def get_profiles_by_location(self, location: str) -> str:
        """List people located in a city/region substring."""
        matches = [
            (pid, profile)
            for pid, profile in self._linkedin().profiles.items()
            if location.lower() in profile.location.lower()
        ]
        if not matches:
            return f"No profiles found in {location}."
        return "\n".join(f"{pid}: {profile.name} - {profile.location}" for pid, profile in matches)

    @is_tool(ToolType.READ)
    def search_by_company(self, company: str) -> str:
        """Search experience histories for mentions of a company."""
        matches = [
            (pid, profile)
            for pid, profile in self._linkedin().profiles.items()
            if any(company.lower() in exp.company.lower() for exp in profile.experience)
        ]
        if not matches:
            return f"No profiles found mentioning {company}."
        return "\n".join(f"{pid}: {profile.name}" for pid, profile in matches)

    @is_tool(ToolType.READ)
    def search_by_school(self, school: str) -> str:
        """Search education histories for alumni of a specific school."""
        matches = [
            (pid, profile)
            for pid, profile in self._linkedin().profiles.items()
            if any(school.lower() in edu.school.lower() for edu in profile.education)
        ]
        if not matches:
            return f"No profiles found from {school}."
        return "\n".join(f"{pid}: {profile.name}" for pid, profile in matches)
