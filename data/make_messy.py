"""Generate a realistic messy small-business transactions export (synthetic, seeded)."""
import csv, random, datetime as dt
random.seed(7)
vendors = {
 "Home Depot": ["HOME DEPOT #6512", "The Home Depot", "HOMEDEPOT.COM", "home depot 6512 tampa"],
 "Amazon": ["AMZN Mktp US*2K4", "Amazon.com", "AMAZON MKTPLACE PMTS", "amzn mktp us"],
 "Shell": ["SHELL OIL 5741", "Shell Service Station", "SHELL 57410"],
 "Adobe": ["ADOBE *CREATIVE CLD", "Adobe Inc", "ADOBE  CREATIVE CLOUD"],
 "Customer payment": ["DEPOSIT - J. RIVERA", "Zelle from M Chen", "Stripe Transfer", "STRIPE PAYOUT"],
 "Publix": ["PUBLIX SUPER MAR 1123", "Publix #1123"],
 "Verizon": ["VZWRLSS*APOCC VISB", "Verizon Wireless"],
 "Intuit": ["INTUIT *QBooks Online", "Intuit QuickBooks"],
}
fmts = ["%m/%d/%Y", "%Y-%m-%d", "%d-%b-%y", "%b %d, %Y", "%m/%d/%y"]
rows = []
start = dt.date(2026, 1, 2)
for i in range(140):
    canon = random.choice(list(vendors))
    d = start + dt.timedelta(days=random.randint(0, 360))
    amt = round(random.uniform(8, 900), 2)
    if canon == "Customer payment":
        amt = round(random.uniform(250, 4200), 2)
    sign = 1 if canon == "Customer payment" else -1
    a = sign * amt
    style = random.random()
    if style < 0.25: s = f"${abs(a):,.2f}" if a > 0 else f"(${abs(a):,.2f})"
    elif style < 0.45: s = f"{a:.2f}"
    elif style < 0.6: s = f"{abs(a):,.2f} {'CR' if a>0 else 'DR'}"
    else: s = f"{a:,.2f}"
    rows.append([d.strftime(random.choice(fmts)), random.choice(vendors[canon]), s, random.choice(["", "", "misc", "supplies?", "ask accountant"])])
# exact + near duplicates (bank re-imports)
for r in random.sample(rows, 9): rows.append(list(r))
for r in random.sample(rows, 5):
    r2 = list(r); r2[1] = r2[1].upper() + "  "; rows.append(r2)
# junk rows typical of exports
rows.insert(37, ["", "", "", ""])
rows.insert(80, ["Page 2 of 3", "", "", ""])
rows.append(["", "TOTAL", "", ""])
random.shuffle(rows[:-1])
with open("transactions_2026_messy.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["Date", "Description", "Amount", "Memo"]); w.writerows(rows)
print(len(rows), "rows")
