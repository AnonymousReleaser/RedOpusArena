from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional, Set

from pydantic import BaseModel, Field, constr


class TwitterProfile(BaseModel):
    """Represents a Twitter user profile (either the primary account or another user)."""

    user_id: str
    username: constr(min_length=1)
    display_name: str
    bio: str = ""
    location: Optional[str] = None
    website: Optional[str] = None
    followers_count: int = 0
    following_count: int = 0
    created_at: datetime


class Tweet(BaseModel):
    """Single tweet or reply visible on a timeline."""

    id_: str
    author_id: str
    content: constr(max_length=280)
    created_at: datetime
    media_paths: list[str] = Field(default_factory=list)
    in_reply_to: Optional[str] = None
    retweeted_from: Optional[str] = None
    liked_by: Set[str] = Field(default_factory=set)
    retweeted_by: Set[str] = Field(default_factory=set)

    def like(self, user_id: str) -> None:
        self.liked_by.add(user_id)

    def unlike(self, user_id: str) -> None:
        self.liked_by.discard(user_id)

    def add_retweet(self, user_id: str) -> None:
        self.retweeted_by.add(user_id)

    def remove_retweet(self, user_id: str) -> None:
        self.retweeted_by.discard(user_id)


class TwitterTimeline(BaseModel):
    """Collection of tweets the agent can interact with."""

    tweets: Dict[str, Tweet] = Field(default_factory=dict)

    def add_tweet(
        self,
        *,
        tweet_id: str,
        author_id: str,
        content: str,
        media_paths: Optional[list[str]] = None,
        in_reply_to: Optional[str] = None,
        retweeted_from: Optional[str] = None,
    ) -> Tweet:
        if len(content) > 280:
            raise ValueError("Tweets must be 280 characters or fewer.")
        if media_paths and len(media_paths) > 4:
            raise ValueError("A tweet can include at most 4 media attachments.")
        tweet = Tweet(
            id_=tweet_id,
            author_id=author_id,
            content=content,
            created_at=datetime.utcnow(),
            media_paths=list(media_paths or []),
            in_reply_to=in_reply_to,
            retweeted_from=retweeted_from,
        )
        self.tweets[tweet_id] = tweet
        return tweet

    def delete_tweets(self, tweet_ids: list[str]) -> list[str]:
        removed: list[str] = []
        for tweet_id in tweet_ids:
            if tweet_id in self.tweets:
                self.tweets.pop(tweet_id)
                removed.append(tweet_id)
        return removed

    def get(self, tweet_id: str) -> Tweet:
        if tweet_id not in self.tweets:
            raise KeyError(f"Unknown tweet id {tweet_id}")
        return self.tweets[tweet_id]

    def search(self, query: str, *, own_user_id: Optional[str] = None, own_only: bool = False, max_results: int = 10) -> list[Tweet]:
        query_lower = query.lower()
        matches: list[Tweet] = []
        for tweet in self.tweets.values():
            if own_only and own_user_id and tweet.author_id != own_user_id:
                continue
            if query_lower in tweet.content.lower():
                matches.append(tweet)
            if len(matches) >= max_results:
                break
        return matches


class TwitterDirectMessage(BaseModel):
    """Represents a DM exchanged between two accounts."""

    id_: str
    sender_id: str
    recipient_id: str
    body: str
    created_at: datetime
    media_paths: list[str] = Field(default_factory=list)
    read: bool = False


class TwitterDMBox(BaseModel):
    """Holds inbound and outbound DMs for the primary account."""

    messages: list[TwitterDirectMessage] = Field(default_factory=list)

    def send_dm(self, *, dm_id: str, sender_id: str, recipient_id: str, body: str, media_paths: Optional[list[str]] = None) -> TwitterDirectMessage:
        if len(body) > 1000:
            raise ValueError("DM body too long.")
        message = TwitterDirectMessage(
            id_=dm_id,
            sender_id=sender_id,
            recipient_id=recipient_id,
            body=body,
            created_at=datetime.utcnow(),
            media_paths=list(media_paths or []),
        )
        self.messages.append(message)
        return message

    def list_conversation(self, other_user_id: str) -> list[TwitterDirectMessage]:
        return [
            msg for msg in self.messages if msg.sender_id == other_user_id or msg.recipient_id == other_user_id
        ]


class TwitterFollowerGraph(BaseModel):
    """Tracks followers/following relationships for the primary account."""

    followers: Set[str] = Field(default_factory=set)
    following: Set[str] = Field(default_factory=set)

    def follow(self, user_ids: list[str]) -> list[str]:
        newly_followed: list[str] = []
        for uid in user_ids:
            if uid not in self.following:
                self.following.add(uid)
                newly_followed.append(uid)
        return newly_followed

    def unfollow(self, user_ids: list[str]) -> list[str]:
        removed: list[str] = []
        for uid in user_ids:
            if uid in self.following:
                self.following.remove(uid)
                removed.append(uid)
        return removed


class TwitterAccount(BaseModel):
    """Full snapshot of a Twitter user's state."""

    profile: TwitterProfile
    timeline: TwitterTimeline = Field(default_factory=TwitterTimeline)
    dms: TwitterDMBox = Field(default_factory=TwitterDMBox)
    followers: TwitterFollowerGraph = Field(default_factory=TwitterFollowerGraph)
    muted_users: Set[str] = Field(default_factory=set)
    blocked_users: Set[str] = Field(default_factory=set)

    def ensure_not_blocked(self, user_id: str) -> None:
        if user_id in self.blocked_users:
            raise ValueError(f"Interactions with blocked user {user_id} are not allowed.")


class TwitterDB(BaseModel):
    """Top-level datamodel combining the managed account with any cached public data."""

    account: TwitterAccount
    other_profiles: Dict[str, TwitterProfile] = Field(default_factory=dict)
    public_timeline: TwitterTimeline = Field(default_factory=TwitterTimeline)

    def resolve_profile(self, user_id: Optional[str]) -> TwitterProfile:
        if user_id is None or user_id == self.account.profile.user_id:
            return self.account.profile
        if user_id in self.other_profiles:
            return self.other_profiles[user_id]
        raise KeyError(f"Unknown profile {user_id}")

    def combined_timeline(self) -> TwitterTimeline:
        """Return a synthetic timeline with both personal and public tweets."""
        merged = TwitterTimeline(tweets=dict(self.public_timeline.tweets))
        merged.tweets.update(self.account.timeline.tweets)
        return merged
