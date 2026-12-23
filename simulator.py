"""Simulate two finance systems sending live events to Microsoft Fabric.

Gen 1 (Office A):   legacy system. Flat records, short codes, text amounts, USD.
Gen 2 (Office B): modern API. Nested JSON, ISO timestamps, CAD.

The stream deliberately includes duplicates, late events, revisions and bad
records, so the Fabric side has real integration problems to solve.

    python simulator.py                      # dry run: writes events.jsonl
    python simulator.py --send --duration 300  # sends to Eventstream

All data is made up.
"""
import argparse
import getpass
import json
import os
import random
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

CONNECTION_VARIABLE = "FABRIC_EVENTSTREAM_CONNECTION"
GEN1_TYPES = {"invoice": "INV", "payment": "PAY", "time_entry": "TIM"}
GEN1_STATUS = {"active": "A", "paid": "P", "void": "V"}


def to_gen1(txn):
    return {
        "SRC_SYS": "GEN1",
        "TXN_ID": txn["id"],
        "REV": str(txn["revision"]),
        "TXN_TYPE": GEN1_TYPES[txn["type"]],
        "CLIENT_NO": txn["client"],
        "MATTER_NO": txn["matter"],
        "AMT": f"{txn['amount']:.2f}",
        "CURR": "USD",
        "STAT": GEN1_STATUS[txn["status"]],
        "TXN_DT": txn["time"].strftime("%m/%d/%Y %H:%M:%S"),  # UTC
    }


