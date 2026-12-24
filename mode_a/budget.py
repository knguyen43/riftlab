"""Extrapolate observed end-to-end pilot performance. No network access."""
import argparse
import math


def positive(text):
    x = float(text)
    if not math.isfinite(x) or x <= 0:
        raise argparse.ArgumentTypeError("Use a positive, finite number")
    return x


def project(minutes, games, target, units=None, hourly=None):
    games_per_hour = 60 * games / minutes
    hours = target / games_per_hour
    result = {"games per hour": games_per_hour, "hours to target": hours}
    if units:
        result["games per 50 Colab units"] = 50 * games / units
        result["Colab units to target"] = target * units / games
    if hourly:
        result["USD per 100k games"] = hourly * 100_000 / games_per_hour
        result["USD to target"] = hourly * hours
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes", type=positive, required=True)
    parser.add_argument("--games", type=positive, required=True)
    parser.add_argument("--target", type=positive, default=100_000)
    rates = parser.add_mutually_exclusive_group(required=True)
    rates.add_argument("--units", type=positive, help="Colab units consumed during the pilot")
    rates.add_argument("--hourly", type=positive, help="Hourly USD rental rate for this pilot")
    for name, value in project(**vars(parser.parse_args())).items():
        print(f"{name:28} {value:,.2f}")
