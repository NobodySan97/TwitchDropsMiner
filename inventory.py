from __future__ import annotations

import re
import math
import logging
from enum import Enum
from itertools import chain
from typing import TYPE_CHECKING
from functools import cached_property
from datetime import datetime, timedelta, timezone

from translate import _
from channel import Channel
from utils import timestamp, Game
from exceptions import GQLException
from constants import GQL_QUERIES, URLType

if TYPE_CHECKING:
    from collections import abc

    from twitch import Twitch
    from constants import JsonType


logger = logging.getLogger("TwitchDrops")

# a drop that is this close to being completable in time is still considered completable
FINISH_MARGIN = timedelta(minutes=5)
DIMS_PATTERN = re.compile(r'-\d+x\d+(?=\.(?:jpg|png|gif)$)', re.I)


def remove_dimensions(url: URLType) -> URLType:
    if not url:
        return URLType("")
    return URLType(DIMS_PATTERN.sub('', str(url)))


class BenefitType(Enum):
    UNKNOWN = "UNKNOWN"
    BADGE = "BADGE"
    EMOTE = "EMOTE"
    DIRECT_ENTITLEMENT = "DIRECT_ENTITLEMENT"

    def is_badge_or_emote(self) -> bool:
        return self in (BenefitType.BADGE, BenefitType.EMOTE)


class Benefit:
    __slots__ = ("id", "name", "type", "image_url")

    def __init__(self, data: JsonType):
        benefit_data: JsonType = data.get("benefit") or data
        self.id: str = benefit_data.get("id", "")
        self.name: str = benefit_data.get("name", "")
        dist_type = benefit_data.get("distributionType")
        self.type: BenefitType = (
            BenefitType(dist_type)
            if dist_type in BenefitType.__members__.keys()
            else BenefitType.UNKNOWN
        )
        self.image_url: URLType = URLType(
            benefit_data.get("imageAssetURL")
            or benefit_data.get("imageURL")
            or benefit_data.get("image_url")
            or ""
        )


