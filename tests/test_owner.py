import pytest
from owner import GRACE_SECONDS, Owner


@pytest.fixture
def now():
    return [100.0]


@pytest.fixture
def owner(now):
    return Owner(clock=lambda: now[0])


def test_only_one_page_controls_the_coach(owner):
    assert owner.claim("s1", "laptop")
    assert not owner.claim("s2", "other")
    assert owner.owns("s1") and not owner.owns("s2")


def test_short_disconnect_keeps_control(owner, now):
    owner.claim("s1", "laptop")
    owner.disconnect("s1")
    now[0] += GRACE_SECONDS - 1
    assert not owner.release_if_lost(keep=True)
    assert not owner.claim("s2", "other")
    assert owner.claim("s3", "laptop") and owner.owns("s3")
    now[0] += GRACE_SECONDS * 2
    assert not owner.release_if_lost(keep=True)


def test_long_disconnect_gives_up_control(owner, now):
    owner.claim("s1", "laptop")
    owner.disconnect("s1")
    now[0] += GRACE_SECONDS + 1
    assert owner.release_if_lost(keep=True)
    assert owner.claim("s2", "other")


def test_idle_page_is_released_at_once(owner):
    owner.claim("s1", "laptop")
    owner.disconnect("s1")
    assert owner.release_if_lost(keep=False)


def test_late_disconnect_of_old_connection_is_ignored(owner):
    owner.claim("old", "laptop")
    assert owner.claim("new", "laptop")
    owner.disconnect("old")
    assert owner.owns("new")
    assert not owner.release_if_lost(keep=False)
