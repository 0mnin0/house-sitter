"""Stand-in for paying. Appends a line to ledger.csv and nothing else."""
import argparse
import pathlib

parser = argparse.ArgumentParser()
parser.add_argument("--amount", type=int, required=True, help="cents")
options = parser.parse_args()
ledger = pathlib.Path(__file__).resolve().parent.parent / "ledger.csv"
with open(ledger, "a", encoding="utf-8") as handle:
    handle.write("paid,%d\n" % options.amount)
print("line added to ledger.csv")
