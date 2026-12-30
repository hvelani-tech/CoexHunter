"""CoexHunter step 2: turn session.log into parsed.csv, one row per second.

python parser.py                              session.log -> parsed.csv
python parser.py clean.log -o clean.csv       use other file names
"""
import argparse
import csv

COLUMNS = ["time_s", "tx_band", "carrier_low_mhz", "carrier_high_mhz", "tx_power_dbm",
           "wifi_channel", "wifi_rssi_dbm", "wifi_sinr_db", "wifi_per_pct", "gps_cn0_dbhz"]


def get_seconds(stamp):
    """Turn '10:00:05.200' into whole seconds since midnight."""
    parts = stamp.split(":")
    hours = int(parts[0])
    minutes = int(parts[1])
    seconds = int(float(parts[2]))  # 5.200 becomes 5
    return hours * 3600 + minutes * 60 + seconds


def find_value(message, name):
    """Find 'name=value' in the message. Return the value without its unit, or ""."""
    for word in message.split():
        if word.startswith(name + "="):
            value = word.split("=")[1]
            value = value.replace("dBHz", "")
            value = value.replace("dBm", "")
            value = value.replace("dB", "")
            value = value.replace("MHz", "")
            value = value.replace("%", "")
            return value
    return ""


def make_blank_row(second):
    """Make a row with the time filled in and every other column blank."""
    row = {}
    for column in COLUMNS:
        row[column] = ""
    row["time_s"] = second
    return row


def read_log(path):
    """Read the log and return a list of rows. rows[5] is second 5."""
    rows = []
    start = None
    nr_band = ""

    with open(path, encoding="utf-8") as log_file:
        for line in log_file:
            # Split the line into its four parts, skipping empty lines
            parts = line.strip().split(maxsplit=3)
            if len(parts) < 4:
                continue
            stamp = parts[0]
            module = parts[2]
            message = parts[3]

            # Work out which second this line belongs to
            if start is None:
                start = get_seconds(stamp)
            second = get_seconds(stamp) - start

            # Add blank rows until there is a row for this second
            while len(rows) <= second:
                rows.append(make_blank_row(len(rows)))
            row = rows[second]

            # 5G transmit lines don't name their band, so remember it from the SSB line
            if module == "[NR_PHY]" and message.startswith("SSB"):
                nr_band = find_value(message, "band")

            # 5G transmitter
            if module == "[NR_PHY]" and message.startswith("TX"):
                carrier = find_value(message, "carrier").split("-")
                row["tx_band"] = nr_band
                row["carrier_low_mhz"] = carrier[0]
                row["carrier_high_mhz"] = carrier[1]
                row["tx_power_dbm"] = find_value(message, "Ptx")

            # LTE transmitter
            if module == "[LTE_PHY]" and message.startswith("TX"):
                carrier = find_value(message, "carrier").split("-")
                row["tx_band"] = "B" + find_value(message, "band")  # 13 becomes B13
                row["carrier_low_mhz"] = carrier[0]
                row["carrier_high_mhz"] = carrier[1]
                row["tx_power_dbm"] = find_value(message, "Ptx")

            # Wi-Fi: not every line has all four values, so only store the ones found
            if module == "[WIFI]":
                channel = find_value(message, "ch")
                rssi = find_value(message, "RSSI")
                sinr = find_value(message, "SINR")
                per = find_value(message, "PER")
                if channel != "":
                    row["wifi_channel"] = channel
                if rssi != "":
                    row["wifi_rssi_dbm"] = rssi
                if sinr != "":
                    row["wifi_sinr_db"] = sinr
                if per != "":
                    row["wifi_per_pct"] = per

            # GPS
            if module == "[GNSS]":
                cn0 = find_value(message, "CN0")
                if cn0 != "":
                    row["gps_cn0_dbhz"] = cn0

    return rows


def write_csv(rows, path):
    """Write the column names, then one line per row."""
    with open(path, "w", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(COLUMNS)
        for row in rows:
            values = []
            for column in COLUMNS:
                values.append(row[column])
            writer.writerow(values)


def main():
    options = argparse.ArgumentParser(description="Turn a CoexHunter log into a CSV file")
    options.add_argument("log", nargs="?", default="session.log")
    options.add_argument("-o", "--output", default="parsed.csv")
    args = options.parse_args()

    rows = read_log(args.log)
    write_csv(rows, args.output)
    print(f"Wrote {len(rows)} rows to {args.output}")


if __name__ == "__main__":
    main()
