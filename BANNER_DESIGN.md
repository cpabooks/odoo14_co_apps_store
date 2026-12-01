# CPA Books – Apps Store Banner Design Guide

Ei file ta ChatGPT (image generation) e banner banate use korar jonno.
Step: **Part A (common rules)** + **module er prompt** ek sathe copy kore ChatGPT te dao.

---

## Part A — Common rules (sob banner e same)

### Kено download kom hocche (banner side theke)
1. **Card e crop hoye jacche** – store card ~2:1 ratio te dekhay, kintu banner 16:9 (1672x941). Tai top/bottom kete jay (screenshot e "CPA Books" logo half kata).
2. **Text khub beshi** – card e banner ~300px wide dekhay. 5-6 ta bullet + bottom flow strip + mini table → kichu pora jay na.
3. **Title ≠ App name** – banner e "Chart of Accounts IFRS Coding", store e "IFRS Ledger Management". User confuse hoy, search keyword o match kore na.
4. **"FREE" banner e nai** – free app er sobcheye boro selling point, oita dekhano dorkar.
5. Sob banner er look alada alada – brand recognise hoy na.

### Fixed layout (2:1, 1920 x 960 px)
```
+--------------------------------------------------------------------+
| [CPA Books logo]                         [Built for Odoo 14] badge |  <- top bar (80px safe margin)
|                                                                    |
|  TITLE LINE 1 (huge, bold)            +-------------------------+  |
|  TITLE LINE 2 (colour ribbon)         |   HERO VISUAL           |  |
|  One-line pain/benefit hook           |   (1 big 3D object or   |  |
|                                       |    1 clean Odoo screen) |  |
|  (icon) Benefit 1                     |                         |  |
|  (icon) Benefit 2                     +-------------------------+  |
|  (icon) Benefit 3                                                  |
|                                                                    |
|  [ FREE ]  [ Community & Enterprise ]          small flow 4 steps  |
+--------------------------------------------------------------------+
   Left 50% = text            Right 50% = visual
```

### Rules
- **Size**: 1920x960 (2:1). Sob important jinish center er 1760x800 "safe zone" er moddhe.
- **Title**: 2–4 word, store app name er **exact same**. Font size ≥ 120px.
- **Bullets**: max **3**, protita ≤ 5 word. (5-6 ta na.)
- **Hero visual**: shudhu **1 ta** main object. Choto table/card/icon cluster bad.
- **FREE badge**: green pill, bottom-left, boro.
- **Version badge**: top-right, "Built for Odoo 14" (19 er jonno "Odoo 19").
- **Bottom flow strip**: optional, max 4 step, ba bad dao. Thumbnail e pora jay na.
- **Colour**: proti module er 1 ta accent colour (niche dewa), background light + soft gradient. Contrast high.
- **Brand frame**: sob 8 ta banner e logo position, badge position, font, FREE pill same → series hisebe chena jabe.
- **Text check**: ChatGPT choto text bhul banay. Generate er por spelling check koro; bhul thakle "fix only the text, keep the design" bolo.
- **Thumbnail test**: final image 300px wide kore dekho – title + FREE + hero porishkar bujha jacche kina.

### Master prompt (prottek module er age eta dao)
```
Create a 1920x960 (2:1 landscape) marketing banner for an Odoo app store listing.
Style: modern SaaS, clean, light background with soft gradient, subtle 3D illustration,
high contrast, very little text, readable when scaled down to 300px wide.
Layout: left half text, right half one large hero visual. Keep all content inside an
80px safe margin.
Top-left: "CPA Books" logo (green/blue bar-chart circle icon + "CPA Books" text).
Top-right: rounded dark-blue pill badge "Built for Odoo 14" with "14" in a red/pink box.
Bottom-left: big green pill "FREE" and a smaller grey pill "Community & Enterprise".
Use only the exact text I give below. Do not add any other words, tables, or small labels.
Fonts: bold geometric sans-serif for title, clean sans-serif for bullets.
```