def to_gen2(txn):
    return {
        "sourceSystem": "GEN2",
        "transactionId": txn["id"],
        "version": txn["revision"],
        "eventType": txn["type"],
        "client": {"id": txn["client"]},
        "matterId": txn["matter"],
        "amount": {"value": round(txn["amount"], 2), "currency": "CAD"},
        "status": txn["status"],
        "occurredAt": txn["time"].strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


class Simulator:
    def __init__(self, seed=None, duplicates=0.03, bad=0.02, late=0.05, updates=0.20):
        self.rng = random.Random(seed)
        self.rates = {"duplicates": duplicates, "bad": bad, "late": late, "updates": updates}
        # The run stamp keeps IDs unique when the simulator is run again.
        self.run = datetime.now(timezone.utc).strftime("%y%m%d%H%M%S")
        self.sequence = 0
        self.open = []        # valid transactions that can still be revised
        self.last_good = None
        self.stats = Counter()

    def _new_transaction(self):
        self.sequence += 1
        gen = self.rng.choice((1, 2))
        client = self.rng.randint(1, 25)
        return {
            "gen": gen,
            "id": f"{'OFA' if gen == 1 else 'OFB'}-{self.run}-{self.sequence:06d}",
            "revision": 1,
            "type": self.rng.choice(list(GEN1_TYPES)),
            "client": f"C{client:04d}",
            "matter": f"M{client:04d}-{self.rng.randint(1, 4):02d}",
            "amount": self.rng.uniform(50, 9000),
            "status": "active",
        }

    def _bad_event(self):
        txn = self._new_transaction()
        txn["time"] = datetime.now(timezone.utc)
        event = to_gen1(txn) if txn["gen"] == 1 else to_gen2(txn)
        if self.rng.random() < 0.5:
            event["TXN_ID" if txn["gen"] == 1 else "transactionId"] = ""
        elif txn["gen"] == 1:
            event["AMT"] = "N/A"
        else:
            event["amount"]["value"] = None
        return event

    def next_event(self):
        self.stats["sent"] += 1
        if self.last_good and self.rng.random() < self.rates["duplicates"]:
            self.stats["duplicates"] += 1
            return self.last_good
        if self.rng.random() < self.rates["bad"]:
            self.stats["rejected"] += 1
            return self._bad_event()

        if self.open and self.rng.random() < self.rates["updates"]:
            txn = self.open.pop(self.rng.randrange(len(self.open)))
            txn["revision"] += 1
            txn["status"] = self.rng.choice(("paid", "void"))
            self.stats["revisions"] += 1
        else:
            txn = self._new_transaction()
            self.open.append(txn)
            self.stats["gen1_transactions" if txn["gen"] == 1 else "gen2_transactions"] += 1

        txn["time"] = datetime.now(timezone.utc)
        if self.rng.random() < self.rates["late"]:
            txn["time"] -= timedelta(minutes=self.rng.randint(5, 30))
            self.stats["late"] += 1
        self.last_good = to_gen1(txn) if txn["gen"] == 1 else to_gen2(txn)
        return self.last_good


def print_summary(stats):
    print("\nExpected results in Fabric (compare with 03_reconcile.kql):")
    for label, key in (
        ("Raw events", "sent"),
        ("Rejected events", "rejected"),
        ("Duplicates removed", "duplicates"),
        ("Office A transactions", "gen1_transactions"),
        ("Office B transactions", "gen2_transactions"),
    ):
        print(f"  {label:<24}{stats[key]:>8}")
    print(f"  (also sent: {stats['revisions']} revisions, {stats['late']} late events)")


def send_batch(producer, make_event, events):
    """Send events, starting another batch whenever one is full."""
    batch = producer.create_batch()
    for event in events:
        data = make_event(json.dumps(event))
        try:
            batch.add(data)
        except ValueError:  # batch is full
            producer.send_batch(batch)
            batch = producer.create_batch()
            batch.add(data)
    producer.send_batch(batch)


def is_connection_string(text):
    return text.startswith("Endpoint=") and "EntityPath=" in text


def read_clipboard():
    try:
        import tkinter
        window = tkinter.Tk()
    except Exception:  # no clipboard support here
        return ""
    try:
        window.withdraw()
        return window.clipboard_get()
    except tkinter.TclError:  # the clipboard is empty or isn't text
        return ""
    finally:
        window.destroy()


def get_connection():
    """Use the environment variable, or what the user copied. Never print it."""
    connection = os.environ.get(CONNECTION_VARIABLE, "").strip()
    if connection or not sys.stdin.isatty():
        if is_connection_string(connection):
            return connection
        raise SystemExit(f"{CONNECTION_VARIABLE} isn't an Eventstream connection string (see README, step 4).")

    print("In Fabric, copy 'Connection string-primary key'.")
    while True:
        # Pasting here works too. Otherwise the copied text is used.
        typed = getpass.getpass("Then click here and press Enter (no need to paste): ").strip()
        copied = read_clipboard().strip()
        for text in (typed, copied):
            if is_connection_string(text):
                print("Connection string found.")
                return text
        if not copied:
            print("Nothing is copied yet. Try again, or press Ctrl+C to stop.")
        else:
            print("What you copied isn't the connection string. Try again, or press Ctrl+C to stop.")


def stream_to_fabric(simulator, rate, duration):
    connection = get_connection()
    try:
        from azure.eventhub import EventData, EventHubProducerClient
    except ImportError:
        raise SystemExit("Run this first: python -m pip install azure-eventhub")

    # The connection string from Eventstream includes EntityPath (the hub name).
    producer = EventHubProducerClient.from_connection_string(connection)
    print(f"Sending {rate} events/second for {duration} seconds. Ctrl+C stops early.")
    with producer:
        start = time.monotonic()
        try:
            for second in range(duration):
                send_batch(producer, EventData, [simulator.next_event() for _ in range(rate)])
                print(f"\r{simulator.stats['sent']} events sent", end="", flush=True)
                time.sleep(max(0, start + second + 1 - time.monotonic()))
        except KeyboardInterrupt:
            print("\nStopped. Counts may be off by up to one second of events.")


def positive_int(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def main():
    parser = argparse.ArgumentParser(description="Simulate two live finance systems.")
    parser.add_argument("--send", action="store_true", help="send to Fabric (default: write a file)")
    parser.add_argument("--rate", type=positive_int, default=5, help="events per second")
    parser.add_argument("--duration", type=positive_int, default=60, help="seconds")
    parser.add_argument("--seed", type=int, help="repeat the same random choices")
    parser.add_argument("--output", default="events.jsonl", help="dry-run file")
    args = parser.parse_args()

    simulator = Simulator(seed=args.seed)
    if args.send:
        stream_to_fabric(simulator, args.rate, args.duration)
    else:
        with open(args.output, "w", encoding="utf-8") as file:
            for _ in range(args.rate * args.duration):
                file.write(json.dumps(simulator.next_event()) + "\n")
        print(f"Dry run: wrote {simulator.stats['sent']} events to {args.output}")
    print_summary(simulator.stats)


if __name__ == "__main__":
    main()
