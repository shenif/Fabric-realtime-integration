"""Checks that the simulator's expected counts match what is in its events.

The parsing here repeats the rules in 01_setup.kql, but it does not run KQL.
"""
import json
import unittest
from datetime import datetime

from simulator import Simulator, send_batch


def parse(event):
    """Return (transaction id, revision, location), or None if rejected."""
    try:
        if event.get("SRC_SYS") == "GEN1":
            key, revision, location = event["TXN_ID"], int(event["REV"]), "Office A"
            float(event["AMT"])
            datetime.strptime(event["TXN_DT"], "%m/%d/%Y %H:%M:%S")
        else:
            key, revision, location = event["transactionId"], event["version"], "Office B"
            float(event["amount"]["value"])
            datetime.strptime(event["occurredAt"], "%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return None
    return (key, revision, location) if key else None


class FakeBatch(list):
    def add(self, item):
        if len(self) == 3:
            raise ValueError("full")
        self.append(item)


class FakeProducer:
    def __init__(self):
        self.sent = []

    def create_batch(self):
        return FakeBatch()

    def send_batch(self, batch):
        self.sent.extend(batch)


class SimulatorTests(unittest.TestCase):
    def test_expected_counts_match_events(self):
        for seed in range(20):
            with self.subTest(seed=seed):
                simulator = Simulator(seed=seed)
                events = [json.loads(json.dumps(simulator.next_event())) for _ in range(2000)]
                parsed = [parse(event) for event in events]
                good = [row for row in parsed if row]
                latest = {key: location for key, _, location in good}
                locations = list(latest.values())
                stats = simulator.stats

                self.assertEqual(len(events), stats["sent"])
                self.assertEqual(parsed.count(None), stats["rejected"])
                self.assertEqual(len(good) - len(set(good)), stats["duplicates"])
                self.assertEqual(locations.count("Office A"), stats["gen1_transactions"])
                self.assertEqual(locations.count("Office B"), stats["gen2_transactions"])
                for key in ("duplicates", "rejected", "late", "revisions"):
                    self.assertGreater(stats[key], 0)

    def test_no_events_lost_when_a_batch_fills_up(self):
        producer = FakeProducer()
        events = [{"n": n} for n in range(10)]
        send_batch(producer, str, events)
        self.assertEqual([json.loads(item) for item in producer.sent], events)


if __name__ == "__main__":
    unittest.main()