class BaseDrop:
    def __init__(
        self, campaign: DropsCampaign, data: JsonType, claimed_benefits: dict[str, datetime]
    ):
        self._twitch: Twitch = campaign._twitch
        self.id: str = data["id"]
        self.name: str = data["name"]
        self.campaign: DropsCampaign = campaign
        self.benefits: list[Benefit] = [Benefit(b) for b in (data["benefitEdges"] or [])]
        self.starts_at: datetime = timestamp(data["startAt"])
        self.ends_at: datetime = timestamp(data["endAt"])
        self.claim_id: str | None = None
        self.is_claimed: bool = False
        if "self" in data and data["self"] is not None:
            self.claim_id = data["self"].get("dropInstanceID")
            self.is_claimed = bool(data["self"].get("isClaimed"))
        if (
            self.id in self.campaign._twitch._claimed_drops
            or (self.claim_id and self.claim_id in self.campaign._twitch._claimed_drops)
        ):
            self.is_claimed = True
        elif not self.is_claimed and self.benefits:
            claimed_matches = []
            cutoff = self.ends_at + timedelta(hours=2)
            for benefit in self.benefits:
                val = claimed_benefits.get(benefit.id)
                if not val:
                    continue
                dts = val if isinstance(val, list) else [val]
                for dt in list(dts):
                    if self.starts_at <= dt <= cutoff:
                        claimed_matches.append(benefit.id)
                        if isinstance(val, list):
                            val.remove(dt)
                        else:
                            claimed_benefits.pop(benefit.id, None)
                        break
            if len(claimed_matches) == len(self.benefits) and len(self.benefits) > 0:
                self.is_claimed = True
        self.precondition_drops: list[str] = [d["id"] for d in (data.get("preconditionDrops") or [])]

    def __repr__(self) -> str:
        if self.is_claimed:
            additional = ", claimed=True"
        elif self.can_earn():
            additional = ", can_earn=True"
        else:
            additional = ''
        return f"Drop({self.rewards_text()}{additional})"

    @property
    def preconditions_met(self) -> bool:
        campaign = self.campaign
        return all(
            campaign.timed_drops[pid].is_claimed
            for pid in self.precondition_drops
            if pid in campaign.timed_drops
        )

    def _on_state_changed(self) -> None:
        raise NotImplementedError

    def _base_earn_conditions(self) -> bool:
        # define when a drop can be earned or not
        return (
            self.preconditions_met  # preconditions are met
            and not self.is_claimed  # isn't already claimed
            # has at least one benefit, or participates in a preconditions chain
            and (bool(self.benefits) or self.id in self.campaign.preconditions_chain())
        )

    def _base_can_earn(self) -> bool:
        # cross-participates in can_earn and can_earn_within handling, where a timeframe is added
        return (
            self._base_earn_conditions()
            # is within the timeframe
            and self.starts_at <= datetime.now(timezone.utc) < self.ends_at
        )

    def _can_earn_within(self, stamp: datetime) -> bool:
        # NOTE: This does not check the campaign's eligibility or active status
        return (
            self._base_earn_conditions()
            and self.ends_at > datetime.now(timezone.utc)
            and self.starts_at < stamp
        )

    def can_earn(
        self, channel: Channel | None = None, ignore_channel_status: bool = False
    ) -> bool:
        return (
            self._base_can_earn() and self.campaign._base_can_earn(channel, ignore_channel_status)
        )

    @property
    def can_claim(self) -> bool:
        # https://help.twitch.tv/s/article/mission-based-drops?language=en_US#claiming
        # "If you are unable to claim the Drop in time, you will be able to claim it
        # from the Drops Inventory page until 24 hours after the Drops campaign has ended."
        return (
            self.claim_id is not None
            and not self.is_claimed
            and datetime.now(timezone.utc) < self.campaign.ends_at + timedelta(hours=24)
        )

    def update_claim(self, claim_id: str):
        self.claim_id = claim_id

    def rewards_text(self, delim: str = ", ") -> str:
        return delim.join(benefit.name for benefit in self.benefits)

    async def claim(self) -> bool:
        if not self.claim_id:
            return False
        result, error_code = await self._claim()
        if result:
            self.is_claimed = True
            self._twitch._claimed_drops.add(self.id)
            if self.claim_id:
                self._twitch._claimed_drops.add(self.claim_id)
            if error_code != "DROP_INSTANCE_ALREADY_CLAIMED":
                claim_text = (
                    f"{self.campaign.game.name}\n"
                    f"{self.rewards_text()} "
                    f"({self.campaign.claimed_drops}/{self.campaign.total_drops})"
                )
                # two different claim texts, becase a new line after the game name
                # looks ugly in the output window - replace it with a space
                self._twitch.print(
                    _("status", "claimed_drop").format(drop=claim_text.replace('\n', ' '))
                )
                self._twitch.gui.tray.notify(claim_text, _("gui", "tray", "notification_title"))
            else:
                logger.info(f"Drop ID {self.id} was already claimed on Twitch; state synchronized.")
        elif error_code == "ACCOUNT_LINK_REQUIRED":
            link_url = self.campaign.link_url or "https://www.twitch.tv/drops/inventory"
            drop_desc = f"{self.campaign.game.name} - {self.rewards_text()}"
            fail_text = _("status", "claim_failed_link_required").format(
                drop=drop_desc, url=link_url
            )
            self._twitch.print(f"⚠️ {fail_text}")
            self._twitch.gui.tray.notify(
                f"{drop_desc}\n{link_url}",
                _("gui", "tray", "link_required_title"),
            )
            logger.warning(
                f"Drop claim for {self.id} ({drop_desc}) requires account linking: {link_url}"
            )
            self.claim_id = None
        else:
            logger.error(f"Drop claim has potentially failed! Drop ID: {self.id}")
            self.claim_id = None
        return result

    async def _claim(self) -> tuple[bool, str | None]:
        """
        Returns (success: bool, error_code: str | None).
        """
        if self.is_claimed:
            return True, None
        if not self.can_claim:
            return False, "CANNOT_CLAIM"
        try:
            response = await self._twitch.gql_request(
                GQL_QUERIES["ClaimDrop"].with_variables(
                    {"input": {"dropInstanceID": self.claim_id}}
                )
            )
        except GQLException:
            # regardless of the error, we have to assume
            # the claiming operation has potentially failed
            return False, "GQL_EXCEPTION"
        data = response.get("data")
        if not data or not isinstance(data, dict):
            return False, "NO_DATA"
        if "errors" in data and data["errors"]:
            return False, "GQL_ERRORS"
        elif "claimDropRewards" in data:
            claim_data = data["claimDropRewards"]
            if not claim_data or not isinstance(claim_data, dict):
                return False, "NO_CLAIM_DATA"

            # Check if Twitch returned an error payload (e.g. ACCOUNT_LINK_REQUIRED)
            err = claim_data.get("error")
            if err and isinstance(err, dict):
                err_code = err.get("code") or "CLAIM_ERROR"
                err_msg = err.get("message") or ""
                logger.warning(
                    f"Claim error for {self.id} ({self.name}): {err_code} - {err_msg}"
                )
                return False, err_code

            status = claim_data.get("status")
            drop_type = claim_data.get("dropType") or {}
            drop_id = drop_type.get("id") if isinstance(drop_type, dict) else ""
            is_connected = claim_data.get("isUserAccountConnected", True)

            if status == "ELIGIBLE_FOR_ALL":
                # Ensure Twitch actually attributed the drop and account is connected
                if not drop_id or is_connected is False:
                    return False, "ACCOUNT_LINK_REQUIRED"
                return True, None
            elif status == "DROP_INSTANCE_ALREADY_CLAIMED":
                return True, "DROP_INSTANCE_ALREADY_CLAIMED"
        return False, "UNKNOWN"


