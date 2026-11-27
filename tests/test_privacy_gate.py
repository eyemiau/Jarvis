from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from jarvis.core.privacy import PrivacyController
from jarvis.storage.writer import DatabaseWriter
from jarvis.tracking.collector import ActivityCollector, SyntheticAdapter
from jarvis.tracking.privacy import Observation, Policy, PrivacyGate


class CountedAdapter(SyntheticAdapter):
    def __init__(self):
        super().__init__()
        self.identities = 0
        self.titles = 0

    def foreground(self):
        self.identities += 1
        return super().foreground()

    def title_for(self, ref):
        self.titles += 1
        return super().title_for(ref)


@pytest.mark.parametrize("app_id", ["demo.exe", "DEMO.EXE", "  DeMo.ExE  "])
@pytest.mark.parametrize("rule", ["demo.exe", "  DEMO.EXE "])
def test_direct_publish_blocks_excluded_app(rule, app_id):
    gate = PrivacyGate()
    gate.configure(Policy(consent=True, exclusions=frozenset({rule})), True)
    assert not gate.publish(Observation(gate.begin(), app_id, None))
    assert not gate.deliver(lambda event: pytest.fail("Excluded observation delivered"))


def test_direct_publish_delivers_canonical_identifier():
    gate = PrivacyGate()
    gate.configure(Policy(consent=True, titles=True), True)
    generation = gate.begin()
    assert gate.publish(Observation(generation, "  OtHeR.ExE ", "synthetic"))
    received = []
    assert gate.deliver(received.append)
    assert received == [Observation(generation, "other.exe", "synthetic")]


@pytest.mark.parametrize(
    "app_id", ["", "  ", "bad\x00id", "demo.exe\n", "x" * 257, None, 42, []]
)
def test_direct_publish_rejects_invalid_identifiers(app_id):
    gate = PrivacyGate()
    gate.configure(Policy(consent=True), True)
    assert not gate.publish(Observation(gate.begin(), app_id, None))
    assert not gate.deliver(lambda event: pytest.fail("Invalid observation delivered"))


def test_policy_rejects_invalid_exclusion():
    with pytest.raises(ValueError):
        Policy(consent=True, exclusions=frozenset({"demo.exe", " "}))


def test_revoke_requires_fresh_title_permission_after_restart(tmp_path):
    path = tmp_path / "settings.db"
    controller = PrivacyController(DatabaseWriter(path))
    try:
        controller.command("exclude", "other.exe")
        controller.command("grant")
        controller.command("enable")
        controller.command("titles_on")
        for command in ("pause", "enable", "private_on", "private_off"):
            controller.command(command)
            assert controller.policy.consent and controller.policy.titles
            assert controller.policy.exclusions == {"other.exe"}
        controller.command("enable")
        controller.command("revoke")
        assert (
            not controller.enabled
            and not controller.policy.consent
            and not controller.policy.titles
        )
        assert controller.policy.exclusions == {"other.exe"}
    finally:
        controller.close()

    controller = PrivacyController(DatabaseWriter(path))
    try:
        assert not controller.policy.consent and not controller.policy.titles
        controller.command("grant")
        controller.command("enable")
        assert controller.policy.exclusions == {"other.exe"}
        adapter = CountedAdapter()
        collector = ActivityCollector(controller.gate, adapter)
        received = []
        assert collector.sample() and controller.gate.deliver(received.append)
        assert received[-1].title is None and adapter.titles == 0
        controller.command("titles_on")
        assert collector.sample() and controller.gate.deliver(received.append)
        assert received[-1].title and adapter.titles == 1
    finally:
        controller.close()


def test_opt_in_and_separate_title_permission(tmp_path):
    controller = PrivacyController(DatabaseWriter(tmp_path / "settings.db"))
    adapter = CountedAdapter()
    collector = ActivityCollector(controller.gate, adapter)
    received = []
    try:
        controller.command("enable")
        assert not collector.sample()
        controller.command("grant")
        assert not collector.sample() and adapter.identities == 0
        controller.command("enable")
        assert collector.sample() and controller.gate.deliver(received.append)
        assert received[-1].title is None and adapter.titles == 0
        controller.command("titles_on")
        assert collector.sample() and controller.gate.deliver(received.append)
        assert received[-1].title and adapter.titles == 1
        controller.command("exclude", "  DEMO.EXE ")
        assert not collector.sample() and adapter.titles == 1
    finally:
        controller.close()


