# PEVC Individual Scheduler

Tiny app that reads a Google Sheet and lists **your schedule for a day**.

## Works with your sheet

Your sheet is link-shared, so the app reads it via the **public CSV export** (no Google login needed).

## Run

```bash
cd "/Users/osaruchan/Documents/AI Social Media/Personal Projects/PEVC Individual Scheduler"
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

## Use

1. Pick your name from the dropdown (type-to-search)
2. The app will automatically use the single day in the sheet
3. You’ll see all rows where your name appears in `Person A` / `Person B` / etc.

## Note on counts

Names are sourced from the **Tally** section of the sheet, and the app checks that the number of schedule rows shown matches the Tally count.