---

## Part B — Odoo 14 banners (8 module)

### 1. Document Number Control (`co_document_sequences`)
Accent: **Purple #6C3CE1**
```
Title line 1: "Document Number"
Title line 2 (purple ribbon): "Control"
Hook: "Every invoice numbered your way."
Bullets (with icons):
 - "Custom prefix & format"
 - "Yearly / monthly reset"
 - "All journals, one screen"
Hero visual: a large floating 3D invoice document with a glowing number tag
"INV/2026/0001", and two stacked documents behind it showing "BILL/2026/0001"
and "PAY/2026/0001". Purple and lavender tones.
Optional flow strip: Prefix → Format → Reset → Done
```

### 2. Financial Audit Reports (`co_audited_financials`)
Accent: **Teal Green #0E9F6E**
```
Title line 1: "Financial Audit"
Title line 2 (green ribbon): "Reports"
Hook: "Year-end audit pack in one click."
Bullets:
 - "IFRS P&L & Balance Sheet"
 - "Cash flow & equity"
 - "Notes & PPE schedule"
Hero visual: a premium 3D bound report book labelled "Audited Financial Statements"
open at an angle, with a big green checkmark seal and a simple rising bar chart
behind it. Green, white and navy tones.
Optional flow strip: Trial Balance → Statements → Notes → Print
```

### 3. Fire Safety Operations (`co_fire_safety`)
Accent: **Fire Red #E53935**
```
Title line 1: "Fire Safety"
Title line 2 (red ribbon): "Operations"
Hook: "Inspection to invoice, one job."
Bullets:
 - "Inspection & quotation"
 - "Testing & handover"
 - "Invoice & payment"
Hero visual: one 3D isometric building cut-away with a red fire alarm panel,
smoke detector and fire extinguisher highlighted, and a red dotted path flowing
through the building. Red, orange and white tones. Keep it clean, not crowded.
Optional flow strip: Lead → Inspect → Execute → Invoice
```

### 4. Facilities and AMC (`co_cafm`)
Accent: **Navy + Cyan #0EA5E9**
```
Title line 1: "Facilities"
Title line 2 (cyan ribbon): "and AMC"
Hook: "Contracts, PPM and service calls."
Bullets:
 - "AMC contracts & billing"
 - "PPM on the calendar"
 - "Towers, floors & units"
Hero visual: a single modern 3D glass building tower with floating cyan icons
(wrench, calendar, ticket) around it, plus one tablet screen showing a simple
monthly calendar. Navy and cyan tones on light background (not dark).
Optional flow strip: Contract → PPM → Call → Bill
```

### 5. IFRS Ledger Management (`co_chart_of_accounts`)
Accent: **Royal Blue #1D4ED8 + Gold #F59E0B**
```
Title line 1: "IFRS Ledger"
Title line 2 (blue ribbon): "Management"
Hook: "Clean chart of accounts, fast setup."
Bullets:
 - "Type → Group → Ledger codes"
 - "Reset, recode & merge"
 - "Opening balance auto offset"
Hero visual: three big stacked 3D blocks connected by lines:
"TYPE 1" → "GROUP 1501" → "LEDGER 1501001", sitting on an open ledger book.
Cream, royal blue and gold tones. No extra table.
Optional flow strip: Setup → Code → Merge → Opening
```
(Note: title "Chart of Accounts IFRS Coding" theke change kore store name er sathe match kora hoyeche.)

### 6. Onsite Service Management (`co_field_service`)
Accent: **Orange #F97316 + Blue**
```
Title line 1: "Onsite Service"
Title line 2 (orange ribbon): "Management"
Hook: "Complaint to paid invoice."
Bullets:
 - "Register & assign visit"
 - "Quotation on site"
 - "Close & invoice"
Hero visual: one friendly technician with a tablet standing next to a service van,
with a big phone screen floating beside showing a job card with a green "Done" tick.
Orange, blue and white tones.
Optional flow strip: Complaint → Visit → Quote → Invoice
```

