(() => {
    const field = id => document.getElementById(id);
    const dollars = cents => (cents / 100).toLocaleString("en-US", {style: "currency", currency: "USD"});
    const seed = 100000; // All balances and lot costs are integer cents.
    let cash, realized, lots, fills;

    function display() {
        field("cash-moved").textContent = dollars(cash - seed);
        field("realized-total").textContent = dollars(realized);
        const quantity = lots.reduce((sum, lot) => sum + lot.qty, 0);
        const basis = lots.reduce((sum, lot) => sum + lot.qty * lot.price, 0);
        const mark = field("mark");
        const valid = mark.value !== "" && mark.validity.valid;
        const value = quantity * mark.valueAsNumber;
        const marked = cents => valid ? dollars(cents) : "Enter a mark";
        const metrics = [
            ["Cash", dollars(cash)], ["Open contracts", quantity], ["Open FIFO basis", dollars(basis)],
            ["Marked value", marked(value)], ["Realized P&L", dollars(realized)],
            ["Unrealized P&L", marked(value - basis)], ["NAV", marked(cash + value)],
            ["Total P&L", marked(cash + value - seed)]
        ];
        field("balances").replaceChildren(...metrics.map(([label, value]) => {
            const box = document.createElement("div");
            box.className = "metric";
            const number = document.createElement("strong");
            number.textContent = value;
            box.append(label, number);
            return box;
        }));
    }

    function reset() {
        cash = seed;
        realized = 0;
        lots = [];
        fills = 0;
        field("ticket").reset();
        field("mark").value = "35";
        field("history").replaceChildren();
        field("status").textContent = "Practice account funded with $1,000.";
        display();
    }

    field("ticket").addEventListener("submit", event => {
        event.preventDefault();
        const qty = field("qty").valueAsNumber;
        const price = field("price").valueAsNumber;
        const buy = field("side").value === "Buy";
        const owned = lots.reduce((sum, lot) => sum + lot.qty, 0);
        if (buy && qty * price > cash || !buy && qty > owned) {
            field("status").textContent = buy ? "Insufficient cash for this trade." : "Quantity exceeds the open position.";
            return;
        }
        let gain = 0;
        if (buy) {
            lots.push({qty, price});
        } else {
            let remaining = qty;
            while (remaining > 0) {
                const lot = lots[0];
                const matched = Math.min(remaining, lot.qty);
                gain += matched * (price - lot.price);
                lot.qty -= matched;
                remaining -= matched;
                if (!lot.qty) lots.shift();
            }
        }
        realized += gain;
        const movement = (buy ? -1 : 1) * qty * price;
        cash += movement;
        fills += 1;
        const row = field("history").insertRow(0);
        for (const cell of [fills, buy ? "Buy YES" : "Sell YES", qty, dollars(price), dollars(movement), dollars(gain)]) {
            row.insertCell().textContent = cell;
        }
        field("status").textContent = "Booked practice fill " + fills + ".";
        display();
    });
    field("mark").addEventListener("input", display);
    field("reset").addEventListener("click", reset);
    reset();
})();
