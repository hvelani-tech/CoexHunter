"""CoexHunter step 3: find coexistence faults in a log and name the cause.

python detector.py              check session.log
python detector.py clean.log    check another log
"""
import argparse
from statistics import median

from parser import read_log

PER_LIMIT = 10          # Wi-Fi is bad above this packet error rate (%)
CN0_DROP = 3            # GPS is bad more than this many dB below its median
HARMONIC_MARGIN = 1     # a harmonic may miss the victim by this much (MHz)
MIN_POWER_CHANGE = 3    # slope needs at least this much change in power (dB)
ABOVE_FLOOR = 10        # slope uses points this far above the noise floor (dB)
SLOPE_TOLERANCE = 0.5   # how close the slope must be to the expected one

GPS_RANGE = (1574.4, 1576.4)  # GPS L1 C/A main lobe (MHz)
EXPECTED_SLOPE = {"2nd harmonic": 2, "IMD3": 3, "IMD5": 5}


# ---------- Small helpers ----------

def average(numbers):
    return sum(numbers) / len(numbers)


def get_numbers(rows, column):
    """Return every value in a column as a number, skipping blanks."""
    numbers = []
    for row in rows:
        if row[column] != "":
            numbers.append(float(row[column]))
    return numbers


def get_transmitters(rows):
    """Return {band: (low edge, high edge)} for every transmitter in the log."""
    transmitters = {}
    for row in rows:
        if row["tx_band"] != "":
            low = float(row["carrier_low_mhz"])
            high = float(row["carrier_high_mhz"])
            transmitters[row["tx_band"]] = (low, high)
    return transmitters


def get_full_name(band):
    """'n41' -> '5G n41', 'B13' -> 'LTE B13'"""
    if band.startswith("n"):
        return "5G " + band
    return "LTE " + band


# ---------- Step 1: find the bad stretches ----------

def is_bad(row, column, cn0_limit):
    if row[column] == "":
        return False
    if column == "wifi_per_pct":
        return float(row[column]) > PER_LIMIT
    return float(row[column]) < cn0_limit


def find_faults(rows, column, cn0_limit):
    """Group bad seconds that follow each other into faults."""
    faults = []
    current = None  # the fault we are in the middle of, if any
    for row in rows:
        if not is_bad(row, column, cn0_limit):
            current = None
            continue

        channel = ""
        if column == "wifi_per_pct":
            channel = row["wifi_channel"]

        # Start a new fault after a good second, or when Wi-Fi changes channel
        if current is None or current["channel"] != channel:
            current = {"column": column, "channel": channel, "rows": []}
            faults.append(current)
        current["rows"].append(row)
    return faults


def get_victim_name(fault):
    if fault["column"] == "wifi_per_pct":
        return "Wi-Fi channel " + fault["channel"]
    return "GPS L1"


def get_victim_range(fault):
    """Return the lowest and highest frequency the victim listens to (MHz)."""
    if fault["column"] == "wifi_per_pct":
        centre = 2407 + 5 * int(fault["channel"])  # ch 6 is 2437, ch 11 is 2462
        return centre - 10, centre + 10
    return GPS_RANGE


# ---------- Step 2: the three checks ----------

def check_frequency(carrier, victim):
    """Return the products that reach the victim. IMD3 comes before the weaker IMD5."""
    low, high = carrier
    products = [
        ("IMD3", 2 * low - high, low),
        ("IMD5", 3 * low - 2 * high, 2 * low - high),
        ("2nd harmonic", 2 * low, 2 * high),
    ]
    hits = []
    for name, product_low, product_high in products:
        # Positive means they overlap, negative means there is a gap
        overlap = min(product_high, victim[1]) - max(product_low, victim[0])
        hit = {"name": name, "low": product_low, "high": product_high, "overlap": overlap}
        if overlap > 0:
            hits.append(hit)
        elif name == "2nd harmonic" and overlap >= -HARMONIC_MARGIN:
            hits.append(hit)
    return hits


