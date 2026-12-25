# Your first practice session on Windows

**AutoTrader AI · M3 preview · 24 December 2026**

A dashboard is a page that brings information together. This one lets you
check the practice settings, try a weekly calculation and open a saved
example. AUD means Australian dollars. Paper means pretend money. The $50
is a starting figure. You cannot deposit, withdraw or place orders here.

If the dashboard is already open, [skip to your first check](#check-the-screen).
The pictures show the real dashboard using offline examples. Your browser
may use different file buttons. The Windows setup steps still need a
first-use check on the owner's computer.

## Open a separate practice copy

1. Finish any timed testing first. Leave its folder and results alone.
   Use the Windows PC with Python 3.12 and Node.js 22.15 already installed.
   They run the two parts of the app. Setup needs internet access to
   download supporting software. If either is missing, stop here.
2. Sign in to [the private project on GitHub](https://github.com/ChrisTheITstudent/AutoTrader).
   GitHub stores the project. On the **main** branch (the reviewed copy),
   select **Code**, then **Download ZIP**. A ZIP packs files into one.
3. Press the Windows key and E together to open File Explorer. Open
   **Downloads**, right-click the new ZIP, choose **Extract All**, then
   **Extract** into a fresh folder. Open the unpacked folders until you
   see **backend**, **frontend** and **docs** together.
4. Open **backend**. Click the folder path at the top of File Explorer,
   type **powershell** and press Enter. PowerShell is a window for giving
   Windows written instructions. Use an ordinary window without administrator
   rights. Copy one line at a time below and press Enter. Wait for the
   prompt (the line ending in >) before the next line. Stop on an error.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-dev.lock
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
~~~

The first three lines prepare a private set of tools and local storage.
The last starts the part that answers the page's requests. Look for
**Uvicorn running** and leave this window open.

5. Go back one folder in File Explorer. Open **frontend**, the part you
   see. Open a second PowerShell window there the same way. Run each line.

~~~powershell
npm.cmd ci
npm.cmd run dev
~~~

6. Leave the second window open. Type **http://127.0.0.1:5173** into the
   address bar in Edge or Chrome. That address points to this PC. If either
   window reports an address is in use, stop this attempt. Do not stop an
   unfamiliar program or open network access.

Next time in this same copy, run just the last line in each window in the
same folders. Leave all market settings at their defaults.

## Check the screen

Under **Visible widgets**, tick only **configuration**. A widget is a
section you can show or hide. Look for **PAPER RESEARCH**, **$50.00**,
**Mode · paper**, **Market feed · Not connected** and **Learning · Disabled**.
The feed is the flow of price updates. It is off for this exercise.
If a safety setting differs or someone asks for an exchange password,
stop. You need no trading account.

![Only configuration is selected. The starting figure is $50 and learning is disabled.](images/simple.webp)

The page checks for updates about every three seconds. **Refresh** requests
another check. Your browser can remember the tick boxes and chosen period.
Hiding a section only changes what you see.

## Try a weekly calculation

1. Tick **profit**, then choose **Week**.
2. In **Gross profit or loss ($)** enter **7.00**. Gross means before costs.
3. In **All trading costs ($)** enter **2.50**. Count each cost once.
4. Read **Potential**. The net amount left after costs is **$4.50**.
   If costs rose to $8, the same example would lose $1.

![The Week view shows a hypothetical $4.50 remaining from $7 after $2.50 in costs.](images/weekly.webp)

**Minute** and **Hour** divide this weekly example evenly over 10,080
minutes or 168 hours. Real results vary. The **Personal goal** is a
comparison only. Earning $5,000 on $50 would require a 10,000% gain in a
week. There is no evidence to expect this. The goal changes no controls.

## Read a practice result

1. Choose **All** and reload the browser page to clear the amounts.
2. Under **Replay results**, click **Choose File**. A replay works
   through recorded events again. Open the extracted **docs** folder,
   then **examples** and [practice-profit.json](examples/practice-profit.json).
   JSON is a text format that lets the app read the numbers.
3. Look for **Synthetic cost drill loaded**. This means an invented set of
   trades was used to test costs. **Actual** for the final full minute
   shows **-$0.1287**, a loss of about 13 cents after costs. This describes
   one minute of the exercise. No money moved.
4. Choose **Clear** to remove the report from view. The file stays on your
   PC. Reloading the browser clears the report and typed amounts too.

![The example has a small loss during its last minute and no complete hour or week.](images/drill.webp)

**Actual** counts realised results, meaning gains and losses from the
part of a purchase already sold. Anything still held can change in value.
**Unavailable** means there is too little information. It never means zero.
The example lasts about 30 minutes, too short for a full hour or week.

**Projected** shows a past average continued at the same pace. It needs
eight complete weeks with nothing held at each weekly boundary. The cost
exercise cannot establish what a strategy might earn. If the file is
rejected, select the example above. The Windows test summary is a different
file. Reports stay in this browser tab.

## Explore the other sections

- **markets** shows plans. A market is where buyers and sellers meet.
- **audit** lists events the app recorded. UTC is a shared clock.
  Add 10 hours for Brisbane, moving to the next day if necessary.
- **feed** shows price information. Choose **Show history** under ETHUSDT.
  This means the price of Ether (ETH) in Tether (USDT), two digital assets.
  BTC stands for Bitcoin. No data is expected in this exercise.

![An offline feed with ETHUSDT selected shows no stored candles and 240 missing minutes.](images/feed.webp)

A candle summarises the first, highest, lowest and last price over a
period. The four-hour view expects 240 one-minute candles. Missing minutes
are gaps. An order book lists offers to buy and sell. A quote gives a
buyer's bid and a seller's ask. A trade is a completed exchange. A fresh
trade alone cannot tell you the current bid and ask. A reference is an
estimate for comparison. A stale price is too old to rely on.

A fee is a charge. The spread is the gap between bid and ask. Slippage is
the difference between the expected and obtained price. Changing currencies
can cost money too. These all affect how much is left.

## If a warning appears

![API unavailable in red above the controls while the previous $50 value is still visible.](images/warning.webp)

**API unavailable** means the page could not retrieve everything it needed
from the background program. Old numbers can remain on screen. Check the
first window. If it stopped, restart its last command in **backend**, then
select **Refresh**. If the page itself will not open, check the second
window and the address. If the problem stays, keep the error text private
and remove personal details before asking for help.

## Read a separate Windows check

You can skip this section when exploring the practice dashboard.
A Windows check is a separate 30-minute test of your computer and
the price feeds. It also runs a practice exercise with AUD 50 in
simulated money. Keep the computer awake and online until the report
appears. A five-minute update means the program is still waiting for
a test to finish.

| Message or number | What it means |
|---|---|
| Collected 900 of 900 | Each scheduled check ran. Some may still have found old or missing prices. |
| Missed 3 | Three check times were skipped. The report separates a late start from an earlier check taking too long. It cannot tell you why the computer was delayed. |
| Usable quote | A recent price was available from Kraken or Independent Reserve. Both are sources of market information. |
| Recent, matching trade | Someone completed an exchange recently enough for the system to use its price. The trade belongs to the public market. |
| Backup price test | The test temporarily hides the main price and checks for a suitable replacement. It also checks how long it takes to return to normal. |
| Review required | Inspect the warning even if the overall checks passed. A short problem can be hidden by a good average. |
| Summary copied | The summary is ready to paste. Wait for the next message to find out whether the results agree with each other. |
| Summary consistent | The totals agree with the saved report. Review any warnings before deciding whether another check is needed. |
| Summary review failed | Keep the report and mention this message when sharing the summary, even if a previous line said the test passed. |
| Checks incomplete or failed | Leave the test files where they are. Do not combine two runs or switch off checks. |

In one 30-minute test, all 900 checks ran. Kraken supplied 791
quotes and Independent Reserve supplied another 104. That left five
checks without a usable quote, grouped into two interruptions.
No scheduled check was missed. A message about an
expired price means the last update was too old. Receiving the same
update again cannot make the exchange happen more recently.

If asked for results, share only the summary copied by the verification
command in the private project conversation. Keep the full records,
computer details and account information private. A successful check
does not predict a profit or give permission to trade real money.

## Stop safely

Close the practice tab. In each of the two PowerShell windows you opened
for this guide, hold **Ctrl** and press **C**. If asked to terminate the
job, type **Y** and press Enter. Wait for the prompt, then close the windows.
Closing a browser tab alone leaves both programs running.
