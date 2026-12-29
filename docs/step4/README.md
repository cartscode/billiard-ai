# Step 4: use the desk from a second device

Approved 29 December 2026 as step 4 of audit SHK-AUD-20261229-ab7c199-R2. Built on `04bc673`.

**Status: ready for offline review.** The network is closed unless someone opens it. It was tested only inside one laptop, where `127.0.0.2` stood in for the venue address. No real tablet, venue network or firewall was used.

## What changed

| Part | What it does |
|---|---|
| **Operator PIN** | 6 to 12 digits per operator. Five wrong tries lock that device for a minute, then longer each time |
| **Allowed devices** | A new device shows a 4-digit code. The desk computer lets it in as **Operator** or **Score only**, for 30 days |
| **Public view** | Score-only devices get the score page, the players of the current match, and the camera picture while a match is tracked. Nothing else |
| **Display link** | An address for a screen or streaming computer without a keyboard. Shows only the score |
| **Decision record** | Every start, confirm, reject, correction, undo and manual shot, with time, operator, device and score after it |
| **Web server** | uvicorn replaces Flask's development server, for this computer too |

Until the first operator is added, the desk works on this computer as before, without a PIN. After that this computer needs the PIN too. The public score still shows here without one, so OBS keeps working.

## Open the venue network

1. Start the desk as usual, open **Access**, and add an operator.
2. Stop the desk. Start it with the venue address of this computer and one of the two choices below.
3. On the tablet, open the address that the desk prints. Name the device and ask for access.
4. On the desk computer, open **Access**, compare the code and let it in.

Encrypted, with a certificate for that address:

```powershell
& "..\..\..\billiard-ai\.venv\Scripts\python.exe" run_desk.py --data "$env:USERPROFILE\sharks-matches" --network 192.168.1.20 --cert venue.pem --key venue.key
```

Not encrypted, only on a separate network that spectators cannot join:

```powershell
& "..\..\..\billiard-ai\.venv\Scripts\python.exe" run_desk.py --data "$env:USERPROFILE\sharks-matches" --network 192.168.1.20 --plain-http
```

Without encryption, anyone on that network could read the PIN as it is typed.

Windows Firewall may also need a rule. It was **not** set or tested here. Someone with administrator rights can allow only the two devices:

```powershell
New-NetFirewallRule -DisplayName "Sharks desk venue" -Direction Inbound -Action Allow -Protocol TCP -LocalAddress 192.168.1.20 -LocalPort 5020 -RemoteAddress 192.168.1.31,192.168.1.40
```

Never forward this port on the router.

## Security checklist

| Requirement | Result |
|---|---|
| Closed by default | Pass. Only `127.0.0.1` listens without `--network` |
| Public and catch-all addresses refused | Pass |
| Devices outside the allowed network refused before the desk sees them | Pass |
| Unknown device gets no data from any route | Pass, every route tested |
| Score-only device cannot sign in, score, or open old matches | Pass |
| Operator device without PIN can only look | Pass |
| PIN guessing stopped | Pass, after five tries |
| PIN never stored in readable form or logged | Pass |
| Other websites cannot act through a signed-in browser | Pass |
| Session ends after 4 quiet hours, 12 hours, sign-out, new PIN or device removal | Pass |
| Devices, operators, viewer links and training stay on the desk computer | Pass |
| Encryption | Works with a test certificate. A certificate for the venue is still needed |
| 130 stuck connections do not slow the desk computer | Pass. Other venue devices can be refused meanwhile |
| Backup restored with operators, devices and score | Pass |
| Firewall limited to the chosen devices | **Not done.** Needs the venue computer |
| No access from outside the venue | **Not proven.** Private addresses only, but the router was not tested |

Repeat it with `qa/venue_desk.py` and `qa/venue_check.py`.

## Speed

Simulation, 200 requests each. Before means Milestone 1, measured on the same laptop on another day.

| Action | Before p50 / p95 | Now p50 / p95 |
|---|---|---|
| Save one shot | 22 / 40 ms | 48 / 104 ms |
| Operator refresh | 38 / 48 ms | 15 / 30 ms |
| Public score | 17 / 30 ms | 7 / 23 ms |

Saving takes longer because each decision is also written to the record.

## Known limits

- The record names the signed-in operator. If two people share a PIN or leave a session open, it cannot tell them apart.
- Records and `access.json` are ordinary files. Someone who can open the record folder can change them, or try to work out a short PIN. Keep the folder out of shared or synced places.
- **Forgotten PIN:** stop the desk, rename `access.json` in the record folder and start again without `--network`. Operators and devices must then be added again.
- VDO.Ninja must be started on the desk computer.
- At most eight venue screens can show the camera picture at once.
- Older matches have no decision record. Their correction history still opens.
