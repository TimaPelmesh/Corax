from pathlib import Path

text = Path(r"c:\Users\t.ivanov\Desktop\Corax\frontend\src\pages\ServiceRequestsPage.tsx").read_text(
    encoding="utf-8"
)
start = text.find("{tab === 'database' ? (")
end = text.find("{tab === 'stats' ? (", start)
block = text[start:end]
depth = 0
for i, line in enumerate(block.splitlines(), 1):
    opens = line.count("<div") + line.count("<AppModal")
    closes = line.count("</div>") + line.count("</AppModal>")
    # also self-closing not relevant
    if opens or closes or ") : null}" in line or "AppModal" in line:
        depth += opens - closes
        print(f"{i:4} d={depth:2} | {line.rstrip()}")
