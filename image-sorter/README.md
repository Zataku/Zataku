# MCD staging tools

*Built by Zab.*

Desktop tools for the MCD staging team: sort QA photos into store folders, check licenses, and see
what every store on the live Acrelec sheet still needs.

## The programs

| Program | Source | What it does |
|---|---|---|
| **MCD Project** (main app) | `mcd_project_app.py` | One window with three tabs - Photos, Licenses and Stores - plus a first-launch tour (press **?** or F1 to replay it). |
| Image Sorter | `image_sorter_app.py` | The Photos tab on its own. |
| License Checker | `license_checker_app.py` | The Licenses tab on its own. |

The standalone programs still build and run, but MCD Project replaces both for day-to-day use.

### First launch - setup
The first time MCD Project opens on a PC, a setup sheet finds this PC's licenses and QA photos folders (searching the Desktop, Documents, Downloads and OneDrive / SharePoint-synced folders), checks each one, and saves them for that PC (`setup_sheet.py`). Sorty's tour follows. The ⚙ button reopens setup any time; ? or F1 replays the tour.

### Photos tab - sort QA photos
- Reads each photo's store label with the OCR built into Windows (`store_ocr.py`): the green
  `MCD7958DT` label first, then the screens - the ATP's device name (`DBLC7958DT`, also on the
  IP config photo) and the scale's `OuiCheck Cloud (n°7958)`.
- When the label reading is unsure (look-alike characters fixed, or the number isn't on the sheet),
  it's checked against that QA's OuiCheck Cloud / DBLC screen, and the screen's number is used if
  they differ (`verify_with_cloud` in `sort_images.py`).
- Unlabelled photos join the next labelled photo within 15 minutes, else the previous one.
  Duplicates go to `DUPLICATES`, stores not on the sheet to `CHECK_<store> <type>`.
- Preview shows every unit on the live sheet with its photo count (2 needed; RMAs optional).

### Licenses tab - check licenses
- Paste store numbers (`41365`, `40043 DEL`); each is checked against the license files in the
  licenses folder (`license_check.py`).
- **Search SharePoint** opens the licenses folder on SharePoint, searched for the selected stores.
- **Email request** drafts the "missing license" email with each store's details from the sheet
  (`email_request.py`). Nothing is sent automatically.

### Stores tab - everything at once
- Every unit on the live sheet with its QA photos and license side by side (`stores_panel.py`),
  filtered by staged month, problems only, or a badge.

## Private links (never committed)
The Acrelec sheet link and the SharePoint folder address are kept out of this repo:

- `sheet_url.txt` - the Acrelec Assets sheet's address
- `sharepoint_url.txt` - the SharePoint licenses folder's address

Put them in this folder before building; `build_windows.bat` builds them into the .exe files so
the programs need no files beside them. Both are listed in `.gitignore`. Settings and the
offline copy of the sheet live in `%LOCALAPPDATA%\ImageSorter`.

## Building (Windows)
1. Install Python from python.org with "Add python.exe to PATH" ticked.
2. Add `sheet_url.txt` and `sharepoint_url.txt` (see above).
3. Run `build_windows.bat`. The programs are written to `dist\`: `MCD Project.exe`,
   `ImageSorter.exe` and `License Checker.exe`.

## Files
| File | Purpose |
|---|---|
| `mcd_project_app.py` | MCD Project window, tab switch, tour hookup |
| `image_sorter_app.py`, `sort_images.py`, `store_ocr.py` | Photos: window, sorting, OCR |
| `license_checker_app.py`, `license_check.py`, `email_request.py` | Licenses: window, checks, email draft |
| `stores_panel.py` | Stores tab |
| `sheet_check.py` | Reads the live Acrelec sheet; photo counts per unit |
| `sheet_ui.py` | Mac-style sliding sheets and animations |
| `setup_sheet.py` | First-launch setup: find and check the folders |
| `tour.py` | First-launch tour with Sorty |
| `sounds.py` | Sound effects |
| `*.ico`, `make_*_icon.ps1` | Icons and the scripts that draw them |
