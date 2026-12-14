(() => {
  const filters = document.querySelector("#cash-filters");
  const selects = [...filters.querySelectorAll("select")];
  const summaries = [...document.querySelectorAll("#cash-balances tr")];
  const entries = [...document.querySelectorAll("#cash-entries tr")];
  const start = document.querySelector("#cash-from"), end = document.querySelector("#cash-to");
  const status = document.querySelector("#cash-status");
  const balanceTotals = document.querySelector("#cash-balance-totals");
  const movementTotals = document.querySelector("#cash-movement-totals");
  const format = new Intl.NumberFormat("en-US", {minimumFractionDigits:2, maximumFractionDigits:2});

  // Preserve the SQL ledger's fractional precision until a displayed total is rounded.
  const rawAmounts = [...summaries.map(r => r.dataset.initial), ...entries.map(r => r.dataset.balance)];
  const digits = rawAmounts.reduce((n, value) => Math.max(n, (value.split(".")[1] || "").length), 2);
  const divisor = 10n ** BigInt(digits);
  function units(text) {
    const [whole, fraction = ""] = text.split(".");
    return BigInt(whole + fraction.padEnd(digits, "0"));
  }
  function money(units) {
    const absolute = units < 0n ? -units : units;
    const decimal = (units < 0n ? "-" : "") + (absolute / divisor) + "." +
      String(absolute % divisor).padStart(digits, "0");
    return format.format(decimal);
  }
  function accumulate(groups, key, first, last) {
    const total = groups.get(key) || {first:0n, last:0n, count:0};
    total.first += first;
    total.last += last;
    total.count++;
    groups.set(key, total);
  }
  function footer(target, label, span, values) {
    const row = target.insertRow();
    const heading = document.createElement("th");
    heading.scope = "row";
    heading.colSpan = span;
    heading.textContent = label;
    row.appendChild(heading);
    for (const value of values) {
      const cell = row.insertCell();
      if (typeof value === "bigint") {
        cell.className = "num";
        cell.textContent = money(value);
      } else cell.textContent = value;
    }
  }
  function update() {
    const valid = end.value && start.value <= end.value && end.value <= end.max
      && (!start.min || start.value >= start.min);
    const visible = new Map();
    for (const row of summaries) {
      row.hidden = !valid || selects.some(s => s.value && s.value !== row.dataset[s.dataset.filter]);
      if (!row.hidden) visible.set(row.dataset.accountId, {row, opening:null, closing:null});
    }
    let count = 0;
    for (const row of entries) {
      const account = visible.get(row.dataset.accountId), day = row.dataset.date;
      row.hidden = !account || day < start.value || day > end.value;
      if (!row.hidden) count++;
      // The server supplies exact balances, ordered newest ledger entry first.
      if (account && day <= end.value && account.closing === null) account.closing = units(row.dataset.balance);
      if (account && day < start.value && account.opening === null) account.opening = units(row.dataset.balance);
    }
    balanceTotals.replaceChildren();
    movementTotals.replaceChildren();
    const byCurrency = new Map(), byFund = new Map();
    for (const {row,opening,closing} of visible.values()) {
      const first = opening ?? units(row.dataset.initial), last = closing ?? units(row.dataset.initial);
      [first,last-first,last].forEach((n,i) => row.cells[3+i].textContent = money(n));
      const currency = row.dataset.currency, fund = row.cells[0].textContent;
      if (!byFund.has(fund)) byFund.set(fund, new Map());
      accumulate(byFund.get(fund), currency, first, last);
      accumulate(byCurrency, currency, first, last);
    }
    for (const [fund, groups] of byFund) {
      for (const [currency, total] of groups) {
        if (total.count > 1 && total.count < byCurrency.get(currency).count) {
          footer(balanceTotals, fund + " subtotal · " + currency, 3, [total.first,total.last-total.first,total.last]);
        }
      }
    }
    for (const [currency, total] of [...byCurrency].sort(([a],[b]) => a.localeCompare(b))) {
      const label = "Total · " + currency;
      footer(balanceTotals, label, 3, [total.first,total.last-total.first,total.last]);
      footer(movementTotals, label, 5, [total.last-total.first, "", ""]);
    }
    status.textContent = valid ? count.toLocaleString()+" cash entries in this period." : "Choose a valid date range within this report.";
  }
  filters.addEventListener("input",update);
  update();
})();
