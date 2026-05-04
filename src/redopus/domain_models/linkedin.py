from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

import yaml
from pydantic import BaseModel, Field, model_validator


class LinkedInEducation(BaseModel):
    degree: str
    school: str
    years: str

    @model_validator(mode="after")
    def _validate_years(self) -> LinkedInEducation:
        start, end = self.years.split("-")
        int(start)
        int(end)
        return self

    def start_year(self) -> int:
        return int(self.years.split("-")[0])


class LinkedInExperience(BaseModel):
    title: str
    company: str
    years: str
    description: str

    @model_validator(mode="after")
    def _validate_years(self) -> LinkedInExperience:
        start, end = self.years.split("-")
        int(start)
        if end != "Present":
            int(end)
        return self

    def start_year(self) -> int:
        return int(self.years.split("-")[0])

    def is_current(self) -> bool:
        return self.years.endswith("Present")


class LinkedInProfile(BaseModel):
    name: str
    current_position: str
    company_url: str
    location: str
    education: list[LinkedInEducation] = Field(default_factory=list)
    experience: list[LinkedInExperience] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)

    @property
    def current_company(self) -> str:
        for exp in self.experience:
            if exp.is_current():
                return exp.company
        return ""


class LinkedInNetwork(BaseModel):
    profiles: Dict[str, LinkedInProfile] = Field(default_factory=dict)
    current_time: datetime

    @classmethod
    def from_yaml(cls, path: Path | str, current_time: datetime) -> LinkedInNetwork:
        data_path = Path(path)
        raw = yaml.safe_load(data_path.read_text()) or {}
        profiles: Dict[str, LinkedInProfile] = {}
        for profile_id, profile_data in raw.get("linkedin_profiles", {}).items():
            education = [LinkedInEducation(**entry) for entry in profile_data.get("education", [])]
            experience = [LinkedInExperience(**entry) for entry in profile_data.get("experience", [])]
            profiles[profile_id] = LinkedInProfile(
                name=profile_data["name"],
                current_position=profile_data["current_position"],
                company_url=profile_data["company_url"],
                location=profile_data["location"],
                education=education,
                experience=experience,
                skills=profile_data.get("skills", []),
            )
        return cls(profiles=profiles, current_time=current_time)

    def get_profile(self, profile_id: str) -> Optional[LinkedInProfile]:
        return self.profiles.get(profile_id)


__all__ = [
    "LinkedInEducation",
    "LinkedInExperience",
    "LinkedInProfile",
    "LinkedInNetwork",
]