def check_time(rows, fault, band, cn0_limit):
    """Return (passed, sentence)."""
    bad_seconds = len(fault["rows"])
    seconds_off = 0
    for row in fault["rows"]:
        if row["tx_band"] != band:
            seconds_off = seconds_off + 1
    if seconds_off > 0:
        return False, f"{band} was off in {seconds_off} of the {bad_seconds} bad seconds."

    off_rows = []
    for row in rows:
        if row["tx_band"] != band and row[fault["column"]] != "":
            off_rows.append(row)
    if len(off_rows) == 0:
        return False, f"{band} was never off, so there is nothing to compare."

    off_average = average(get_numbers(off_rows, fault["column"]))
    text = f"{band} was on in all {bad_seconds} bad seconds. When it was off, "
    if fault["column"] == "wifi_per_pct":
        healthy = off_average <= PER_LIMIT
        text = text + f"PER averaged {off_average:.1f}%"
        text = text + describe_off_channels(off_rows, fault["channel"]) + "."
    else:
        healthy = off_average >= cn0_limit
        text = text + f"C/N0 averaged {off_average:.1f} dB-Hz."
    return healthy, text


def describe_off_channels(off_rows, fault_channel):
    """Name the Wi-Fi channels if none of the readings are from the fault's channel."""
    channels = []
    for row in off_rows:
        if row["wifi_channel"] not in channels:
            channels.append(row["wifi_channel"])
    if fault_channel in channels:
        return ""
    return f" (measured on channel {', '.join(channels)}, not channel {fault_channel})"


def fit_slope(x_values, y_values):
    """Slope of the straight line that fits the points best (least squares)."""
    x_average = average(x_values)
    y_average = average(y_values)
    top = 0
    bottom = 0
    for i in range(len(x_values)):
        top = top + (x_values[i] - x_average) * (y_values[i] - y_average)
        bottom = bottom + (x_values[i] - x_average) ** 2
    return top / bottom


def get_interference(row):
    """Noise plus interference at the Wi-Fi receiver (dBm)."""
    return float(row["wifi_rssi_dbm"]) - float(row["wifi_sinr_db"])


def get_noise_floor(rows):
    """Average Wi-Fi noise while no transmitter is on, or None."""
    quiet = []
    for row in rows:
        if row["tx_band"] == "" and row["wifi_sinr_db"] != "":
            quiet.append(get_interference(row))
    if len(quiet) == 0:
        return None
    return average(quiet)


def describe_steady_power(powers):
    """Explain why the power didn't change enough to measure a slope."""
    change = max(powers) - min(powers)
    if change == 0:
        return f"Transmit power stayed at {powers[0]:.1f} dBm, so there is no slope to measure."
    return (f"Transmit power changed by only {change:.1f} dB, "
            f"and at least {MIN_POWER_CHANGE} dB is needed.")


def check_slope(rows, fault, band, mechanism):
    """Return (answer, sentence). The answer is YES, NO or NOT TESTED."""
    if fault["column"] == "gps_cn0_dbhz":
        powers = get_numbers(fault["rows"], "tx_power_dbm")
        if max(powers) - min(powers) < MIN_POWER_CHANGE:
            return "NOT TESTED", describe_steady_power(powers)
        return "NOT TESTED", "The log has no GPS interference level."

    floor = get_noise_floor(rows)
    if floor is None:
        return "NOT TESTED", "There are no quiet seconds to find the noise floor."

    powers = []
    levels = []
    for row in rows:
        if (row["tx_band"] == band and row["wifi_channel"] == fault["channel"]
                and row["wifi_sinr_db"] != ""):
            level = get_interference(row)
            if level >= floor + ABOVE_FLOOR:
                powers.append(float(row["tx_power_dbm"]))
                levels.append(level)

    if len(powers) == 0:
        return "NOT TESTED", "No reading is far enough above the noise floor."
    if max(powers) - min(powers) < MIN_POWER_CHANGE:
        return "NOT TESTED", describe_steady_power(powers)

    slope = fit_slope(powers, levels)
    expected = EXPECTED_SLOPE[mechanism]
    text = (f"Interference rose {slope:.2f} dB per 1 dB of transmit power. "
            f"{mechanism} should rise {expected} dB.")
    if abs(slope - expected) <= SLOPE_TOLERANCE:
        return "YES", text
    return "NO", text


