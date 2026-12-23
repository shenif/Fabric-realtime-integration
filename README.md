# Real-time data integration on Microsoft Fabric

Two offices send finance events in different formats. This project combines them into one live view.

```
Gen 1 Office A (flat, USD) ┐
                           ├─> Eventstream ─> Eventhouse ─> Real-Time Dashboard
Gen 2 Office B (JSON, CAD) ┘        │         raw > clean > latest    │
                                    └─> Lakehouse (optional)      Activator (alerts)
```

This is a portfolio project. All data is simulated.

## Results

![Real-Time Dashboard in Microsoft Fabric](dashboard.png)

In a five-minute test on a Fabric trial, every count in Fabric matched what the simulator sent:

| Check | Sent | In Fabric |
|---|---|---|
| Raw events | 1,500 | 1,500 |
| Rejected events | 40 | 40 |
| Duplicates removed | 43 | 43 |
| Office A transactions | 540 | 540 |
| Office B transactions | 584 | 584 |

## Files

| File | Purpose |
|---|---|
| `simulator.py` | Sends events from both offices, including duplicates, late events and bad records |
| `test_simulator.py` | Checks the simulator |
| `01_setup.kql` | Creates the tables, cleaning rules and duplicate removal |
| `02_dashboard.kql` | One query for each dashboard tile, plus an alert |
| `03_reconcile.kql` | Checks that nothing was lost |

## Before you start

- A Fabric workspace on a trial or paid capacity. The [Fabric trial](https://learn.microsoft.com/en-us/fabric/fundamentals/fabric-trial) lasts 60 days, but Microsoft doesn't guarantee it's available to every account.
- Python on your computer.

Button names in Fabric change from time to time, so yours may differ slightly.

## Steps

### 1. Try the simulator without Fabric

```powershell
python simulator.py
```

Open `events.jsonl` and compare an Office A event with an Office B one.

### 2. Create the Eventhouse

1. In your workspace, choose **New item > Eventhouse** and name it `FinanceRealtime`.
2. Open its KQL database and a query window.
3. Run `01_setup.kql`. Every row of the result should say **Completed**.

### 3. Create the Eventstream

1. Choose **New item > Eventstream** and name it `finance-events`.
2. Add a **Custom endpoint** source named `offices`.
3. Add an **Eventhouse** destination with **Direct ingestion**, pointing to your KQL database.
4. **Publish**, then finish configuring the destination: choose the existing table `RawEvents` and the existing mapping `raw_json_map`. Don't let it create a new table or mapping.

### 4. Send events

1. In the Eventstream, select the `offices` source. Under **Details**, open **Event Hub > SAS Key Authentication** and copy **Connection string-primary key**.
2. Run these in PowerShell. The connection string is a password: don't share it or save it in a file.

```powershell
python -m pip install azure-eventhub
```

```powershell
python simulator.py --send --duration 300
```

Press Enter when it asks, and the simulator reads the connection string you copied without showing it. To skip the question, set the `FABRIC_EVENTSTREAM_CONNECTION` environment variable instead.

### 5. Check the results

Wait about a minute after it stops, then run `03_reconcile.kql`. The counts should match the simulator's summary.

### 6. Build the dashboard

Create a **Real-Time Dashboard**, connect it to the KQL database, and add a tile for each query in `02_dashboard.kql`. Turn on auto refresh.

### 7. Add an alert

Use the `ALERT` query with **Activator** to email you when an office stops sending events. Stop the simulator for five minutes to test it.

### 8. Keep history (optional)

Add a **Lakehouse** as a second Eventstream destination. The two formats have different columns, so filter each one into its own table.

**When you finish,** stop the simulator and deactivate the Eventstream so it doesn't keep using capacity.

## Explaining it in an interview

| Problem | How this project handles it |
|---|---|
| Two source formats | `ParseEvents()` maps both to one table |
| Duplicate events | `LatestTransactions` keeps one row per transaction |
| Late or out-of-order events | The highest revision wins, whatever order events arrive in |
| Bad records | They go to `RejectedEvents` with a reason, and the rest keep flowing |
| Mistakes in the rules | Raw events are kept, so they can be processed again |
| Proving nothing was lost | Counts are compared between source and Fabric |
| Different currencies | Amounts are never added across USD and CAD |

**What would change in production:** real sources through CDC, Mirroring or webhooks, secrets in Key Vault, Microsoft Entra sign-in instead of a shared key, separate dev and production workspaces, and data retention rules.
