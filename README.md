# CoexHunter

CoexHunter reads a phone log and finds in-device coexistence faults: cases where one radio in the phone interferes with another. For each fault it names the victim, the aggressor and the mechanism (IMD3, IMD5 or 2nd harmonic), and shows the evidence.

The logs here are simulated. The interference levels come from a link budget, and its assumptions are listed in the [full report](CoexHunter_Report.pdf).

## The test session

An 80-second session on one phone: it registers on 5G n41, joins Wi-Fi, then hands over to LTE Band 13.

| Fault | Aggressor | Victim | Impact |
|---|---|---|---|
| IMD3 | 5G n41 (2496-2536 MHz) | Wi-Fi channel 11 | 90.0% packet errors |
| IMD5 | 5G n41 (2496-2536 MHz) | Wi-Fi channel 6 | 28.6% packet errors |
| 2nd harmonic | LTE Band 13 (777-787 MHz) | GPS L1 | C/N0 down from 41.9 to 26.9 dB-Hz |

## How it decides

The detector first finds the stretches where Wi-Fi or GPS degrades. It then tests every transmitter in the log against three criteria:

- **Frequency:** can its IMD3, IMD5 or 2nd harmonic reach the victim?
- **Time:** was it on in every bad second, and is the victim healthy when it's off?
- **Slope:** does the interference grow at the right rate? In theory that's 3 dB per dB for IMD3, 5 for IMD5 and 2 for a 2nd harmonic.

A cause is named only when frequency and time both agree. Slope confirms it when the transmit power changes enough to measure.

## Example output

```
FAULT 1: IMD3 from 5G n41 into Wi-Fi channel 11
  When:   21-34 s (14 seconds)
  Impact: Wi-Fi packet errors averaged 90.0% (limit 10%)
  Qualification criteria for IMD3:
    Frequency: YES. IMD3 covers 2456-2496 MHz and overlaps 16 of the 20 MHz of Wi-Fi channel 11 (2452-2472 MHz). Minor: IMD5 covers 2416-2456 MHz and overlaps 4 MHz.
    Time: YES. n41 was on in all 14 bad seconds. When it was off, PER averaged 0.4% (measured on channel 6, not channel 11).
    Slope: YES. Interference rose 2.99 dB per 1 dB of transmit power. IMD3 should rise 3 dB.
```

## Results

| Log | What it is | Faults found |
|---|---|---|
| `session.log` | The full session | 3 |
| `backoff.log` | n41 capped at 20 dBm while Wi-Fi is on channel 6 | 2 |
| `clean.log` | The same session with no interference | 0 |

IMD5 falls 5 dB for every 1 dB of back-off, so a 3 dB cap was predicted to clear the channel 6 fault. It did, and the other two faults stayed. The cost in uplink throughput isn't simulated.

## Run it

You need Python 3.10 or newer. There's nothing else to install.

```
python detector.py                 # check session.log
python detector.py backoff.log     # check the back-off log
python detector.py clean.log       # check the clean log
```

To turn a log into a table, or create the session log again:

```
python parser.py                   # session.log to parsed.csv
python log_generator.py            # writes session.log
```

## Files

| File | What it does |
|---|---|
| `log_generator.py` | Writes the simulated phone log |
| `parser.py` | Turns a log into one row per second |
| `detector.py` | Finds the faults and names the cause |
| `CoexHunter_Report.pdf` | Spectrum diagrams, call flow, method, results and link budget |

## How it was built

Built with Claude Code. I set the scenario and requirements, reviewed the code, and checked the output against the expected values from the link budget.