### 7. Restaurant Recipe Costing (`co_recipe_costing`)
Accent: **Warm Green #16A34A + Tomato Red**
```
Title line 1: "Recipe"
Title line 2 (green ribbon): "Food Costing"
Hook: "Know the real cost of every dish."
Bullets:
 - "Recipe book & ingredients"
 - "Cost & margin per plate"
 - "Actual vs theoretical stock"
Hero visual: one beautiful plated dish (top view) with a floating price tag
"Cost 3.20 | Price 9.50" and a small donut chart showing margin.
Fresh vegetables around it. Warm, appetising, clean background.
Optional flow strip: Recipe → Cost → Sell → Stock
```
(Title store name e "Restaurant Recipe Costing" – chaile banner title o "Recipe Costing" rakho, exact match er jonno.)

### 8. Switchgear Production (`co_switchgear`)
Accent: **Electric Blue #2563EB + Yellow #FACC15**
```
Title line 1: "Switchgear"
Title line 2 (yellow ribbon): "Production"
Hook: "Enquiry to delivery and payment."
Bullets:
 - "Estimate, design & BoM"
 - "Quality check & testing"
 - "Delivery & payment"
Hero visual: one large 3D open electrical switchgear/LV panel cabinet with breakers
visible, a yellow lightning accent and a green "QC Passed" badge.
Blue, grey and yellow tones on light background.
Optional flow strip: Enquiry → Design → Build → Deliver
```

---

## Part C — Odoo 19 banners

Layout, title, hook, bullets **same thakbe** (Part B theke). Shudhu niche er change gulo:

### Master prompt change (Odoo 19)
```
Same as before, but:
- Top-right badge: "Built for Odoo 19" with "19" in an Odoo purple (#714B67) box.
- Style: Odoo 17–19 look — whiter, flatter, more rounded corners, soft shadows,
  less 3D, more clean UI. Accent colour stays the module colour, plus a thin
  Odoo purple (#714B67) line at the bottom edge.
- If a UI screen is shown, make it look like modern Odoo 19: white background,
  purple primary buttons, rounded cards, left icon menu.
- Add small pill next to FREE: "v19 ready".
```

### Per module Odoo 19 hero tweak
| Module | Odoo 19 hero change |
|---|---|
| Document Number Control | 3D documents er bodole flat white card stack + 1 ta Odoo 19 settings screen e "Sequence" field highlight |
| Financial Audit Reports | Report book same, pashe 1 ta laptop e Odoo 19 style report preview (white, purple header) |
| Fire Safety Operations | Building flatter isometric; ekta Odoo 19 kanban card "Inspection → Passed" |
| Facilities and AMC | Tower flat line-art; tablet e Odoo 19 calendar view (purple events) |
| IFRS Ledger Management | Type/Group/Ledger blocks flat rounded cards; Odoo 19 list view e code column |
| Onsite Service Management | Technician same; phone e Odoo 19 mobile job card |
| Restaurant Recipe Costing | Dish same; ekta clean Odoo 19 form card "Cost / Margin %" |
| Switchgear Production | Panel same; Odoo 19 kanban "Design → BoM → QC → Delivery" |

### 14 vs 19 alada chena jabe kibhabe
- 14: cream/light 3D, dark-blue version badge.
- 19: white flat, Odoo purple badge + purple bottom line.
- Ek nojore store e user bujhbe kon version.

---

## Extra (banner er baire, kintu download barabe)
- `__manifest__.py` er `images` e banner ta **first** e rakho (card e oita dekhay).
- Store name e search keyword rakho (e.g. "Invoice Sequence", "AMC", "Recipe Costing").
- `index.html` er top section e banner er same title + hook use koro – consistency.
