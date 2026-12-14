(() => {
  const select = document.getElementById("saix-session");
  const views = document.querySelectorAll("[data-recon-day], [data-session-view]");
  function showSession() {
    for (const view of views) {
      view.hidden = (view.dataset.reconDay || view.dataset.sessionView) !== select.value;
    }
  }
  select.addEventListener("change", showSession);
  for (const button of document.querySelectorAll(".saix-jumps [data-session]")) {
    button.addEventListener("click", () => {select.value = button.dataset.session; showSession();});
  }
  showSession();
})();
