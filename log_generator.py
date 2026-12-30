"""CoexHunter step 1: write a synthetic 80 s UE log to session.log.

python log_generator.py                        three coexistence faults built in
python log_generator.py --clean -o clean.log   same session, no interference
python log_generator.py --backoff -o backoff.log   n41 capped while Wi-Fi is on channel 6
"""
import argparse
import math
import random
from datetime import datetime, timedelta

START = datetime(2026, 1, 1, 10, 0, 0)  # only the time of day is logged
END = 80
CHANNEL_SWITCH, HANDOVER, RELEASE = 35, 50, 70
BACKOFF_CAP = 20.0  # n41 limit in dBm when --backoff is on

# Signalling events: (seconds, module, message)
EVENTS = [
    # 1. Cell search and access
    (0.120, "NR_PHY", "SSB detected band=n41 PCI=101 RSRP=-82.1dBm SINR=24.6dB"),
    (0.160, "NR_RRC", "MIB received"),
    (0.280, "NR_RRC", "SIB1 received"),
    (0.410, "NR_MAC", "PRACH preamble sent, attempt=1"),
    (0.450, "NR_MAC", "Random Access Response received"),
    (0.490, "NR_RRC", "RRCSetupRequest sent"),
    (0.560, "NR_RRC", "RRCSetup received"),
    (0.655, "NR_RRC", "RRCSetupComplete sent, state=CONNECTED"),
    # 2. Registration and security
    (0.760, "NAS_5G", "Authentication Request received"),
    (0.840, "NAS_5G", "Authentication Response sent"),
    (0.920, "NAS_5G", "Security Mode Command received"),
    (0.960, "NAS_5G", "Security Mode Complete sent"),
    (1.050, "NR_RRC", "SecurityModeCommand received"),
    (1.080, "NR_RRC", "SecurityModeComplete sent"),
    (1.150, "NR_RRC", "UECapabilityEnquiry received"),
    (1.200, "NR_RRC", "UECapabilityInformation sent"),
    (1.310, "NAS_5G", "Registration Accept received"),
    (1.350, "NAS_5G", "Registration Complete sent"),
    # 3. Data session
    (1.500, "NAS_5G", "PDU Session Establishment Request sent, ID=1"),
    (1.790, "NAS_5G", "PDU Session Establishment Accept, ID=1 DNN=internet"),
    (1.850, "NR_RRC", "RRCReconfiguration received, adds DRB1"),
    (1.900, "NR_RRC", "RRCReconfigurationComplete sent"),
    # 4. Wi-Fi joins
    (5.100, "WIFI", "Authenticated ch=11"),
    (5.200, "WIFI", "Associated ch=11 BW=20MHz RSSI=-60dBm"),
    (5.300, "WIFI", "4-way handshake complete"),
    (5.600, "WIFI", "DHCP complete"),
    # 5. Phone moves away from the n41 cell
    (10.000, "NR_MAC", "DCI 0_1 received, TPC=up"),
    (CHANNEL_SWITCH, "WIFI", "Channel switch 11 -> 6"),
    # 6. 5G to 4G handover
    (49.700, "NR_RRC", "MeasurementReport sent, event=B2"),
    (49.860, "NR_RRC", "MobilityFromNRCommand received, target=eutra"),
    (49.910, "LTE_MAC", "PRACH preamble sent, band=13"),
    (49.960, "LTE_RRC", "RRCConnectionReconfigurationComplete sent"),
    (50.100, "NAS_4G", "Tracking Area Update Request sent"),
    # 7. Release
    (RELEASE, "LTE_RRC", "RRCConnectionRelease received, state=IDLE"),
]


def n41_power(t, backoff=False):
    """n41 transmit power in dBm, or None when silent."""
    if not 2 <= t < HANDOVER:
        return None
    power = min(23.0, max(5.0, 5 + 0.9 * (t - 10)))
    if backoff and t >= CHANNEL_SWITCH:
        power = min(power, BACKOFF_CAP)
    return power


def b13_power(t):
    return 23.0 if HANDOVER <= t < RELEASE else None


def add_dbm(*levels):
    return 10 * math.log10(sum(10 ** (x / 10) for x in levels))


def wifi_sinr(channel, tx, clean):
    """Signal -60 dBm, floor -96 dBm, leak levels from the PDF link budget."""
    levels = [-96]
    if tx is not None and not clean:
        db_from_max = tx - 23
        if channel == 11:
            levels += [-56 + 3 * db_from_max, -82 + 5 * db_from_max]  # IMD3, minor IMD5
        else:
            levels += [-80 + 5 * db_from_max]  # IMD5
    return -60 - add_dbm(*levels)


def wifi_per(sinr):
    """S-curve from CoexHunter_Project_1.pdf, Appendix C: 50% loss at 18 dB, slope 2 dB."""
    return min(100, 0.4 + 100 / (1 + math.exp((sinr - 18) / 2)))


def gps_cn0(tx, clean):
    """42 dB-Hz minus the desense from the Band 13 2nd harmonic."""
    if tx is None or clean:
        return 42.0
    return 42.0 - (add_dbm(-109, -94 + 2 * (tx - 23)) + 109)


def measurements(clean, backoff):
    """One-second averages for each radio."""
    for t in range(END + 1):
        n41, b13 = n41_power(t, backoff), b13_power(t)
        if n41 is not None:
            yield t, "INFO", "NR_PHY", f"TX carrier=2496-2536MHz Ptx={n41:.1f}dBm"
        if b13 is not None:
            yield t, "INFO", "LTE_PHY", f"TX band=13 carrier=777-787MHz Ptx={b13:.1f}dBm"
        if t >= 6:
            channel = 11 if t < CHANNEL_SWITCH else 6
            sinr = wifi_sinr(channel, n41, clean) + random.gauss(0, 0.1)
            per = min(100, max(0, wifi_per(sinr) + random.gauss(0, 0.1)))
            level = "WARN" if per > 10 else "INFO"
            yield t, level, "WIFI", f"ch={channel} RSSI=-60dBm SINR={sinr:.1f}dB PER={per:.1f}%"
        cn0 = gps_cn0(b13, clean) + random.gauss(0, 0.2)
        yield t, "WARN" if cn0 < 35 else "INFO", "GNSS", f"L1 CN0={cn0:.1f}dBHz"


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--clean", action="store_true", help="leave out the three faults")
    parser.add_argument("--backoff", action="store_true",
                        help="cap n41 at 20 dBm while Wi-Fi is on channel 6")
    parser.add_argument("-o", "--output", default="session.log")
    args = parser.parse_args()

    random.seed(1)  # same log every run
    rows = [(t, "INFO", module, msg) for t, module, msg in EVENTS]
    if args.backoff:
        rows.append((CHANNEL_SWITCH, "INFO", "NR_PHY",
                     f"n41 power limited to {BACKOFF_CAP:.0f}dBm to protect Wi-Fi"))
    rows += measurements(args.clean, args.backoff)
    rows.sort(key=lambda row: row[0])  # stable: events come before measurements

    with open(args.output, "w", encoding="utf-8") as f:
        for t, level, module, msg in rows:
            stamp = (START + timedelta(seconds=t)).strftime("%H:%M:%S.%f")[:-3]
            f.write(f"{stamp} {level:<5} {'[' + module + ']':<9} {msg}\n")
    print(f"Wrote {len(rows)} lines to {args.output}")


if __name__ == "__main__":
    main()
