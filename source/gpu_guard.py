"""Pure decision logic for a reserved GPU. Never opens a device or launches a process."""

import math
from dataclasses import dataclass


def number(value):
    if type(value) not in (float, int):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


@dataclass(frozen=True)
class Sample:
    device: str
    at: float
    free_mib: int | None
    temperature: float | None
    power: str
    idle: bool


class Guard:
    """One exclusive local job. A sample alone cannot grant a reservation."""

    def __init__(self, reserve_mib, limit, cooldown, max_age):
        if not (
            type(reserve_mib) is int
            and reserve_mib > 0
            and number(limit)
            and 0 < limit <= 85
            and number(cooldown)
            and cooldown > 0
            and number(max_age)
            and max_age > 0
        ):
            raise ValueError("Invalid GPU policy.")
        self.reserve, self.limit, self.cooldown, self.max_age = (
            reserve_mib,
            limit,
            cooldown,
            max_age,
        )
        self.owner = None
        self.device = None
        self.state = "idle"
        self.seen = set()
        self.last = None
        self.until = 0

    def _valid(self, sample, now):
        return (
            isinstance(sample, Sample)
            and number(now)
            and number(sample.at)
            and 0 <= now - sample.at <= self.max_age
            and (self.last is None or sample.at > self.last)
            and sample.temperature is not None
            and number(sample.temperature)
            and 0 < sample.temperature < self.limit
            and type(sample.free_mib) is int
            and sample.free_mib >= self.reserve
            and sample.power == "ac"
        )

    def acquire(self, job, device, samples, now, required_mib, reserved):
        if (
            self.owner is not None
            or not isinstance(samples, (list, tuple))
            or reserved is not True
            or not isinstance(job, str)
            or not job
            or job in self.seen
            or not isinstance(device, str)
            or not device
            or type(required_mib) is not int
            or required_mib <= 0
            or not number(now)
            or now < self.until
        ):
            return False
        selected = [s for s in samples if isinstance(s, Sample) and s.device == device]
        if len(selected) != 1 or not self._valid(selected[0], now):
            return False
        sample = selected[0]
        if (
            sample.idle is not True
            or sample.free_mib is None
            or sample.free_mib < required_mib + self.reserve
        ):
            return False
        self.seen.add(job)
        self.owner, self.device, self.last, self.state = job, device, sample.at, "running"
        return True

    def observe(self, job, sample, now):
        if self.owner is None or job != self.owner or self.state != "running":
            return False
        if not self._valid(sample, now) or sample.device != self.device:
            self.state = "stopping"
            return False
        self.last = sample.at
        return True

    def cancel(self, job):
        if self.owner is None or self.owner != job or self.state != "running":
            return False
        self.state = "stopping"
        return True

    def release(self, job, sample, now):
        if (
            self.owner is None
            or self.owner != job
            or self.state != "stopping"
            or not self._valid(sample, now)
            or sample.device != self.device
            or sample.idle is not True
        ):
            return False
        self.owner = self.device = None
        self.state = "cooldown"
        self.until = now + self.cooldown
        self.last = sample.at
        return True
