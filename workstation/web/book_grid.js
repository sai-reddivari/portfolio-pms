(() => {
  const grid = document.currentScript.previousElementSibling;
  const body = grid.querySelector("tbody"), rows = Array.from(body.rows);
  const keys = Array.from(grid.querySelectorAll("th[data-key]")), group = grid.querySelector(".groupby");
  const prefsKey = "workstation.columns.v1." + grid.dataset.setting;
  let prefs = {}, order = null, sign = 1;
  try { prefs = JSON.parse(localStorage.getItem(prefsKey) || "{}"); } catch {}
  function value(tr,key) {
    return key === "sleeve" ? tr.dataset.sleeve : tr.querySelector('[data-key="'+key+'"]')?.dataset.value || "";
  }
  function groupValue(tr) {
    return group?.value ? group.value.split(",").map(k=>value(tr,k)||"Unassigned").join(" / ") : "";
  }
  function render() {
    const sorted = [...rows].sort((a,b) => {
      const groupSort = groupValue(a).localeCompare(groupValue(b));
      if (groupSort || !order) return groupSort;
      const x=value(a,order.dataset.key), y=value(b,order.dataset.key);
      if (!x || !y) return (x?0:1)-(y?0:1);
      return sign * (order.dataset.numeric === "1" ? Number(x)-Number(y) : x.localeCompare(y,undefined,{numeric:true}));
    });
    body.replaceChildren(); let prior;
    function appendSubtotal(label) {
      if (!label) return;
      const template = [...grid.querySelectorAll('template[data-grouping]')].find(t =>
        t.dataset.grouping === group.value && t.dataset.label === label);
      if (template) {
        for (const source of template.content.querySelectorAll("tr")) {
          const copy = source.cloneNode(true);
          for (const cell of copy.querySelectorAll("[data-key]")) {
            cell.hidden = grid.querySelector('th[data-key="'+cell.dataset.key+'"]').hidden;
          }
          body.appendChild(copy);
        }
      }
    }
    for (const row of sorted) {
      const label = groupValue(row);
      if (label && label !== prior) {
        appendSubtotal(prior);
        const tr=body.insertRow(); tr.className="group";
        const td=tr.insertCell(); td.colSpan=keys.length+1; td.textContent=label;
      }
      body.appendChild(row); prior=label;
    }
    appendSubtotal(prior);
  }
  for (const th of keys) {
    th.querySelector("button").addEventListener("click", () => {
      sign = order===th ? -sign : 1; order=th;
      for (const other of keys) other.removeAttribute("aria-sort");
      th.setAttribute("aria-sort",sign===1?"ascending":"descending"); render();
    });
  }
  for (const box of grid.querySelectorAll("input[data-column]")) {
    const key=box.dataset.column;
    if (Object.hasOwn(prefs,key)) box.checked=Boolean(prefs[key]);
    const apply=()=>{ for (const cell of grid.querySelectorAll('[data-key="'+key+'"]')) cell.hidden=!box.checked; };
    box.addEventListener("change",()=>{prefs[key]=box.checked;apply();try{localStorage.setItem(prefsKey,JSON.stringify(prefs));}catch{}});
    apply();
  }
  group?.addEventListener("change",render);
})();