@pytest.mark.parametrize("restriction", ["pause", "private_on", "revoke", "exclude"])
def test_delayed_stages_never_inherit_new_permission(tmp_path, restriction):
    controller = PrivacyController(DatabaseWriter(tmp_path / "settings.db"))
    adapter = CountedAdapter()
    gate = controller.gate
    try:
        for command in ("grant", "enable", "titles_on"):
            controller.command(command)
        generation = gate.begin()
        window = gate.identify(generation, adapter)
        delayed = gate.observe(window, adapter)
        assert gate.publish(delayed)
        controller.command(restriction, window.ref.app_id)
        collector = ActivityCollector(gate, adapter)
        assert not collector.sample()
        if restriction == "exclude":
            assert adapter.identities == 2
            controller.command("include", window.ref.app_id)
        else:
            assert adapter.identities == 1
            if restriction == "private_on":
                controller.command("private_off")
            if restriction == "revoke":
                controller.command("grant")
            assert not collector.sample()
            controller.command("enable")
        calls = adapter.identities, adapter.titles
        assert gate.identify(generation, adapter) is None
        assert gate.observe(window, adapter) is None
        assert (adapter.identities, adapter.titles) == calls
        assert not gate.publish(delayed)
        received = []
        assert not gate.deliver(received.append)
        assert collector.sample() and gate.deliver(received.append)
        assert len(received) == 1 and received[0].generation != generation
    finally:
        controller.close()


def test_window_switch_even_with_same_identifier_discards_title():
    gate = PrivacyGate()
    gate.configure(Policy(consent=True, titles=True), True)
    adapter = SyntheticAdapter()
    generation = gate.begin()
    first = gate.identify(generation, adapter)
    adapter.switch("private.exe", "forbidden")
    assert gate.observe(first, adapter) is None
    adapter.switch(first.ref.app_id, "different lifetime")
    assert gate.observe(first, adapter) is None


@pytest.mark.parametrize("stage", ["identity", "title", "receiver"])
def test_barrier_acknowledgement_waits_for_inflight_access(stage):
    gate = PrivacyGate()
    policy = Policy(consent=True, titles=True)
    gate.configure(policy, True)
    inside, release, restricting = Event(), Event(), Event()

    def wait_inside():
        inside.set()
        assert release.wait(3)

    class SlowAdapter(SyntheticAdapter):
        def foreground(self):
            if stage == "identity":
                wait_inside()
            return super().foreground()

        def title_for(self, ref):
            if stage == "title":
                wait_inside()
            return super().title_for(ref)

    collector = ActivityCollector(gate, SlowAdapter())

    def pipeline():
        collector.sample()
        gate.deliver(lambda event: wait_inside() if stage == "receiver" else None)

    def pause():
        restricting.set()
        gate.configure(policy, False)

    with ThreadPoolExecutor(max_workers=2) as threads:
        observation = threads.submit(pipeline)
        assert inside.wait(3)
        barrier = threads.submit(pause)
        try:
            assert restricting.wait(3)
            with pytest.raises(TimeoutError):
                barrier.result(timeout=0.05)
        finally:
            release.set()
        barrier.result(timeout=3)
        observation.result(timeout=3)
    assert gate.begin() is None and not gate.deliver(lambda event: pytest.fail())


def test_queue_is_bounded_and_pause_discards_backlog():
    gate = PrivacyGate()
    policy = Policy(consent=True)
    gate.configure(policy, True)
    collector = ActivityCollector(gate, SyntheticAdapter())
    assert all(collector.sample() for _ in range(32))
    assert not collector.sample()
    gate.configure(policy, False)
    gate.configure(policy, True)
    assert not gate.deliver(lambda event: pytest.fail())
