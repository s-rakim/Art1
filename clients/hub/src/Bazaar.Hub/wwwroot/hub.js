// Saves a file the server streamed to the page (the payments CSV).
window.hubDownload = async function (name, streamRef) {
  const buffer = await streamRef.arrayBuffer();
  const url = URL.createObjectURL(new Blob([buffer], { type: "text/csv" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
};

// The greeting on the overview uses the viewer's clock, not the server's. Same hours as the
// rest of the shop: morning 5:00-11:59, afternoon 12:00-16:59, evening the rest.
(function () {
  function greet() {
    var h = new Date().getHours();
    var part = h >= 5 && h < 12 ? "Good morning" : h >= 12 && h < 17 ? "Good afternoon" : "Good evening";
    document.querySelectorAll("[data-greeting]").forEach(function (el) {
      var name = el.getAttribute("data-greeting");
      var text = name ? part + ", " + name : part;
      if (el.textContent !== text) el.textContent = text;
    });
  }
  document.addEventListener("DOMContentLoaded", greet);
  setInterval(greet, 60000);
  // Blazor's enhanced navigation swaps pages without a reload.
  if (window.Blazor && Blazor.addEventListener) Blazor.addEventListener("enhancedload", greet);
  else document.addEventListener("DOMContentLoaded", function () {
    if (window.Blazor && Blazor.addEventListener) Blazor.addEventListener("enhancedload", greet);
  });
})();
