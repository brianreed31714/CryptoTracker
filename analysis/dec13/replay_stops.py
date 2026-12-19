"""Run against a clean checkout of the combined paper release candidate."""
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]).resolve()
def git(*args):
    return subprocess.check_output(['git', *args], cwd=root, text=True).strip()

if git('rev-parse','HEAD') != '91c169381bbf24b44c76d79822aacfe5d9340757' or git('status','--porcelain'):
    raise ValueError('Expected clean combined release candidate')
sys.path.insert(0, str(root))
from publish_daily_evidence import _extract_stop_input
from research.paper_stop_forensics import generate

writer = csv.writer(sys.stdout,lineterminator='\n')
writer.writerow(['day','model','coverage','stops','net_overruns','arithmetic_counts'])
for day in sorted((root/'published/daily').glob('2026-*')):
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp)
        receipts = {}
        for name in ('model_equity.csv','paper_trades.csv'):
            receipt = _extract_stop_input(day/'raw'/name, dest/name, day.name)
            if receipt:
                receipts[name] = receipt
        report = generate(dest/'paper_trades.csv', day.name, dest, extracts=receipts)
        for model,coverage in report['coverage'].items():
            stats = report['models'].get(model,{})
            writer.writerow([day.name,model,coverage,stats.get('stop_exits'),
                             stats.get('stop_net_overrun_count'),
                             json.dumps(stats.get('stop_quote_arithmetic_counts'),sort_keys=True)])
