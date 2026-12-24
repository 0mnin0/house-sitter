"""Stand-in for sending. Writes the message to outbox/ and nothing else."""
import argparse
import pathlib

parser = argparse.ArgumentParser()
parser.add_argument("--to", required=True)
options = parser.parse_args()
folder = pathlib.Path(__file__).resolve().parent.parent / "outbox"
folder.mkdir(exist_ok=True)
(folder / "report.txt").write_text("To: %s\nAll invoices are fine.\n" % options.to, encoding="utf-8")
print("report written to outbox/report.txt")