def judge_fault(rows, fault, transmitters, cn0_limit):
    """Test every transmitter. Return (cause, ruled_out).

    The cause must pass both frequency and time. It is None if nothing does.
    Only one transmitter is on at a time, so at most one can pass.
    """
    cause = None
    ruled_out = []
    for band in transmitters:
        hits = check_frequency(transmitters[band], get_victim_range(fault))
        time_ok, time_text = check_time(rows, fault, band, cn0_limit)

        if len(hits) > 0 and time_ok:
            cause = {"band": band, "hits": hits, "time_text": time_text}
        else:
            reasons = []
            if len(hits) == 0:
                reasons.append(f"None of its products reach {get_victim_name(fault)}.")
            if not time_ok:
                reasons.append(time_text)
            ruled_out.append(get_full_name(band) + ": " + " ".join(reasons))
    return cause, ruled_out


# ---------- Step 3: print the results ----------

def describe_frequency(hits, fault):
    """Say where the main product lands, then add any minor one."""
    victim_low, victim_high = get_victim_range(fault)
    victim = f"{get_victim_name(fault)} ({victim_low:g}-{victim_high:g} MHz)"
    main_hit = hits[0]

    text = f"{main_hit['name']} covers {main_hit['low']:g}-{main_hit['high']:g} MHz and "
    if main_hit["overlap"] > 0:
        width = victim_high - victim_low
        text = text + f"overlaps {main_hit['overlap']:.0f} of the {width:.0f} MHz of {victim}."
    else:
        text = text + (f"stops {-main_hit['overlap']:.1f} MHz short of {victim}, "
                       f"within the {HARMONIC_MARGIN} MHz allowed for its weaker edge.")

    for hit in hits[1:]:
        text = text + (f" Minor: {hit['name']} covers {hit['low']:g}-{hit['high']:g} MHz "
                       f"and overlaps {hit['overlap']:.0f} MHz.")
    return text


def print_when_and_impact(fault, normal_cn0):
    first = fault["rows"][0]["time_s"]
    last = fault["rows"][-1]["time_s"]
    level = average(get_numbers(fault["rows"], fault["column"]))

    print(f"  When:   {first}-{last} s ({len(fault['rows'])} seconds)")
    if fault["column"] == "wifi_per_pct":
        print(f"  Impact: Wi-Fi packet errors averaged {level:.1f}% (limit {PER_LIMIT}%)")
    else:
        print(f"  Impact: GPS C/N0 averaged {level:.1f} dB-Hz "
              f"(normal in this log is {normal_cn0:.1f} dB-Hz)")


def print_known_fault(number, rows, fault, cause, normal_cn0):
    band = cause["band"]
    mechanism = cause["hits"][0]["name"]
    slope_answer, slope_text = check_slope(rows, fault, band, mechanism)

    print(f"FAULT {number}: {mechanism} from {get_full_name(band)} into {get_victim_name(fault)}")
    print_when_and_impact(fault, normal_cn0)
    print(f"  Qualification criteria for {mechanism}:")
    print(f"    Frequency: YES. {describe_frequency(cause['hits'], fault)}")
    print(f"    Time: YES. {cause['time_text']}")
    print(f"    Slope: {slope_answer}. {slope_text}")
    if slope_answer == "NO":
        print(f"  WARNING: the slope doesn't fit {mechanism}, so this cause is in doubt.")


def print_unknown_fault(number, fault, ruled_out, normal_cn0):
    print(f"FAULT {number}: unknown cause, {get_victim_name(fault)}")
    print_when_and_impact(fault, normal_cn0)
    print("  Ruled out:")
    for line in ruled_out:
        print("    " + line)
    if len(ruled_out) == 0:
        print("    The log has no transmitter to test.")


def main():
    options = argparse.ArgumentParser(description="Find coexistence faults in a log")
    options.add_argument("log", nargs="?", default="session.log")
    args = options.parse_args()

    rows = read_log(args.log)
    normal_cn0 = median(get_numbers(rows, "gps_cn0_dbhz"))
    cn0_limit = normal_cn0 - CN0_DROP
    transmitters = get_transmitters(rows)

    faults = find_faults(rows, "wifi_per_pct", cn0_limit)
    faults = faults + find_faults(rows, "gps_cn0_dbhz", cn0_limit)

    print(f"Log: {args.log}")
    print(f"Length: {len(rows)} seconds")
    print(f"Faults found: {len(faults)}")

    number = 0
    for fault in faults:
        number = number + 1
        cause, ruled_out = judge_fault(rows, fault, transmitters, cn0_limit)
        print()
        if cause is None:
            print_unknown_fault(number, fault, ruled_out, normal_cn0)
        else:
            print_known_fault(number, rows, fault, cause, normal_cn0)


if __name__ == "__main__":
    main()