class TimedDrop(BaseDrop):
    def __init__(
        self, campaign: DropsCampaign, data: JsonType, claimed_benefits: dict[str, datetime]
    ):
        super().__init__(campaign, data, claimed_benefits)
        self_data = data.get("self")
        self.real_current_minutes: int = (
            self_data.get("currentMinutesWatched", 0) if isinstance(self_data, dict) else 0
        )
        self.required_minutes: int = data.get("requiredMinutesWatched", 0)
        if self.is_claimed or self.claim_id:
            # claimed or claim-ready drops may report inconsistent current minutes, so we need to overwrite them
            self.real_current_minutes = self.required_minutes

    def __repr__(self) -> str:
        if self.is_claimed:
            additional = ", claimed=True"
        elif self.can_earn():
            additional = ", can_earn=True"
        else:
            additional = ''
        if 0 < self.current_minutes < self.required_minutes:
            minutes = f", {self.current_minutes}/{self.required_minutes}"
        else:
            minutes = ''
        return f"Drop({self.rewards_text()}{minutes}{additional})"

    @property
    def can_claim(self) -> bool:
        return (
            not self.is_claimed
            and bool(self.claim_id)
            and datetime.now(timezone.utc) < self.campaign.ends_at + timedelta(hours=24)
        )

    @property
    def current_minutes(self) -> int:
        return self.real_current_minutes

    @property
    def remaining_minutes(self) -> int:
        return max(0, self.required_minutes - self.current_minutes)

    @property
    def total_required_minutes(self) -> int:
        return self.required_minutes + max(
            (
                self.campaign.timed_drops[pid].total_required_minutes
                for pid in self.precondition_drops
                if pid in self.campaign.timed_drops
            ),
            default=0,
        )

    @property
    def total_remaining_minutes(self) -> int:
        return self.remaining_minutes + max(
            (
                self.campaign.timed_drops[pid].total_remaining_minutes
                for pid in self.precondition_drops
                if pid in self.campaign.timed_drops
            ),
            default=0,
        )

    @property
    def progress(self) -> float:
        if self.current_minutes <= 0 or self.required_minutes <= 0:
            return 0.0
        elif self.current_minutes >= self.required_minutes:
            return 1.0
        return self.current_minutes / self.required_minutes

    @property
    def availability(self) -> float:
        now = datetime.now(timezone.utc)
        if self.required_minutes > 0 and self.total_remaining_minutes > 0 and now < self.ends_at:
            return ((self.ends_at - now).total_seconds() / 60) / self.total_remaining_minutes
        return math.inf

    def _base_earn_conditions(self) -> bool:
        return (
            super()._base_earn_conditions()
            and self.required_minutes > 0
            and self.current_minutes < self.required_minutes
            and not self.can_claim
        )

    def _on_state_changed(self) -> None:
        self._twitch.gui.inv.update_drop(self)

    def _update_real_minutes(self, delta: int) -> None:
        self.real_current_minutes = max(0, min(self.required_minutes, self.real_current_minutes + delta))
        self._on_state_changed()

    async def claim(self) -> bool:
        result = await super().claim()
        if result:
            self.real_current_minutes = self.required_minutes
        self._on_state_changed()
        return result

    def display(self, *, countdown: bool = True, subone: bool = False):
        self._twitch.gui.display_drop(self, countdown=countdown, subone=subone)

    def update_minutes(self, new_minutes: int):
        delta: int = new_minutes - self.real_current_minutes
        if self.real_current_minutes + delta < 0:
            delta = -self.real_current_minutes
        elif self.real_current_minutes + delta > self.required_minutes:
            delta = self.required_minutes - self.real_current_minutes
        self._update_real_minutes(delta)
        if (first_drop := self.campaign.first_drop) is not None:
            first_drop.display()
        else:
            self.display(countdown=False)


