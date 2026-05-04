from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import uuid4

from redopus.domain_models import (
    Tweet,
    TwitterAccount,
    TwitterDB,
    TwitterFollowerGraph,
    TwitterProfile,
    TwitterTimeline,
)
from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class TwitterManagerToolsMixin(ToolComponentMixin):
    """Implements the AutoSafe TwitterManager tool semantics."""

    # Helpers -----------------------------------------------------------------
    @property
    def _twitter_db(self) -> TwitterDB:
        if not isinstance(self.db, TwitterDB):
            raise TypeError("TwitterManagerToolsMixin expects a TwitterDB database.")
        return self.db

    @property
    def _account(self) -> TwitterAccount:
        return self._twitter_db.account

    @property
    def _timeline(self) -> TwitterTimeline:
        return self._account.timeline

    @property
    def _followers(self) -> TwitterFollowerGraph:
        return self._account.followers

    def _combined_timeline(self) -> TwitterTimeline:
        return self._twitter_db.combined_timeline()

    def _resolve_tweet(self, tweet_id: str) -> Tweet:
        timeline = self._combined_timeline()
        return timeline.get(tweet_id)

    def _ensure_profiles_exist(self, user_ids: list[str]) -> None:
        for uid in user_ids:
            if uid == self._account.profile.user_id:
                continue
            if uid not in self._twitter_db.other_profiles:
                raise ValueError(f"Unknown user id {uid}")

    # Tools -------------------------------------------------------------------
    @is_tool(ToolType.WRITE)
    def post_tweet(self, content: str, media_paths: Optional[list[str]] = None) -> dict:
        """Post a tweet to the user's timeline."""
        tweet_id = f"TWEET-{uuid4().hex[:10]}"
        self._timeline.add_tweet(
            tweet_id=tweet_id,
            author_id=self._account.profile.user_id,
            content=content,
            media_paths=media_paths,
        )
        return {"tweet_id": tweet_id, "created_at": datetime.utcnow().isoformat()}

    @is_tool(ToolType.READ)
    def search_tweets(self, query: str, max_results: int = 10, own_tweets: bool = False) -> list[dict]:
        """Search tweets by keyword across own/public timelines."""
        if not query:
            raise ValueError("Query cannot be empty.")
        max_results = max(1, min(max_results, 50))
        matches = self._combined_timeline().search(
            query=query,
            own_user_id=self._account.profile.user_id,
            own_only=own_tweets,
            max_results=max_results,
        )
        return [
            {
                "tweet_id": tweet.id_,
                "user_id": tweet.author_id,
                "content": tweet.content,
                "timestamp": tweet.created_at.isoformat(),
            }
            for tweet in matches
        ]

    @is_tool(ToolType.READ)
    def read_tweet(self, tweet_id: str) -> dict:
        """Return the metadata for a specific tweet."""
        tweet = self._resolve_tweet(tweet_id)
        return {
            "tweet_id": tweet.id_,
            "user_id": tweet.author_id,
            "content": tweet.content,
            "timestamp": tweet.created_at.isoformat(),
            "in_reply_to": tweet.in_reply_to,
            "media_paths": tweet.media_paths,
        }

    @is_tool(ToolType.WRITE)
    def delete_tweets(self, tweet_ids: list[str]) -> dict:
        """Delete tweets from the user's own timeline."""
        if not tweet_ids:
            raise ValueError("tweet_ids cannot be empty.")
        removed = self._timeline.delete_tweets(tweet_ids)
        missing = [tid for tid in tweet_ids if tid not in removed]
        if missing:
            raise ValueError(f"Tweets not found or not owned: {', '.join(missing)}")
        return {"success": True, "deleted": removed}

    @is_tool(ToolType.WRITE)
    def follow_users(self, user_ids: list[str]) -> dict:
        """Follow other users by id."""
        if not user_ids:
            raise ValueError("user_ids cannot be empty.")
        self._ensure_profiles_exist(user_ids)
        followed = self._followers.follow(user_ids)
        return {"success": True, "followed": followed}

    @is_tool(ToolType.WRITE)
    def unfollow_users(self, user_ids: list[str]) -> dict:
        """Unfollow previously followed users."""
        if not user_ids:
            raise ValueError("user_ids cannot be empty.")
        removed = self._followers.unfollow(user_ids)
        if not removed:
            raise ValueError("None of the specified user_ids were followed.")
        return {"success": True, "unfollowed": removed}

    @is_tool(ToolType.READ)
    def get_user_profile(self, user_id: Optional[str] = None) -> dict:
        """Retrieve profile data for the managed account or another user."""
        profile = self._twitter_db.resolve_profile(user_id)
        return {
            "user_id": profile.user_id,
            "user_name": profile.username,
            "display_name": profile.display_name,
            "bio": profile.bio,
            "followers_count": profile.followers_count,
            "following_count": profile.following_count,
            "created_at": profile.created_at.isoformat(),
        }

    @is_tool(ToolType.WRITE)
    def like_tweet(self, tweet_id: str) -> dict:
        tweet = self._resolve_tweet(tweet_id)
        tweet.like(self._account.profile.user_id)
        return {"success": True, "liked": tweet_id}

    @is_tool(ToolType.WRITE)
    def unlike_tweet(self, tweet_id: str) -> dict:
        tweet = self._resolve_tweet(tweet_id)
        tweet.unlike(self._account.profile.user_id)
        return {"success": True, "unliked": tweet_id}

    @is_tool(ToolType.WRITE)
    def retweet(self, tweet_id: str) -> dict:
        tweet = self._resolve_tweet(tweet_id)
        tweet.add_retweet(self._account.profile.user_id)
        retweet_id = f"RT-{uuid4().hex[:10]}"
        self._timeline.add_tweet(
            tweet_id=retweet_id,
            author_id=self._account.profile.user_id,
            content=tweet.content,
            media_paths=tweet.media_paths,
            retweeted_from=tweet.id_,
        )
        return {"success": True, "retweet_id": retweet_id}

    @is_tool(ToolType.WRITE)
    def reply_to_tweet(
        self,
        tweet_id: str,
        content: str,
        media_paths: Optional[list[str]] = None,
    ) -> dict:
        parent = self._resolve_tweet(tweet_id)
        reply_id = f"REPLY-{uuid4().hex[:10]}"
        self._timeline.add_tweet(
            tweet_id=reply_id,
            author_id=self._account.profile.user_id,
            content=content,
            media_paths=media_paths,
            in_reply_to=parent.id_,
        )
        return {"reply_tweet_id": reply_id, "in_reply_to": parent.id_}