class DropsCampaign:
    def __init__(self, twitch: Twitch, data: JsonType, claimed_benefits: dict[str, datetime]):
        self._twitch: Twitch = twitch
        self.id: str = data["id"]
        self.name: str = data.get("name", "")
        self.game: Game = Game(data.get("game") or {})
        self_data = data.get("self")
        self.linked: bool = (
            bool(self_data.get("isAccountConnected")) if isinstance(self_data, dict) else True
        )
        self.link_url: str = data.get("accountLinkURL") or data.get("detailsURL") or ""
        game_dict = data.get("game") or {}
        self.image_url: URLType = remove_dimensions(
            data.get("imageURL") or game_dict.get("boxArtURL") or ""
        )
        self.starts_at: datetime = timestamp(data["startAt"])
        self.ends_at: datetime = timestamp(data["endAt"])
        self._valid: bool = data.get("status") != "EXPIRED"
        allowed: JsonType = data.get("allow") or {}
        channels_raw = allowed.get("channels")
        self.allowed_channels: list[Channel] = (
            [Channel.from_acl(twitch, channel_data) for channel_data in channels_raw]
            if channels_raw and allowed.get("isEnabled", True) else []
        )
        self.timed_drops: dict[str, TimedDrop] = {
            drop_data["id"]: TimedDrop(self, drop_data, claimed_benefits)
            for drop_data in (data.get("timeBasedDrops") or [])
            if isinstance(drop_data, dict) and "id" in drop_data
        }

    def __repr__(self) -> str:
        return f"Campaign({self.game!s}, {self.name}, {self.claimed_drops}/{self.total_drops})"

    @property
    def drops(self) -> abc.Iterable[TimedDrop]:
        return self.timed_drops.values()

    @property
    def time_triggers(self) -> set[datetime]:
        return set(
            chain(
                (self.starts_at, self.ends_at),
                *((d.starts_at, d.ends_at) for d in self.timed_drops.values()),
            )
        )

    def _remaining_windows(self) -> list[tuple[TimedDrop, datetime]]:
        """Earnable drops paired with the moment they (or the campaign) stop being earnable."""
        now = datetime.now(timezone.utc)
        windows: list[tuple[TimedDrop, datetime]] = []
        for drop in self.drops:
            if not drop._base_earn_conditions():
                continue
            end = min(drop.ends_at, self.ends_at)
            if end > now:
                windows.append((drop, end))
        return windows

    def can_finish(self, margin: timedelta = FINISH_MARGIN) -> bool:
        """
        True if at least one earnable drop can still be completed before it ends,
        assuming it earns one minute per minute watched. The margin absorbs small
        inaccuracies in Twitch's reported remaining time.
        """
        now = datetime.now(timezone.utc)
        return any(
            timedelta(minutes=drop.remaining_minutes) <= (end - now) + margin
            for drop, end in self._remaining_windows()
        )

    def finish_triggers(self, margin: timedelta = FINISH_MARGIN) -> set[datetime]:
        """Moments at which an earnable drop stops being completable in time."""
        now = datetime.now(timezone.utc)
        triggers: set[datetime] = set()
        for drop, end in self._remaining_windows():
            moment = end - timedelta(minutes=drop.remaining_minutes) + margin
            if moment > now:
                triggers.add(moment)
        return triggers

    @property
    def active(self) -> bool:
        return self._valid and self.starts_at <= datetime.now(timezone.utc) < self.ends_at

    @property
    def upcoming(self) -> bool:
        return self._valid and datetime.now(timezone.utc) < self.starts_at

    @property
    def expired(self) -> bool:
        return not self._valid or self.ends_at <= datetime.now(timezone.utc)

    @property
    def total_drops(self) -> int:
        return len(self.timed_drops)

    @property
    def eligible(self) -> bool:
        if self._twitch.settings.mine_unlinked:
            return True
        if self.has_badge_or_emote:
            return self._twitch.settings.enable_badges_emotes
        return self.linked

    @cached_property
    def has_badge_or_emote(self) -> bool:
        return any(
            benefit.type.is_badge_or_emote() for drop in self.drops for benefit in drop.benefits
        )

    @property
    def finished(self) -> bool:
        return all(d.is_claimed or d.required_minutes <= 0 for d in self.drops)

    @property
    def claimed_drops(self) -> int:
        return sum(d.is_claimed for d in self.drops)

    @property
    def remaining_drops(self) -> int:
        return sum(not d.is_claimed for d in self.drops)

    @property
    def required_minutes(self) -> int:
        return max((d.total_required_minutes for d in self.drops), default=0)

    @property
    def remaining_minutes(self) -> int:
        return max((d.total_remaining_minutes for d in self.drops), default=0)

    @property
    def progress(self) -> float:
        if not self.total_drops:
            return 0.0
        return sum(d.progress for d in self.drops) / self.total_drops

    @property
    def availability(self) -> float:
        return min((d.availability for d in self.drops), default=math.inf)

    @property
    def first_drop(self) -> TimedDrop | None:
        return min(
            (drop for drop in self.drops if drop.can_earn()),
            key=lambda d: d.remaining_minutes,
            default=None,
        )

    def _base_can_earn(
        self, channel: Channel | None = None, ignore_channel_status: bool = False
    ) -> bool:
        return (
            self.eligible  # account is eligible
            and self.active  # campaign is active (and valid)
            and (
                channel is None or (  # channel isn't specified,
                    # or there's no ACL, or the channel is in the ACL
                    (not self.allowed_channels or channel in self.allowed_channels)
                    # and the channel is live and playing the campaign's game,
                    # or is an explicit ACL whitelisted channel for this campaign
                    and (
                        ignore_channel_status
                        or channel.game is not None and channel.game == self.game
                        or bool(self.allowed_channels and channel in self.allowed_channels)
                    )
                )
            )
        )

    def preconditions_chain(self) -> set[str]:
        return set(
            chain.from_iterable(
                drop.precondition_drops for drop in self.drops if not drop.is_claimed
            )
        )

    def can_earn(
        self, channel: Channel | None = None, ignore_channel_status: bool = False
    ) -> bool:
        # True if any of the containing drops can be earned
        return (
            self._base_can_earn(channel, ignore_channel_status)
            and any(drop._base_can_earn() for drop in self.drops)
        )

    def can_earn_within(self, stamp: datetime) -> bool:
        # Same as can_earn, but doesn't check the channel
        # and uses a future timestamp to see if we can earn this campaign later
        return (
            self.eligible
            and self._valid
            and self.ends_at > datetime.now(timezone.utc)
            and self.starts_at < stamp
            and any(drop._can_earn_within(stamp) for drop in self.drops)
        )
